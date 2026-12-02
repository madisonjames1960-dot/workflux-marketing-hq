"""Brand assets and knowledge base. Callers own the transaction.

Order of work on upload: check the file, save it to storage, then write the database row.
If the database write fails the stored file is removed again, so nothing is left behind.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.deps import TenantContext
from app.core.storage import StorageError, get_storage
from app.modules.audit.service import record_event
from app.modules.library import files
from app.modules.library.models import BrandAsset, KnowledgeChunk, KnowledgeDocument

log = logging.getLogger(__name__)

MAX_ASSETS_PER_WORKSPACE = 300
MAX_DOCUMENTS_PER_WORKSPACE = 300
MAX_PASTED_CHARS = 200_000


class LibraryError(ValueError):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def _require_storage() -> None:
    if not get_settings().storage_ready:
        raise LibraryError("File storage is not set up yet. Ask the account owner.", 503)


def _key(tenant: TenantContext, folder: str, ext: str) -> str:
    return (
        f"org/{tenant.organization.id}/ws/{tenant.workspace.id}/{folder}/"
        f"{uuid.uuid4().hex}.{ext}"
    )


def _store(key: str, data: bytes, content_type: str) -> None:
    try:
        get_storage().put(key, data, content_type)
    except StorageError as exc:
        log.error("storage put failed: %s", exc)
        raise LibraryError("Could not save the file right now. Please try again.", 503) from exc


def _forget(key: str | None) -> None:
    if not key:
        return
    try:
        get_storage().delete(key)
    except StorageError as exc:  # the row is gone; a leftover file is only wasted space
        log.warning("storage delete failed for %s: %s", key, exc)


def _audit(db, tenant, action, target_type, target_id, details=None):
    record_event(
        db,
        action=action,
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type=target_type,
        target_id=str(target_id),
        details=details or {},
    )


def _count(db, model, tenant) -> int:
    return db.scalar(
        select(func.count()).select_from(model).where(model.workspace_id == tenant.workspace.id)
    )


# --- Brand assets ----------------------------------------------------------------------

ASSET_EXT = {"png": "png", "jpeg": "jpg", "webp": "webp", "pdf": "pdf", "docx": "docx"}


def upload_asset(
    db: Session,
    tenant: TenantContext,
    *,
    kind: str,
    title: str | None,
    filename: str | None,
    data: bytes,
) -> BrandAsset:
    _require_storage()
    if _count(db, BrandAsset, tenant) >= MAX_ASSETS_PER_WORKSPACE:
        raise LibraryError("This workspace has reached the limit of brand files")
    detected = files.sniff(data)
    width = height = None
    if kind in ("logo", "image"):
        image = files.clean_image(data)
        data, detected, width, height = image.data, image.kind, image.width, image.height
        content_type = files.IMAGE_TYPES[detected]
    elif detected in files.IMAGE_TYPES:
        image = files.clean_image(data)
        data, width, height = image.data, image.width, image.height
        content_type = files.IMAGE_TYPES[detected]
    elif detected in ("pdf", "docx"):
        content_type = files.DOC_TYPES[detected]
    else:
        raise files.FileRejected("Brand files must be PNG, JPG, WebP, PDF or Word (.docx)")

    name = files.safe_filename(filename, f"file.{ASSET_EXT[detected]}")
    key = _key(tenant, "assets", ASSET_EXT[detected])
    _store(key, data, content_type)
    try:
        asset = BrandAsset(
            organization_id=tenant.organization.id,
            workspace_id=tenant.workspace.id,
            kind=kind,
            title=(title or name)[:200],
            filename=name,
            content_type=content_type,
            size_bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
            storage_key=key,
            width=width,
            height=height,
            uploaded_by_user_id=tenant.user.id,
        )
        db.add(asset)
        db.flush()
        _audit(
            db,
            tenant,
            "brand_asset.uploaded",
            "brand_asset",
            asset.id,
            {"kind": kind, "size": len(data)},
        )
    except Exception:
        _forget(key)
        raise
    return asset


def list_assets(db: Session, tenant: TenantContext) -> list[BrandAsset]:
    return list(
        db.scalars(
            select(BrandAsset)
            .where(BrandAsset.workspace_id == tenant.workspace.id)
            .order_by(BrandAsset.created_at.desc())
        )
    )


def get_asset(db: Session, tenant: TenantContext, asset_id: uuid.UUID) -> BrandAsset:
    asset = db.get(BrandAsset, asset_id)
    if asset is None or asset.workspace_id != tenant.workspace.id:
        raise LibraryError("File not found", 404)
    return asset


def delete_asset(db: Session, tenant: TenantContext, asset_id: uuid.UUID) -> str:
    asset = get_asset(db, tenant, asset_id)
    key = asset.storage_key
    _audit(db, tenant, "brand_asset.deleted", "brand_asset", asset.id, {"kind": asset.kind})
    db.delete(asset)  # brand_profiles.logo_asset_id is cleared by the foreign key
    db.flush()
    return key


# --- Knowledge base --------------------------------------------------------------------


def _save_chunks(db, tenant, doc: KnowledgeDocument, text_: str) -> None:
    for i, piece in enumerate(files.chunk_text(text_)):
        db.add(
            KnowledgeChunk(
                organization_id=tenant.organization.id,
                workspace_id=tenant.workspace.id,
                document_id=doc.id,
                position=i,
                content=piece,
            )
        )


def _check_new_document(db, tenant, digest: str) -> None:
    if _count(db, KnowledgeDocument, tenant) >= MAX_DOCUMENTS_PER_WORKSPACE:
        raise LibraryError("This workspace has reached the limit of knowledge documents")
    existing = db.scalar(
        select(KnowledgeDocument.title).where(
            KnowledgeDocument.workspace_id == tenant.workspace.id,
            KnowledgeDocument.sha256 == digest,
        )
    )
    if existing:
        raise LibraryError(f'This file is already in the knowledge base as "{existing}"', 409)


def upload_document(
    db: Session, tenant: TenantContext, *, title: str | None, filename: str | None, data: bytes
) -> KnowledgeDocument:
    _require_storage()
    digest = hashlib.sha256(data).hexdigest()
    _check_new_document(db, tenant, digest)
    kind = files.sniff(data)
    if kind not in files.DOC_TYPES:
        raise files.FileRejected("Knowledge files must be PDF, Word (.docx) or plain text")
    body = files.extract_text(kind, data)
    if len(body) < 20:
        raise files.FileRejected(
            "No readable text found. Scanned PDFs (photos of pages) are not supported yet."
        )
    name = files.safe_filename(filename, f"document.{kind}")
    key = _key(tenant, "knowledge", kind)
    _store(key, data, files.DOC_TYPES[kind])
    try:
        doc = KnowledgeDocument(
            organization_id=tenant.organization.id,
            workspace_id=tenant.workspace.id,
            title=(title or name)[:200],
            source="upload",
            filename=name,
            content_type=files.DOC_TYPES[kind],
            size_bytes=len(data),
            sha256=digest,
            storage_key=key,
            status="ready",
            char_count=len(body),
            approval_status="pending",
            uploaded_by_user_id=tenant.user.id,
        )
        db.add(doc)
        db.flush()
        _save_chunks(db, tenant, doc, body)
        db.flush()
        _audit(
            db,
            tenant,
            "knowledge.uploaded",
            "knowledge_document",
            doc.id,
            {"type": kind, "chars": len(body)},
        )
    except Exception:
        _forget(key)
        raise
    return doc


def add_text_document(
    db: Session, tenant: TenantContext, *, title: str, content: str
) -> KnowledgeDocument:
    body = files.normalise_text(content)
    if len(body) < 20:
        raise LibraryError("Please write at least 20 characters")
    if len(body) > MAX_PASTED_CHARS:
        raise LibraryError("Text is too long; upload it as a file instead")
    digest = hashlib.sha256(body.encode()).hexdigest()
    _check_new_document(db, tenant, digest)
    doc = KnowledgeDocument(
        organization_id=tenant.organization.id,
        workspace_id=tenant.workspace.id,
        title=title,
        source="text",
        size_bytes=len(body.encode()),
        sha256=digest,
        status="ready",
        char_count=len(body),
        approval_status="pending",
        uploaded_by_user_id=tenant.user.id,
    )
    db.add(doc)
    db.flush()
    _save_chunks(db, tenant, doc, body)
    db.flush()
    _audit(db, tenant, "knowledge.added", "knowledge_document", doc.id, {"chars": len(body)})
    return doc


def list_documents(db: Session, tenant: TenantContext) -> list[KnowledgeDocument]:
    return list(
        db.scalars(
            select(KnowledgeDocument)
            .where(KnowledgeDocument.workspace_id == tenant.workspace.id)
            .order_by(KnowledgeDocument.created_at.desc())
        )
    )


def get_document(db: Session, tenant: TenantContext, doc_id: uuid.UUID) -> KnowledgeDocument:
    doc = db.get(KnowledgeDocument, doc_id)
    if doc is None or doc.workspace_id != tenant.workspace.id:
        raise LibraryError("Document not found", 404)
    return doc


def document_text(db: Session, doc: KnowledgeDocument, max_chars: int = 5000) -> str:
    out, total = [], 0
    for piece in db.scalars(
        select(KnowledgeChunk.content)
        .where(KnowledgeChunk.document_id == doc.id)
        .order_by(KnowledgeChunk.position)
    ):
        out.append(piece)
        total += len(piece)
        if total >= max_chars:
            break
    return "\n\n".join(out)[:max_chars]


def review_document(
    db: Session, tenant: TenantContext, doc_id: uuid.UUID, decision: str
) -> KnowledgeDocument:
    doc = get_document(db, tenant, doc_id)
    doc.approval_status = decision
    doc.reviewed_by_user_id = tenant.user.id
    doc.reviewed_at = datetime.now(UTC)
    db.flush()
    _audit(db, tenant, f"knowledge.{decision}", "knowledge_document", doc.id)
    return doc


def delete_document(db: Session, tenant: TenantContext, doc_id: uuid.UUID) -> str | None:
    doc = get_document(db, tenant, doc_id)
    key = doc.storage_key
    _audit(db, tenant, "knowledge.deleted", "knowledge_document", doc.id)
    db.delete(doc)
    db.flush()
    return key


def search(
    db: Session, tenant: TenantContext, query: str, *, approved_only: bool = True, limit: int = 10
) -> list[dict]:
    """Full-text search over the current workspace. The AI employees (Phase 3+) use this with
    approved_only=True, so they never read a document nobody has approved."""
    query = query.strip()[:200]
    if not query:
        return []
    rows = db.execute(
        text("""
        SELECT c.document_id, d.title, c.position,
               ts_rank(c.search, q) AS rank,
               ts_headline('english', c.content, q,
                           'MaxWords=40, MinWords=15, StartSel=«, StopSel=», MaxFragments=2')
                 AS snippet
        FROM knowledge_chunks c
        JOIN knowledge_documents d ON d.id = c.document_id,
             websearch_to_tsquery('english', :q) AS q
        WHERE c.workspace_id = :ws AND c.search @@ q
          AND (:all OR d.approval_status = 'approved')
        ORDER BY rank DESC, c.position
        LIMIT :limit
    """),
        {"q": query, "ws": tenant.workspace.id, "all": not approved_only, "limit": limit},
    )
    return [
        {
            "document_id": r.document_id,
            "title": r.title,
            "position": r.position,
            "rank": round(float(r.rank), 4),
            "snippet": r.snippet,
        }
        for r in rows
    ]


def read_file(key: str) -> bytes:
    try:
        return get_storage().get(key)
    except StorageError as exc:
        log.error("storage get failed: %s", exc)
        raise LibraryError("Could not load the file right now", 503) from exc


def forget_file(key: str | None) -> None:
    _forget(key)
