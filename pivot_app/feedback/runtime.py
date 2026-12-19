import asyncio
import logging
import random
from uuid import uuid4

from pivot_ai import make_anthropic_stream_fn
from pivot_ledger.feedback import FeedbackStore
from .analysis import analyze, MODEL
from .api import router
from .contracts import Analysis
from .github import GitHubError, LeaseLost, sync

log = logging.getLogger(__name__)

MAX_ANALYSIS_FAILURES = 3
ANALYSIS_TIMEOUT = 150
PUBLISH_TIMEOUT = 150
CLEANUP_TIMEOUT = 1.0
PAUSE_DELAY = 3600
MAX_RETRY_AFTER = 86400
KNOWN_CODES = {"github_auth", "github_repo", "github_rate_limit", "github_timeout", "github_unknown"}
RELEASE_RETRY_INITIAL = 0.1
RELEASE_RETRY_MAX = 5.0


def retry_delay(failures):
    base = min(3600, 15 * 2 ** min(8, max(0, failures)))
    jitter = random.randint(0, max(1, base // 4))
    return min(3600, base + jitter)


def fallback_analysis(job):
    description = (job.get("description") or "").strip()
    count = len(job.get("media") or [])
    excerpt = description[:300] + ("…" if len(description) > 300 else "")
    summary = ("模型整理未完成，以下仅据原文与图数待人工核实："
               + (f"原文：{excerpt}；" if excerpt else "原文：（无）；")
               + f"截图 {count} 张。")
    result = Analysis(title="非模型整理（待核实）", category="其他",
                      summary=summary[:800], actual="未说明", expected="未说明",
                      investigation="请人工查看本地原文与原图。").model_dump()
    result["analysis_source"] = "fallback"
    return result


class _CleanupPending(Exception):
    pass


class _TrackedStream:
    def __init__(self, iterator):
        self.iterator = iterator
        self.end_proven = False

    def __aiter__(self):
        return self

    async def __anext__(self):
        return await self.iterator.__anext__()

    async def aclose(self):
        close = getattr(self.iterator, "aclose", None)
        if close is None:
            return
        task = asyncio.create_task(close())
        cancelled = False
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                cancelled = True
        if task.cancelled():
            raise asyncio.CancelledError
        task.result()
        self.end_proven = True
        if cancelled:
            raise asyncio.CancelledError


class _JobLease:
    def __init__(self, feedback, job):
        self.feedback = feedback
        self.job = dict(job)
        self.id = job["id"]
        self.lease = job["lease"]
        self.tasks = set()
        self.tracked = set()
        self.release_requested = False
        self.settled = False
        self.release_task = None
        self.first_release = asyncio.Event()
        self.finish_handled = False
        self.end_unproven = False

    def mark_end_unproven(self):
        self.end_unproven = True

    @property
    def credential(self):
        return {"id": self.id, "lease": self.lease}

    def has_active(self):
        return any(not task.done() for task in self.tasks)

    def track(self, task):
        if task in self.tracked:
            return
        self.tracked.add(task)
        if task.done():
            self.feedback._consume(task)
            return
        self.tasks.add(task)
        self.feedback._pending_tasks.add(task)

        def done(completed):
            self.tasks.discard(completed)
            self.feedback._pending_tasks.discard(completed)
            self.feedback._consume(completed)
            self.feedback._maybe_release(self)

        task.add_done_callback(done)


class Feedback:
    def __init__(self, ledger, settings, catalog):
        self.store = FeedbackStore(ledger)
        self.settings = settings
        self.catalog = catalog
        repository = settings.feedback_repository if settings.feedback_publish else ""
        self.repo = repository or None
        self.wake = asyncio.Event()
        self.router = router(self.store, self.wake)
        self.stream = None
        self._pending_tasks = set()
        self._claim_cleanups = {}
        self._claim_watches = set()

    @staticmethod
    def _consume(task):
        if task.done() and not task.cancelled():
            task.exception()

    def _maybe_release(self, lease):
        if (lease.release_requested and not lease.settled and not lease.end_unproven
                and not lease.has_active()):
            self._ensure_release_task(lease)

    async def _release_until_settled(self, lease):
        delay = RELEASE_RETRY_INITIAL
        while not lease.settled:
            if lease.end_unproven:
                lease.first_release.set()
                return
            try:
                await asyncio.to_thread(self.store.release, lease.credential)
            except Exception as error:
                log.warning("feedback %s lease cleanup (%s)", lease.id, type(error).__name__)
                lease.first_release.set()
                await asyncio.sleep(delay)
                delay = min(delay * 2, RELEASE_RETRY_MAX)
                continue
            lease.settled = True
            lease.first_release.set()

    def _ensure_release_task(self, lease):
        if lease.settled or lease.end_unproven or lease.has_active():
            return None
        if lease.release_task is None:
            task = asyncio.create_task(self._release_until_settled(lease))
            lease.release_task = task
            self._pending_tasks.add(task)

            def done(completed):
                self._pending_tasks.discard(completed)
                self._consume(completed)
                if lease.release_task is completed:
                    lease.release_task = None
                lease.first_release.set()

            task.add_done_callback(done)
        return lease.release_task

    async def _request_release(self, lease, wait=False):
        if lease.end_unproven:
            return False
        lease.release_requested = True
        task = self._ensure_release_task(lease)
        if not wait or task is None:
            return lease.settled
        try:
            await asyncio.wait_for(asyncio.shield(lease.first_release.wait()), CLEANUP_TIMEOUT)
        except TimeoutError:
            pass
        return lease.settled

    async def _wait_finished(self, task, lease):
        if not task.done():
            try:
                done, _ = await asyncio.wait({task}, timeout=CLEANUP_TIMEOUT)
            except asyncio.CancelledError:
                lease.track(task)
                raise
            if task not in done:
                lease.track(task)
                return False
        self._consume(task)
        return True

    async def _run_blocking(self, function, *args, lease):
        task = asyncio.create_task(asyncio.to_thread(function, *args))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            await self._wait_finished(task, lease)
            raise

    async def _release_claim_token_until_settled(self, token):
        delay = RELEASE_RETRY_INITIAL
        while True:
            try:
                await asyncio.to_thread(self.store.release_claim, token)
                return
            except asyncio.CancelledError:
                raise
            except Exception as error:
                log.warning("feedback claim cleanup (%s)", type(error).__name__)
                await asyncio.sleep(delay)
                delay = min(delay * 2, RELEASE_RETRY_MAX)

    def _start_claim_cleanup(self, token):
        task = self._claim_cleanups.get(token)
        if task is not None and not task.done():
            return task
        task = asyncio.create_task(self._release_claim_token_until_settled(token))
        self._claim_cleanups[token] = task
        self._pending_tasks.add(task)

        def done(completed):
            self._pending_tasks.discard(completed)
            if self._claim_cleanups.get(token) is completed:
                del self._claim_cleanups[token]
            self._consume(completed)

        task.add_done_callback(done)
        return task

    async def _cleanup_claim_token(self, token, wait=False):
        task = self._start_claim_cleanup(token)
        if not wait:
            return
        await asyncio.wait({task}, timeout=CLEANUP_TIMEOUT)

    def _claim_cleanup_pending(self):
        return bool(self._claim_cleanups) or bool(self._claim_watches)

    async def _release_claim_result(self, task, token, wait=False):
        self._consume(task)
        if not task.cancelled():
            try:
                job = task.result()
            except BaseException:
                job = None
            else:
                if not job:
                    return
        # A cancelled/errored claim or a returned job abandoned here is cleaned only by token.
        await self._cleanup_claim_token(token, wait=wait)

    def _watch_late_claim(self, task, token):
        self._pending_tasks.add(task)
        self._claim_watches.add(task)

        def done(completed):
            self._pending_tasks.discard(completed)
            self._claim_watches.discard(completed)
            self._consume(completed)
            if completed.cancelled():
                self._start_claim_cleanup(token)
                return
            try:
                job = completed.result()
            except BaseException:
                self._start_claim_cleanup(token)
                return
            if not job:
                return
            self._start_claim_cleanup(token)

        task.add_done_callback(done)

    async def _claim(self):
        if self._claim_cleanup_pending():
            return None
        token = uuid4()
        task = asyncio.create_task(asyncio.to_thread(self.store.claim, self.repo, token))
        try:
            job = await asyncio.shield(task)
        except asyncio.CancelledError:
            if not task.done():
                try:
                    done, _ = await asyncio.wait({task}, timeout=CLEANUP_TIMEOUT)
                except asyncio.CancelledError:
                    self._watch_late_claim(task, token)
                    raise
                if task not in done:
                    self._watch_late_claim(task, token)
                    raise
            await self._release_claim_result(task, token, wait=True)
            raise
        except BaseException:
            if not task.done():
                self._watch_late_claim(task, token)
                raise
            await self._release_claim_result(task, token, wait=True)
            raise
        return _JobLease(self, job) if job else None

    async def summarize(self, job, lease):
        if not self.stream:
            if self.settings.use_fake_router:
                raise RuntimeError("offline")
            self.stream = make_anthropic_stream_fn(
                base_url=self.settings.model_gateway_url, api_key=self.settings.model_api_key, model=MODEL,
            )
        capability = self.catalog.capability(MODEL)
        if job["images"] and capability is None and not self.settings.use_fake_router:
            await self._run_blocking(self.catalog.refresh, lease=lease)
            capability = self.catalog.capability(MODEL)
        active = []

        def tracked(*args):
            raw = self.stream(*args)
            iterator = raw if hasattr(raw, "__anext__") else raw.__aiter__()
            wrapper = _TrackedStream(iterator)
            active.append(wrapper)
            return wrapper

        result_error = None
        try:
            result = await analyze(job, tracked, bool(capability and capability.image_input))
        except BaseException as error:
            result_error = error
            raise
        finally:
            close_error = None
            for wrapper in active:
                try:
                    await wrapper.aclose()
                except BaseException as error:
                    if close_error is None:
                        close_error = error
                if not wrapper.end_proven:
                    lease.mark_end_unproven()
            if close_error is not None and result_error is None:
                if lease.end_unproven and isinstance(close_error, asyncio.CancelledError):
                    raise RuntimeError("stream close cancelled") from close_error
                raise close_error
        data = result.model_dump()
        data["analysis_source"] = "model"
        return dict(analysis=data)

    def analysis_failure(self, job, error):
        if job["failures"] + 1 >= MAX_ANALYSIS_FAILURES:
            log.warning("feedback %s analysis fallback (%s)", job["id"], type(error).__name__)
            return dict(analysis=fallback_analysis(job), reason_code="analysis_fallback")
        raise error

    async def analyze_job(self, job, lease):
        try:
            async with asyncio.timeout(ANALYSIS_TIMEOUT):
                return await self.summarize(job, lease)
        except TimeoutError as error:
            return self.analysis_failure(job, error)
        except Exception as error:
            return self.analysis_failure(job, error)

    def failure_result(self, job, error):
        code, retry_after = "github_unknown", None
        if isinstance(error, GitHubError):
            code = error.code if error.code in KNOWN_CODES or error.code == "reconcile_pending" else "github_unknown"
            retry_after = error.retry_after
        elif isinstance(error, TimeoutError):
            code = "github_timeout"
        log.warning("feedback %s publish retry (%s)", job["id"], type(error).__name__)
        if code == "reconcile_pending":
            return dict(failed=False, delay=300, reason_code="reconcile_pending", post_uncertain=True)
        if code in {"github_auth", "github_repo"}:
            return dict(failed=True, delay=PAUSE_DELAY, reason_code=code)
        if code == "github_rate_limit":
            delay = (min(int(retry_after), MAX_RETRY_AFTER)
                     if isinstance(retry_after, (int, float)) and not isinstance(retry_after, bool)
                     and retry_after > 0 else retry_delay(job["failures"]))
            return dict(failed=True, delay=delay, reason_code=code)
        return dict(failed=True, delay=retry_delay(job["failures"]), reason_code=code)

    async def publish(self, job, publish, lease):
        if self.repo is None:
            return dict(status="processing")

        async def before_post():
            task = asyncio.create_task(asyncio.to_thread(self.store.mark_uncertain, job))
            try:
                ok = await asyncio.shield(task)
            except asyncio.CancelledError:
                await self._wait_finished(task, lease)
                raise
            return bool(ok)

        attempt = {**dict(job), "_before_post": before_post}
        try:
            issue, status = await publish(attempt)
        except LeaseLost:
            raise
        except Exception as error:
            return self.failure_result(job, error)
        return dict(issue=issue, status=status, post_uncertain=False, reason_code=None)

    def _finish_done(self, lease, task):
        if lease.finish_handled:
            return
        lease.finish_handled = True
        if lease.end_unproven:
            return
        if task.cancelled():
            log.warning("feedback %s lease cleanup after cancelled finish", lease.id)
            lease.release_requested = True
            self._maybe_release(lease)
            return
        self._consume(task)
        error = task.exception()
        if error is None:
            lease.settled = True
            return
        log.warning("feedback %s lease cleanup after finish (%s)", lease.id, type(error).__name__)
        lease.release_requested = True
        self._maybe_release(lease)

    async def _finish_generation(self, lease, result):
        if lease.end_unproven:
            return None
        task = asyncio.create_task(asyncio.to_thread(self.store.finish, lease.job, **result))
        lease.track(task)
        task.add_done_callback(lambda completed: self._finish_done(lease, completed))
        try:
            count = await asyncio.shield(task)
        except asyncio.CancelledError:
            raise
        except Exception:
            if lease.end_unproven:
                return None
            lease.release_requested = True
            self._finish_done(lease, task)
            await self._request_release(lease, wait=True)
            return None
        else:
            lease.settled = True
            self._finish_done(lease, task)
            return count

    async def step(self, publish=sync):
        lease = await self._claim()
        if not lease:
            return False
        job = lease.job
        work = None
        try:
            if job["analysis"] is None:
                work = asyncio.create_task(self.analyze_job(job, lease))
                done, _ = await asyncio.wait(
                    {work}, timeout=ANALYSIS_TIMEOUT + CLEANUP_TIMEOUT
                )
                if work in done:
                    self._consume(work)
                    result = work.result()
                else:
                    work.cancel()
                    if not await self._wait_finished(work, lease) or lease.has_active():
                        lease.release_requested = True
                        raise _CleanupPending
                    try:
                        result = work.result()
                    except asyncio.CancelledError:
                        result = self.analysis_failure(job, TimeoutError())
            else:
                work = asyncio.create_task(self.publish(job, publish, lease))
                done, _ = await asyncio.wait({work}, timeout=PUBLISH_TIMEOUT)
                if work in done:
                    self._consume(work)
                    result = work.result()
                else:
                    work.cancel()
                    if not await self._wait_finished(work, lease) or lease.has_active():
                        lease.release_requested = True
                        raise _CleanupPending
                    try:
                        work.result()
                    except LeaseLost:
                        raise
                    except BaseException:
                        pass
                    result = self.failure_result(job, TimeoutError())
        except _CleanupPending:
            if lease.end_unproven:
                log.warning("feedback %s end unproven", lease.id)
                return True
            log.warning("feedback %s cleanup pending", lease.id)
            await self._request_release(lease)
            return True
        except LeaseLost:
            if lease.end_unproven:
                log.warning("feedback %s end unproven", lease.id)
                return True
            log.warning("feedback %s lease lost", lease.id)
            await self._request_release(lease, wait=True)
            return True
        except asyncio.CancelledError:
            if work is not None:
                lease.track(work)
                work.cancel()
                await self._wait_finished(work, lease)
            if lease.end_unproven:
                log.warning("feedback %s end unproven", lease.id)
                raise
            lease.release_requested = True
            await self._request_release(lease, wait=True)
            raise
        except Exception as error:
            if lease.end_unproven:
                log.warning("feedback %s end unproven", lease.id)
                return True
            if lease.has_active():
                log.warning("feedback %s cleanup pending", lease.id)
                lease.release_requested = True
                await self._request_release(lease)
                return True
            # Never log upstream bodies, submitted text, filenames or model output.
            log.warning("feedback %s retry (%s)", lease.id, type(error).__name__)
            result = dict(failed=True)
        if lease.end_unproven:
            log.warning("feedback %s end unproven", lease.id)
            return True
        if lease.has_active():
            log.warning("feedback %s cleanup pending", lease.id)
            lease.release_requested = True
            await self._request_release(lease)
            return True
        await self._finish_generation(lease, result)
        return True

    async def run(self):
        while True:
            self.wake.clear()
            try:
                if await self.step():
                    continue
            except Exception as error:
                log.warning("feedback queue unavailable (%s)", type(error).__name__)
            try:
                await asyncio.wait_for(self.wake.wait(), timeout=15)
            except TimeoutError:
                pass
