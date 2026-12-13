import asyncio
import logging

from pivot_ai import make_anthropic_stream_fn
from pivot_ledger.feedback import FeedbackStore
from .analysis import analyze, MODEL
from .api import router
from .github import sync

log = logging.getLogger(__name__)


class Feedback:
    def __init__(self, ledger, settings, catalog):
        self.store = FeedbackStore(ledger)
        self.settings = settings
        self.catalog = catalog
        self.repo = settings.feedback_repository if settings.feedback_publish else None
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
                if job["analysis"] is None:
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
