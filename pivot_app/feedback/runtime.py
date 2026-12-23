import asyncio
import logging
from uuid import uuid4

from pivot_ai import make_anthropic_stream_fn
from pivot_ledger.feedback import FeedbackStore
from .analysis import analyze, MODEL
from .api import router
from .github import LeaseLost, sync
from .helpers import (
    KNOWN_CODES as KNOWN_CODES,
    MAX_RETRY_AFTER as MAX_RETRY_AFTER,
    PAUSE_DELAY as PAUSE_DELAY,
    _CleanupPending,
    _JobLease,
    _TrackedStream,
    build_failure_result,
    close_tracked_streams,
    fallback_analysis,
    retry_delay as retry_delay,
)

log = logging.getLogger(__name__)

MAX_ANALYSIS_FAILURES = 3
ANALYSIS_TIMEOUT = 150
PUBLISH_TIMEOUT = 150
CLEANUP_TIMEOUT = 1.0
RELEASE_RETRY_INITIAL = 0.1
RELEASE_RETRY_MAX = 5.0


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
            await close_tracked_streams(active, lease, result_error)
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
        return build_failure_result(job, error)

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

    async def _run_leased_work(self, lease, job, publish):
        is_analysis = job["analysis"] is None
        timeout = ANALYSIS_TIMEOUT + CLEANUP_TIMEOUT if is_analysis else PUBLISH_TIMEOUT
        coro = self.analyze_job(job, lease) if is_analysis else self.publish(job, publish, lease)
        work = asyncio.create_task(coro)
        try:
            done, _ = await asyncio.wait({work}, timeout=timeout)
            if work in done:
                self._consume(work)
                return work.result()
            work.cancel()
            if not await self._wait_finished(work, lease) or lease.has_active():
                lease.release_requested = True
                raise _CleanupPending
            if is_analysis:
                try:
                    return work.result()
                except asyncio.CancelledError:
                    return self.analysis_failure(job, TimeoutError())
            try:
                work.result()
            except LeaseLost:
                raise
            except BaseException as exc:
                log.debug("feedback publish cancelled after timeout (%s)", type(exc).__name__)
            return self.failure_result(job, TimeoutError())
        except asyncio.CancelledError:
            lease.track(work)
            work.cancel()
            await self._wait_finished(work, lease)
            raise

    async def step(self, publish=sync):
        lease = await self._claim()
        if not lease:
            return False
        try:
            result = await self._run_leased_work(lease, lease.job, publish)
        except _CleanupPending:
            if lease.end_unproven:
                log.warning("feedback %s end unproven", lease.id)
                return True
            log.warning("feedback %s cleanup pending", lease.id)
            await self._request_release(lease)
            return True
        except LeaseLost:
            if not lease.end_unproven:
                log.warning("feedback %s lease lost", lease.id)
                await self._request_release(lease, wait=True)
            else:
                log.warning("feedback %s end unproven", lease.id)
            return True
        except asyncio.CancelledError:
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
