"""Brand files and knowledge base endpoints (current workspace only)."""

import uuid
from datetime import datetime
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import TenantContext, get_tenant, require_permission
from app.modules.library import files, service

router = APIRouter(prefix="/api", tags=["library"])


class AssetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: str
    title: str
    filename: str
    content_type: str
    size_bytes: int
    width: int | None
    height: int | None
    created_at: datetime


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    title: str
    source: str
    filename: str | None
    content_type: str | None
    size_bytes: int
    char_count: int
    status: str
    approval_status: str
    reviewed_at: datetime | None
    created_at: datetime


class DocumentDetail(DocumentOut):
    preview: str


class TextDocumentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=service.MAX_PASTED_CHARS * 2)


class ReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approved", "rejected", "pending"]


def _read_upload(upload: UploadFile) -> bytes:
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = upload.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"File is too big (max {get_settings().max_upload_mb} MB)")
    if not data:
        raise HTTPException(400, "The file is empty")
    return data


def _run(db: Session, fn, *args, **kwargs):
    try:
        return fn(db, *args, **kwargs)
    except files.FileRejected as exc:
        db.rollback()
        raise HTTPException(400, str(exc)) from exc
    except service.LibraryError as exc:
        db.rollback()
        raise HTTPException(exc.status_code, str(exc)) from exc


def _file_response(data: bytes, content_type: str, filename: str, inline: bool) -> Response:
    disposition = "inline" if inline else "attachment"
    return Response(
        content=data,
        media_type=content_type,
        headers={
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(filename)}",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; img-src 'self'; sandbox",
            "Cache-Control": "private, max-age=300",
        },
    )


# --- Brand assets ----------------------------------------------------------------------


@router.get("/brand-assets", response_model=list[AssetOut])
def list_assets(tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)):
    return service.list_assets(db, tenant)


@router.post("/brand-assets", response_model=AssetOut, status_code=201)
def upload_asset(
    file: UploadFile = File(...),
    kind: Literal["logo", "image", "brand_guidelines", "other"] = Form(...),
    title: str | None = Form(None, max_length=200),
    tenant: TenantContext = Depends(require_permission("brand.manage")),
    db: Session = Depends(get_db),
):
    data = _read_upload(file)
    asset = _run(
        db, service.upload_asset, tenant, kind=kind, title=title, filename=file.filename, data=data
    )
    out = AssetOut.model_validate(asset)
    try:
        db.commit()
    except Exception:
        service.forget_file(asset.storage_key)
        raise
    return out


@router.get("/brand-assets/{asset_id}/file")
def download_asset(
    asset_id: uuid.UUID, tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)
):
    asset = _run(db, service.get_asset, tenant, asset_id)
    data = _run(db, lambda _db, k: service.read_file(k), asset.storage_key)
    return _file_response(
        data, asset.content_type, asset.filename, inline=asset.content_type.startswith("image/")
    )


@router.delete("/brand-assets/{asset_id}", status_code=204)
def delete_asset(
    asset_id: uuid.UUID,
    tenant: TenantContext = Depends(require_permission("brand.manage")),
    db: Session = Depends(get_db),
):
    key = _run(db, service.delete_asset, tenant, asset_id)
    db.commit()
    service.forget_file(key)
    return Response(status_code=204)


# --- Knowledge base --------------------------------------------------------------------


@router.get("/knowledge", response_model=list[DocumentOut])
def list_documents(tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)):
    return service.list_documents(db, tenant)


@router.post("/knowledge/upload", response_model=DocumentOut, status_code=201)
def upload_document(
    file: UploadFile = File(...),
    title: str | None = Form(None, max_length=200),
    tenant: TenantContext = Depends(require_permission("brand.manage")),
    db: Session = Depends(get_db),
):
    data = _read_upload(file)
    doc = _run(db, service.upload_document, tenant, title=title, filename=file.filename, data=data)
    out = DocumentOut.model_validate(doc)
    try:
        db.commit()
    except Exception:
        service.forget_file(doc.storage_key)
        raise
    return out


@router.post("/knowledge/text", response_model=DocumentOut, status_code=201)
def add_text(
    body: TextDocumentIn,
    tenant: TenantContext = Depends(require_permission("brand.manage")),
    db: Session = Depends(get_db),
):
    doc = _run(
        db, service.add_text_document, tenant, title=body.title.strip(), content=body.content
    )
    out = DocumentOut.model_validate(doc)
    db.commit()
    return out


@router.get("/knowledge/search")
def search(
    q: str = Query(..., min_length=1, max_length=200),
    include_unapproved: bool = False,
    tenant: TenantContext = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    return {"results": service.search(db, tenant, q, approved_only=not include_unapproved)}


@router.get("/knowledge/{doc_id}", response_model=DocumentDetail)
def get_document(
    doc_id: uuid.UUID, tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)
):
    doc = _run(db, service.get_document, tenant, doc_id)
    return DocumentDetail(
        **DocumentOut.model_validate(doc).model_dump(), preview=service.document_text(db, doc)
    )


@router.get("/knowledge/{doc_id}/file")
def download_document(
    doc_id: uuid.UUID, tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)
):
    doc = _run(db, service.get_document, tenant, doc_id)
    if not doc.storage_key:
        raise HTTPException(404, "This document was typed in, so there is no file")
    data = _run(db, lambda _db, k: service.read_file(k), doc.storage_key)
    return _file_response(data, doc.content_type, doc.filename, inline=False)


@router.post("/knowledge/{doc_id}/review", response_model=DocumentOut)
def review_document(
    doc_id: uuid.UUID,
    body: ReviewIn,
    tenant: TenantContext = Depends(require_permission("content.approve")),
    db: Session = Depends(get_db),
):
    doc = _run(db, service.review_document, tenant, doc_id, body.decision)
    out = DocumentOut.model_validate(doc)
    db.commit()
    return out


@router.delete("/knowledge/{doc_id}", status_code=204)
def delete_document(
    doc_id: uuid.UUID,
    tenant: TenantContext = Depends(require_permission("brand.manage")),
    db: Session = Depends(get_db),
):
    key = _run(db, service.delete_document, tenant, doc_id)
    db.commit()
    service.forget_file(key)
    return Response(status_code=204)
