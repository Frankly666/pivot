import asyncio
import logging
from uuid import uuid4

from sqlalchemy import text
from pivot_ai import make_anthropic_stream_fn
from pivot_ledger.feedback import FeedbackStore
from pivot_ledger.feedback_schema import installed
from .analysis import analyze, MODEL
from .api import router
from .github import sync

log = logging.getLogger(__name__)


class _FeedbackStore(FeedbackStore):
    def claim(self, repo):
        with self.ledger._tx() as db:
            if not self.ledger.accepts_new_work or not installed(db):
                return None
            return db.execute(text("""
                UPDATE feedback_inbox SET lease=:lease, due=now()+interval '5 minutes',
                    destination=CASE WHEN :enabled THEN coalesce(destination,:repo) ELSE destination END
                WHERE id=(
                    SELECT id FROM feedback_inbox WHERE due<=now() AND
                        CASE WHEN :enabled THEN destination IS NULL OR destination=:repo
                             ELSE analysis IS NULL END
                    ORDER BY due, id FOR UPDATE SKIP LOCKED LIMIT 1
                )
                RETURNING id, lease, description, created_at, analysis, failures, issue,
                    media, CASE WHEN analysis IS NULL THEN images END AS images, destination
            """), dict(lease=uuid4(), enabled=bool(repo), repo=repo)).mappings().first()


class Feedback:
    def __init__(self, ledger, settings, catalog):
        self.store = _FeedbackStore(ledger)
        self.settings = settings
        self.catalog = catalog
        repository = settings.feedback_repository if settings.feedback_publish else ""
        self.repo = repository or None
        self.wake = asyncio.Event()
        self.router = router(self.store, self.wake)
        self.stream = None

    async def summarize(self, job):
        if not self.stream:
            if self.settings.use_fake_router:
                raise RuntimeError("offline")
            self.stream = make_anthropic_stream_fn(
                base_url=self.settings.model_gateway_url, api_key=self.settings.model_api_key, model=MODEL,
            )
        capability = self.catalog.capability(MODEL)
        if job["images"] and capability is None and not self.settings.use_fake_router:
            await asyncio.to_thread(self.catalog.refresh)
            capability = self.catalog.capability(MODEL)
        result = await analyze(job, self.stream, bool(capability and capability.image_input))
        return dict(analysis=result.model_dump(), status="processing")

    async def step(self, publish=sync):
        job = await asyncio.to_thread(self.store.claim, self.repo)
        if not job:
            return False
        try:
            async with asyncio.timeout(150):
                if job["analysis"] is None and self.repo is None:
                    result = await self.summarize(job)
                else:
                    issue, status = await publish(job)
                    result = dict(issue=issue, status=status)
        except Exception as error:
            # Never log upstream bodies, submitted text, filenames or model output.
            log.warning("feedback %s retry (%s)", job["id"], type(error).__name__)
            result = dict(failed=True)
        await asyncio.to_thread(self.store.finish, job, **result)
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
