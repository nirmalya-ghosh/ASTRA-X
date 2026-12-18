"""Redis-backed detection worker. Run in a prefork Celery process."""

import asyncio

from celery import Celery

from app.config import settings
from app.db.models import engine

worker = Celery("astrax", broker=settings.broker_url)
worker.conf.update(
    worker_prefetch_multiplier=1,
    task_ignore_result=True,
    broker_connection_retry_on_startup=True,
)


@worker.task(acks_late=True, reject_on_worker_lost=True)
def detect(*args):
    from app.api.v1.detection import _run_detection_pipeline

    async def run():
        try:
            await _run_detection_pipeline(*args)
        finally:
            await engine.dispose()

    asyncio.run(run())
