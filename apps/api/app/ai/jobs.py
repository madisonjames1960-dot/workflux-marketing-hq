"""Background AI jobs.

Flow: a feature calls `enqueue` -> a row in ai_jobs (tenant data) and one in ai_job_queue
(ids only). The worker claims the next queue row with FOR UPDATE SKIP LOCKED (safe with
several workers), switches into that organisation, runs the job's handler and saves the
result. Short AI outages are retried with a delay; other errors fail the job with a plain
message. A crashed worker's claim expires, so the job is picked up again.
"""

from __future__ import annotations

import logging
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from app.ai.context import Scope
from app.ai.gateway import AIError, AIProviderFailed
from app.ai.models import AIJob, AIJobQueue
from app.core.tenancy import clear_tenant_context, set_tenant_context

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
LOCK_MINUTES = 5
RETRY_BACKOFF = (30, 120)  # seconds before attempt 2 and 3

Handler = Callable[[Session, Scope, dict, uuid.UUID | None], dict]
HANDLERS: dict[str, Handler] = {}


class JobInputError(ValueError):
    """The job's input is unusable; retrying will not help."""


class RetryableTaskError(RuntimeError):
    """A short problem (e.g. an answer in the wrong format) that may pass on a new try."""


# Provider problems that the gateway already retried a few times and may pass later.
RETRYABLE_CODES = {"rate_limited", "timeout", "network", "bad_response"}


def _retryable(exc: Exception) -> bool:
    if isinstance(exc, RetryableTaskError):
        return True
    if isinstance(exc, AIProviderFailed):
        return exc.code in RETRYABLE_CODES or exc.code.startswith("provider_5")
    return False


def handler(kind: str):
    def register(fn: Handler) -> Handler:
        HANDLERS[kind] = fn
        return fn

    return register


def enqueue(
    db: Session,
    *,
    organization_id,
    workspace_id,
    user_id,
    kind: str,
    payload: dict,
    employee: str | None = None,
    task_type: str | None = None,
    parent_job_id=None,
    run_after: datetime | None = None,
) -> AIJob:
    if kind not in HANDLERS:
        raise ValueError(f"unknown job kind {kind}")
    job = AIJob(
        organization_id=organization_id,
        workspace_id=workspace_id,
        created_by_user_id=user_id,
        kind=kind,
        status="queued",
        input=payload,
        employee=employee,
        task_type=task_type,
        parent_job_id=parent_job_id,
    )
    db.add(job)
    db.flush()
    queue = AIJobQueue(job_id=job.id, organization_id=organization_id)
    if run_after is not None:
        queue.run_after = run_after
    db.add(queue)
    db.flush()
    return job


def cancel(db: Session, job: AIJob) -> AIJob:
    if job.status in ("queued", "running"):
        job.status = "cancelled"
        job.finished_at = datetime.now(UTC)
        db.execute(delete(AIJobQueue).where(AIJobQueue.job_id == job.id))
        db.flush()
    return job


def claim_next(db: Session) -> tuple[uuid.UUID, uuid.UUID, int] | None:
    """Lock the next due job for this worker. Returns (job_id, org_id, attempt) or None."""
    row = db.execute(
        text("""
        UPDATE ai_job_queue q
           SET locked_until = now() + make_interval(mins => :mins),
               attempts = q.attempts + 1
         WHERE q.job_id = (
               SELECT job_id FROM ai_job_queue
                WHERE run_after <= now()
                  AND (locked_until IS NULL OR locked_until < now())
                ORDER BY run_after
                FOR UPDATE SKIP LOCKED
                LIMIT 1)
     RETURNING q.job_id, q.organization_id, q.attempts
    """),
        {"mins": LOCK_MINUTES},
    ).first()
    return (row.job_id, row.organization_id, row.attempts) if row else None


def run_job(db: Session, job_id: uuid.UUID, org_id: uuid.UUID, attempt: int) -> str:
    """Run one claimed job inside its organisation. Returns the job's new status.
    The caller commits."""
    from app.modules.identity.models import User
    from app.modules.organizations.models import Organization, Workspace

    set_tenant_context(db, org_id, None)
    job = db.get(AIJob, job_id)
    if job is None or job.status in ("cancelled", "succeeded", "failed"):
        db.execute(delete(AIJobQueue).where(AIJobQueue.job_id == job_id))
        return job.status if job else "missing"

    from app.modules.billing.service import is_read_only, postpone_job
    from app.modules.organizations import approval

    org_row = db.get(Organization, org_id)
    if org_row is not None and not approval.is_approved(org_row):
        # Access was removed (or never approved): the work waits until it is approved again.
        postpone_job(db, job_id)
        return "paused"
    if is_read_only(db, org_id):
        # The plan has ended: the work waits and carries on by itself once they pay.
        postpone_job(db, job_id)
        return "paused"

    job.status, job.attempts = "running", attempt
    job.started_at = job.started_at or datetime.now(UTC)
    db.flush()
    scope = Scope(
        organization=db.get(Organization, org_id),
        workspace=db.get(Workspace, job.workspace_id),
        user=db.get(User, job.created_by_user_id) if job.created_by_user_id else None,
        task_id=job.id,
    )
    fn = HANDLERS.get(job.kind)
    try:
        if fn is None:
            raise JobInputError(f"No handler for {job.kind}")
        output = fn(db, scope, job.input, job.created_by_user_id)
    except (AIError, RetryableTaskError) as exc:
        if _retryable(exc) and attempt < MAX_ATTEMPTS:
            job.status = "queued"
            job.error = str(exc)[:300]
            db.execute(
                text(
                    "UPDATE ai_job_queue SET locked_until = NULL, "
                    "run_after = now() + make_interval(secs => :s) WHERE job_id = :j"
                ),
                {"s": RETRY_BACKOFF[attempt - 1], "j": job_id},
            )
            return "queued"
        return _finish(db, job, "failed", error=_message(exc))
    except JobInputError as exc:
        return _finish(db, job, "failed", error=str(exc))
    except Exception:
        log.exception("ai job %s crashed", job_id)
        # Throw away the handler's half-done writes, then mark the job failed.
        db.rollback()
        set_tenant_context(db, org_id, None)
        job = db.get(AIJob, job_id)
        job.attempts = attempt
        return _finish(db, job, "failed", error="Something went wrong while doing this task.")
    db.refresh(job)
    if job.status == "cancelled":  # cancelled while it ran: keep it cancelled
        db.execute(delete(AIJobQueue).where(AIJobQueue.job_id == job_id))
        return "cancelled"
    return _finish(db, job, "succeeded", output=output)


def _message(exc: Exception) -> str:
    return str(exc)


def _finish(db: Session, job: AIJob, status: str, *, output=None, error=None) -> str:
    job.status = status
    job.output = output
    job.error = error[:300] if error else None
    job.finished_at = datetime.now(UTC)
    db.execute(delete(AIJobQueue).where(AIJobQueue.job_id == job.id))
    db.flush()
    return status


def process_one(session_factory: Callable[[], Session]) -> bool:
    """Claim and run one job in its own transactions. Returns False when nothing was due."""
    with session_factory() as db:
        claimed = claim_next(db)
        db.commit()
    if not claimed:
        return False
    job_id, org_id, attempt = claimed
    with session_factory() as db:
        try:
            status = run_job(db, job_id, org_id, attempt)
            db.commit()
            log.info("ai job %s -> %s", job_id, status)
        except Exception:
            db.rollback()
            log.exception("ai job %s could not be saved; it will be retried", job_id)
        finally:
            clear_tenant_context(db)
    return True


class Worker:
    """Runs jobs in a background thread. Used inside the web process on the free staging
    plan; production runs the same loop in a separate worker service."""

    def __init__(self, session_factory, poll_seconds: float = 2.0) -> None:
        self.session_factory = session_factory
        self.poll_seconds = poll_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="ai-worker", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 10) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout)

    def _loop(self) -> None:
        log.info("ai worker started")
        while not self._stop.is_set():
            try:
                busy = process_one(self.session_factory)
            except Exception:
                log.exception("ai worker loop error")
                busy = False
            if not busy:
                self._stop.wait(self.poll_seconds)


def recent_jobs(db: Session, workspace_id: uuid.UUID, limit: int = 20) -> list[AIJob]:
    return list(
        db.scalars(
            select(AIJob)
            .where(AIJob.workspace_id == workspace_id)
            .order_by(AIJob.created_at.desc())
            .limit(limit)
        )
    )
