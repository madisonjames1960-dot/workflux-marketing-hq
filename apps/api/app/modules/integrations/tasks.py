"""Background publishing: posts approved content to a connected account at its time.

Runs on the same job queue as the AI work. Before sending it re-checks that the content is
still scheduled (or approved, for "publish now"), unchanged since it was approved (same
version) and still pointed at the same, active connection. Otherwise nothing is sent.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.ai.context import Scope
from app.ai.jobs import JobInputError, RetryableTaskError, handler
from app.core.crypto import decrypt
from app.modules.content.models import ContentItem, ContentReview
from app.modules.integrations import publishers
from app.modules.integrations.models import ConnectedAccount, PublishAttempt


def secret_of(account: ConnectedAccount) -> str:
    from app.modules.integrations.router import key_context

    return decrypt(account.secret_encrypted or "", key_context(account.id))


def _attempt(db, item, account, status, *, external_id=None, error=None):
    db.add(
        PublishAttempt(
            organization_id=item.organization_id,
            workspace_id=item.workspace_id,
            content_item_id=item.id,
            account_id=account.id if account else None,
            status=status,
            external_id=external_id,
            error=(error or "")[:300] or None,
            details={},
        )
    )


def message_for(item: ContentItem) -> str:
    """Social networks get the text only; the title is for the team."""
    return item.body.strip()


@handler("publish_content")
def publish_content(db: Session, scope: Scope, payload: dict, user_id) -> dict:
    try:
        item_id = uuid.UUID(str(payload["item_id"]))
        account_id = uuid.UUID(str(payload["account_id"]))
        version = int(payload["version"])
    except (KeyError, ValueError, TypeError):
        raise JobInputError("Bad publish request") from None
    # Lock the content row so two posting tasks can never send the same thing twice.
    item = db.get(ContentItem, item_id, with_for_update=True)
    if item is None or item.workspace_id != scope.workspace.id:
        return {"result": "skipped", "reason": "content no longer exists"}
    if (
        item.status not in ("scheduled", "approved")
        or item.version != version
        or item.publish_account_id != account_id
    ):
        return {"result": "skipped", "reason": "content changed or was unscheduled"}
    account = db.get(ConnectedAccount, account_id)
    if account is None or account.workspace_id != item.workspace_id:
        _attempt(db, item, None, "error", error="The connection was removed")
        raise JobInputError("The connection was removed")
    if account.status == "disabled":
        _attempt(db, item, account, "error", error="The connection is switched off")
        raise JobInputError("The connection is switched off")

    try:
        if account.provider == "webhook":
            external = publishers.send_webhook(
                account.config["url"],
                secret_of(account),
                {
                    "event": "content.published",
                    "content": {
                        "id": str(item.id),
                        "kind": item.kind,
                        "channel": item.channel,
                        "title": item.title,
                        "text": item.body,
                        "notes": item.notes,
                        "version": item.version,
                        "scheduled_for": item.scheduled_for,
                    },
                    "workspace": scope.workspace.name,
                },
            )
        elif account.provider == "facebook_page":
            external = publishers.facebook_post(
                account.config["page_id"], secret_of(account), message_for(item)
            )
        else:
            raise publishers.PublishError("Unknown connection type", retryable=False)
    except publishers.PublishError as exc:
        _attempt(db, item, account, "error", error=str(exc))
        if exc.retryable:
            raise RetryableTaskError(str(exc)) from None
        account.status, account.last_error = "error", str(exc)[:300]
        raise JobInputError(str(exc)) from None

    item.status = "published"
    item.published_at = datetime.now(UTC)
    db.add(
        ContentReview(
            organization_id=item.organization_id,
            workspace_id=item.workspace_id,
            content_item_id=item.id,
            actor_user_id=None,
            action="published",
            comment=f"Posted automatically to {account.name}",
            version=item.version,
        )
    )
    _attempt(db, item, account, "ok", external_id=external)
    account.status, account.last_error = "active", None
    db.flush()
    return {"result": "published", "account": account.name, "external_id": external}
