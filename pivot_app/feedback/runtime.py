import asyncio
import logging
from hashlib import sha256
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pivot_ai import make_anthropic_stream_fn
from pivot_ledger.feedback import CommandConflict, FeedbackStore
from .analysis import analyze, MODEL
from .contracts import LIMIT, HistoryItem, Receipt, Submission
from .github import ( LeaseLost, sync, retry_delay as _retry_delay, build_failure_result, fallback_analysis,
    _CleanupPending, _JobLease, _TrackedStream, close_tracked_streams, )
log = logging.getLogger(__name__)
MAX_ANALYSIS_FAILURES = 3
retry_delay = _retry_delay
ANALYSIS_TIMEOUT = 150
PUBLISH_TIMEOUT = 150
CLEANUP_TIMEOUT = 1.0
RELEASE_RETRY_INITIAL = 0.1
RELEASE_RETRY_MAX = 5.0
def _release_done(lease, pending, completed):
    pending.discard(completed)
    if completed.done() and not completed.cancelled(): completed.exception()
    if lease.release_task is completed: lease.release_task = None
    lease.first_release.set()
def _claim_done(owner, token, pending, completed):
    pending.discard(completed)
    if owner._claim_cleanups.get(token) is completed: del owner._claim_cleanups[token]
    if completed.done() and not completed.cancelled(): completed.exception()
def _watch_claim(owner, token, completed):
    owner._pending_tasks.discard(completed)
    owner._claim_watches.discard(completed)
    if completed.cancelled():
        owner._start_claim_cleanup(token)
        return
    try:
        if completed.result():
            owner._start_claim_cleanup(token)
    except BaseException:
        owner._start_claim_cleanup(token)
async def _retry_release(action, stop, success, failed):
    delay = RELEASE_RETRY_INITIAL
    while not stop():
        try:
            await asyncio.to_thread(action)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            failed(error)
            await asyncio.sleep(delay)
            delay = min(delay * 2, RELEASE_RETRY_MAX)
        else:
            success()
            return
class Feedback:
    def __init__(self, ledger, settings, catalog):
        self.store, self.settings, self.catalog = FeedbackStore(ledger), settings, catalog
        repository = settings.feedback_repository if settings.feedback_publish else ""
        self.repo = repository or None
        self.wake = asyncio.Event()
        self.router = router(self.store, self.wake)
        self.stream, self._pending_tasks = None, set()
        self._claim_cleanups, self._claim_watches = {}, set()
    _consume = staticmethod(lambda task: task.exception() if task.done() and not task.cancelled() else None)
    _maybe_release = lambda self, lease: self._ensure_release_task(lease) if (
        lease.release_requested and not lease.settled and not lease.end_unproven and not lease.has_active() ) else None
    async def _release_until_settled(self, lease):
        done = lambda: (setattr(lease, "settled", True), lease.first_release.set())
        failed = lambda error: (log.warning("feedback %s lease cleanup (%s)", lease.id, type(error).__name__), lease.first_release.set())
        await _retry_release(lambda: self.store.release(lease.credential), lambda: lease.settled or lease.end_unproven, done, failed)
        lease.first_release.set()
    def _ensure_release_task(self, lease):
        if lease.settled or lease.end_unproven or lease.has_active(): return None
        if lease.release_task is None:
            lease.release_task = task = asyncio.create_task(self._release_until_settled(lease))
            self._pending_tasks.add(task)
            task.add_done_callback(lambda done: _release_done(lease, self._pending_tasks, done))
        return lease.release_task
    async def _request_release(self, lease, wait=False):
        if lease.end_unproven: return False
        lease.release_requested = True
        task = self._ensure_release_task(lease)
        if not wait or task is None: return lease.settled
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
        await _retry_release( lambda: self.store.release_claim(token), lambda: False, lambda: None, lambda error: log.warning(
                "feedback claim cleanup (%s)", type(error).__name__ ), )
        return None
    def _start_claim_cleanup(self, token):
        task = self._claim_cleanups.get(token)
        if task is not None and not task.done(): return task
        task = asyncio.create_task(self._release_claim_token_until_settled(token))
        self._claim_cleanups[token] = task
        self._pending_tasks.add(task)
        task.add_done_callback(lambda done: _claim_done(self, token, self._pending_tasks, done))
        return task
    async def _cleanup_claim_token(self, token, wait=False):
        task = self._start_claim_cleanup(token)
        if not wait: return
        await asyncio.wait({task}, timeout=CLEANUP_TIMEOUT)
    _claim_cleanup_pending = lambda self: bool(self._claim_cleanups) or bool(self._claim_watches)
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
        await self._cleanup_claim_token(token, wait=wait)
    def _watch_late_claim(self, task, token):
        self._pending_tasks.add(task)
        self._claim_watches.add(task)
        task.add_done_callback(lambda done: _watch_claim(self, token, done))
    async def _claim(self):
        if self._claim_cleanup_pending(): return None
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
            self.stream = make_anthropic_stream_fn( base_url=self.settings.model_gateway_url, api_key=self.settings.model_api_key, model=MODEL, )
        capability = self.catalog.capability(MODEL)
        if job["images"] and capability is None and not self.settings.use_fake_router:
            await self._run_blocking(self.catalog.refresh, lease=lease)
            capability = self.catalog.capability(MODEL)
        active, result_error = [], None
        def tracked(*args):
            raw = self.stream(*args)
            iterator = raw if hasattr(raw, "__anext__") else raw.__aiter__()
            wrapper = _TrackedStream(iterator)
            active.append(wrapper)
            return wrapper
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
        return None
    failure_result = lambda self, job, error: build_failure_result(job, error)
    async def _defer(self, lease) -> bool:
        if lease.end_unproven:
            log.warning("feedback %s end unproven", lease.id)
            return True
        if lease.has_active():
            log.warning("feedback %s cleanup pending", lease.id)
            lease.release_requested = True
            await self._request_release(lease)
            return True
        return False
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
        if lease.end_unproven: return None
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
        is_analysis, timeout = ((True, ANALYSIS_TIMEOUT + CLEANUP_TIMEOUT) if job["analysis"] is None else (False, PUBLISH_TIMEOUT))
        work = asyncio.create_task(self.analyze_job(job, lease) if is_analysis else self.publish(job, publish, lease))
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
            return await self._defer(lease)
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
            if await self._defer(lease):
                return True
            log.warning("feedback %s retry (%s)", lease.id, type(error).__name__)
            result = dict(failed=True)
        if await self._defer(lease):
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
        return None
def owner(request: Request, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        device = UUID(request.headers.get("X-Feedback-Device", ""))
        if device.version != 4:
            raise ValueError
    except ValueError:
        raise HTTPException(403, "需要本机反馈标识。") from None
    return sha256(b"user:primary/feedback/" + device.bytes).hexdigest()
def save(store, device, data):
    try:
        submission = Submission.model_validate_json(data)
        images, types = submission.unpack()
    except ValueError as exc:
        if str(exc) == "sensitive":
            raise HTTPException(422, "描述中可能包含凭据，请移除敏感内容后再提交。") from None
        raise HTTPException(422, "请填写描述或添加有效的 PNG、JPEG 截图，单张不超过 8 MB。") from None
    try:
        return Receipt(id=store.accept(device, submission.command, submission.description, images, types))
    except CommandConflict:
        raise HTTPException(409, "该提交编号已使用。") from None
    except Exception:
        raise HTTPException(503, "暂时无法保存，请稍后重试。") from None
def router(store: FeedbackStore, wake: asyncio.Event):
    api = APIRouter(prefix="/api/v1/user/feedback", tags=["feedback"])
    @api.post("", response_model=Receipt)
    async def submit(request: Request, device=Depends(owner)):
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > LIMIT * 4 // 3 + 65536:
                raise HTTPException(413, "截图合计不能超过 12 MB。")
            data.extend(chunk)
        receipt = await asyncio.to_thread(save, store, device, data)
        wake.set()
        return receipt
    @api.get("", response_model=list[HistoryItem])
    def history(offset: int = Query(0, ge=0), device=Depends(owner)):
        result = store.history(device, offset)
        return result
    @api.get("/{item}/images/{index}", response_class=Response, responses={ 200: {"content": { "image/png": {"schema": {"type": "string", "format": "binary"}},
            "image/jpeg": {"schema": {"type": "string", "format": "binary"}}, }}, })
    def original(item: UUID, index: int, device=Depends(owner)):
        row = store.image(device, item, index) if 0 <= index < 6 else None
        if not row:
            raise HTTPException(404, "未找到截图。")
        return Response(row.data, media_type=row.mime, headers={ "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox", })
    return api
