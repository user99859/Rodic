"""Background worker polling the jobs table with FOR UPDATE SKIP LOCKED."""

import logging
import signal
import time
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import Job
from app.db.session import SessionLocal
from app.ingestion.embedder import get_embedder
from app.ingestion.pipeline import process_document

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [worker] %(levelname)s %(message)s",
)
logger = logging.getLogger("rodicrag.worker")

_stop_requested = False


def _handle_signal(signum: int, _frame: object) -> None:
    global _stop_requested
    logger.info("Received signal %s; stopping worker loop after current tick.", signum)
    _stop_requested = True


def claim_next_job(db: Session) -> Job | None:
    """Lock and return one queued job without blocking peer workers."""
    stmt = (
        select(Job)
        .where(Job.status == "queued")
        .order_by(Job.id.asc())
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    job = db.scalar(stmt)
    if job is None:
        return None
    job.status = "processing"
    job.attempts += 1
    job.locked_at = datetime.now(UTC)
    db.commit()
    db.refresh(job)
    return job


def run_worker_loop() -> None:
    """Poll the jobs table until a shutdown signal is received."""
    settings = get_settings()
    poll_seconds = settings.worker_poll_seconds
    logger.info("Worker started (poll interval: %.1fs); loading embedder...", poll_seconds)
    embedder = get_embedder()
    logger.info("Embedder ready; polling jobs table.")

    while not _stop_requested:
        with SessionLocal() as db:
            job = claim_next_job(db)
            if job is not None:
                logger.info("Processing job id=%s document_id=%s", job.id, job.document_id)
                doc = process_document(db, job.document_id, embedder=embedder)
                logger.info(
                    "Finished job id=%s document_id=%s status=%s",
                    job.id,
                    job.document_id,
                    doc.status,
                )
                continue
        time.sleep(poll_seconds)

    logger.info("Worker stopped cleanly.")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)
    run_worker_loop()
