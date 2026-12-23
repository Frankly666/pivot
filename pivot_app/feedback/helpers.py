"""Lease tracking, stream cleanup, and fallback analysis helpers for feedback runtime."""

from __future__ import annotations

import asyncio
import logging
import random

from .contracts import Analysis
from .github import GitHubError

log = logging.getLogger(__name__)
PAUSE_DELAY = 3600
MAX_RETRY_AFTER = 86400
KNOWN_CODES = {"github_auth", "github_repo", "github_rate_limit", "github_timeout", "github_unknown"}


def retry_delay(failures):
    base = min(3600, 15 * 2 ** min(8, max(0, failures)))
    jitter = random.randint(0, max(1, base // 4))
    return min(3600, base + jitter)


def build_failure_result(job, error):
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


def fallback_analysis(job):
    description = (job.get("description") or "").strip()
    count = len(job.get("media") or [])
    excerpt = description[:300] + ("…" if len(description) > 300 else "")
    summary = (
        "模型整理未完成，以下仅据原文与图数待人工核实："
        + (f"原文：{excerpt}；" if excerpt else "原文：（无）；")
        + f"截图 {count} 张。"
    )
    result = Analysis(
        title="非模型整理（待核实）",
        category="其他",
        summary=summary[:800],
        actual="未说明",
        expected="未说明",
        investigation="请人工查看本地原文与原图。",
    ).model_dump()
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


async def close_tracked_streams(active, lease, result_error):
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
