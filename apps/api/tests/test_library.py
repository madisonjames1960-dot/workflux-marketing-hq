"""Phase 2.2: brand files, knowledge base, safe uploads, storage."""

import io
import uuid

import pytest
from PIL import Image
from sqlalchemy import func, select

from app.core.storage import get_storage
from app.core.tenancy import set_tenant_context
from app.modules.library import files
from app.modules.library.models import KnowledgeChunk, KnowledgeDocument

PW = "Library-Pass-Strong-7"


def register(api, email, org="Mama Put Kitchen", kind="business"):
    api.cookies.clear()
    r = api.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": PW,
            "full_name": "Owner Test",
            "organization_name": org,
            "organization_kind": kind,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def h(s):
    return {"X-CSRF-Token": s["csrf_token"]}


def png(size=(64, 32), colour=(194, 65, 12)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "PNG")
    return out.getvalue()


def jpeg_with_gps() -> bytes:
    img = Image.new("RGB", (40, 40), (10, 200, 10))
    exif = Image.Exif()
    exif[0x010F] = "SecretCam"  # camera maker
    exif[0x8825] = {1: "N", 2: (6.0, 27.0, 0.0)}  # GPS block
    out = io.BytesIO()
    img.save(out, "JPEG", exif=exif.tobytes())
    return out.getvalue()


def pdf(text: str) -> bytes:
    """A tiny but real one-page PDF containing `text`."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    )
    return out.getvalue()


def docx_file(paragraphs: list[str]) -> bytes:
    import docx

    d = docx.Document()
    for p in paragraphs:
        d.add_paragraph(p)
    t = d.add_table(rows=1, cols=2)
    t.rows[0].cells[0].text = "Opening hours"
    t.rows[0].cells[1].text = "8am to 9pm daily"
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def upload_asset(api, s, data, kind="logo", name="logo.png"):
    return api.post(
        "/api/brand-assets",
        headers=h(s),
        data={"kind": kind},
        files={"file": (name, data, "application/octet-stream")},
    )


def upload_doc(api, s, data, name="menu.pdf", title=None):
    form = {"title": title} if title else {}
    return api.post(
        "/api/knowledge/upload",
        headers=h(s),
        data=form,
        files={"file": (name, data, "application/octet-stream")},
    )


# --- File checks (no web) --------------------------------------------------------------


def test_sniff_uses_content_not_name():
    assert files.sniff(png()) == "png"
    assert files.sniff(pdf("hello")) == "pdf"
    assert files.sniff(docx_file(["hi"])) == "docx"
    assert files.sniff(b"plain words") == "txt"
    assert files.sniff(b"<svg xmlns='http://www.w3.org/2000/svg'><script/></svg>") == "txt"
    assert files.sniff(b"MZ\x90\x00\x03\x00\x00\x00") is None  # a Windows program


def test_images_are_redrawn_without_hidden_data():
    raw = jpeg_with_gps()
    assert b"SecretCam" in raw
    clean = files.clean_image(raw)
    assert b"SecretCam" not in clean.data and clean.kind == "jpeg"
    assert Image.open(io.BytesIO(clean.data)).getexif() == {}


def test_safe_filename():
    assert files.safe_filename("../../etc/passwd", "x") == "passwd"
    assert files.safe_filename('a<script>".png', "x") == "a_script_.png"
    assert files.safe_filename("", "fallback.png") == "fallback.png"


def test_chunking_keeps_pieces_small_and_complete():
    text = "\n\n".join(f"Paragraph {i} " + "word " * 100 for i in range(10))
    chunks = files.chunk_text(text, size=1200)
    assert all(len(c) <= 1200 for c in chunks)
    assert "".join(chunks).count("Paragraph") == 10


def test_text_extraction_from_pdf_and_docx():
    assert "Amala special" in files.extract_text("pdf", pdf("Amala special every Friday"))
    out = files.extract_text("docx", docx_file(["We cook with love."]))
    assert "We cook with love." in out and "8am to 9pm daily" in out


def test_extraction_time_limit():
    with pytest.raises(files.FileRejected, match="too long"):
        files.extract_text("pdf", pdf("slow"), timeout=0.001)


def test_broken_pdf_is_refused_politely():
    with pytest.raises(files.FileRejected, match="damaged"):
        files.extract_text("pdf", b"%PDF-1.4\nnot really a pdf")


# --- Brand assets ----------------------------------------------------------------------


def test_upload_logo_set_it_and_download(api):
    s = register(api, "a@mamaput.ng")
    r = upload_asset(api, s, png())
    assert r.status_code == 201, r.text
    asset = r.json()
    assert asset["content_type"] == "image/png" and asset["width"] == 64

    r = api.patch("/api/brand-profile", headers=h(s), json={"logo_asset_id": asset["id"]})
    assert r.status_code == 200
    assert r.json()["logo_url"] == f"/api/brand-assets/{asset['id']}/file"

    f = api.get(f"/api/brand-assets/{asset['id']}/file")
    assert f.status_code == 200 and f.content.startswith(b"\x89PNG")
    assert f.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in f.headers["content-security-policy"]
    assert f.headers["content-disposition"].startswith("inline")


@pytest.mark.parametrize(
    "data,name",
    [
        (b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>", "logo.svg"),
        (b"MZ\x90\x00 fake program", "logo.png"),
        (b"<html><script>steal()</script></html>", "logo.png"),
        (b"\x89PNG\r\n\x1a\n then garbage", "logo.png"),
    ],
)
def test_dangerous_or_fake_images_are_refused(api, data, name):
    s = register(api, "a@mamaput.ng")
    r = upload_asset(api, s, data, name=name)
    assert r.status_code == 400


def test_brand_guidelines_pdf_is_downloaded_not_opened(api):
    s = register(api, "a@mamaput.ng")
    r = upload_asset(api, s, pdf("Brand rules"), kind="brand_guidelines", name="rules.pdf")
    assert r.status_code == 201
    f = api.get(f"/api/brand-assets/{r.json()['id']}/file")
    assert f.headers["content-disposition"].startswith("attachment")


def test_upload_size_limit(api, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "max_upload_mb", 1)
    s = register(api, "a@mamaput.ng")
    big = png(size=(10, 10)) + b"\x00" * (1024 * 1024 + 10)
    assert upload_asset(api, s, big).status_code == 413


def test_deleting_logo_clears_it_and_removes_the_file(api):
    s = register(api, "a@mamaput.ng")
    asset = upload_asset(api, s, png()).json()
    api.patch("/api/brand-profile", headers=h(s), json={"logo_asset_id": asset["id"]})
    keys_before = set(get_storage().files)
    assert api.delete(f"/api/brand-assets/{asset['id']}", headers=h(s)).status_code == 204
    assert api.get("/api/brand-profile").json()["logo_asset_id"] is None
    assert len(keys_before - set(get_storage().files)) == 1


def test_logo_must_be_an_image_in_this_workspace(api):
    other = register(api, "x@other.ng", org="Other")
    theirs = upload_asset(api, other, png()).json()
    s = register(api, "a@mamaput.ng")
    pdf_asset = upload_asset(api, s, pdf("rules"), kind="other", name="r.pdf").json()
    for bad in (theirs["id"], pdf_asset["id"], str(uuid.uuid4())):
        r = api.patch("/api/brand-profile", headers=h(s), json={"logo_asset_id": bad})
        assert r.status_code == 400


def test_other_business_cannot_see_or_fetch_my_files(api):
    me = register(api, "a@mamaput.ng")
    asset = upload_asset(api, me, png()).json()
    doc = upload_doc(api, me, pdf("Secret recipe for ofada sauce")).json()
    register(api, "spy@rival.ng", org="Rival")
    assert api.get("/api/brand-assets").json() == []
    assert api.get("/api/knowledge").json() == []
    assert api.get(f"/api/brand-assets/{asset['id']}/file").status_code == 404
    assert api.get(f"/api/knowledge/{doc['id']}").status_code == 404
    assert api.get("/api/knowledge/search?q=ofada&include_unapproved=true").json()["results"] == []


def test_agency_client_files_stay_in_their_workspace(api):
    s = register(api, "boss@bright.ng", org="Bright", kind="agency")
    client = api.post("/api/workspaces", json={"name": "Client A"}, headers=h(s)).json()
    upload_asset(api, s, png())  # in the agency's own workspace
    api.post(f"/api/workspaces/{client['id']}/select", headers=h(s))
    assert api.get("/api/brand-assets").json() == []


def test_member_cannot_upload_and_cannot_approve(api, db):
    from app.modules.identity.models import User
    from app.modules.organizations.service import add_member

    owner = register(api, "boss@mamaput.ng")
    doc = upload_doc(api, owner, pdf("Our menu has amala and gbegiri")).json()
    org_id = uuid.UUID(owner["current_organization_id"])
    staff = register(api, "staff@mamaput.ng", org="Staff Own")
    set_tenant_context(db, org_id, None)
    boss = db.scalar(select(User).where(User.email == "boss@mamaput.ng"))
    staff_user = db.scalar(select(User).where(User.email == "staff@mamaput.ng"))
    add_member(db, organization_id=org_id, actor=boss, user=staff_user, role_key="member")
    db.flush()
    api.post(
        "/api/auth/switch-organization", json={"organization_id": str(org_id)}, headers=h(staff)
    )
    assert upload_asset(api, staff, png()).status_code == 403
    assert upload_doc(api, staff, pdf("x" * 40)).status_code == 403
    r = api.post(
        f"/api/knowledge/{doc['id']}/review", json={"decision": "approved"}, headers=h(staff)
    )
    assert r.status_code == 403
    assert len(api.get("/api/knowledge").json()) == 1  # can still read


# --- Knowledge base --------------------------------------------------------------------


def test_knowledge_upload_approve_and_search(api, db):
    s = register(api, "a@mamaput.ng")
    r = upload_doc(api, s, pdf("Our amala is served with ewedu and gbegiri soup"), title="Menu")
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["approval_status"] == "pending" and doc["char_count"] > 20

    # Not approved yet: hidden from the normal (AI) search, visible when asked for.
    assert api.get("/api/knowledge/search?q=gbegiri").json()["results"] == []
    all_ = api.get("/api/knowledge/search?q=gbegiri&include_unapproved=true").json()
    assert all_["results"][0]["title"] == "Menu"

    r = api.post(f"/api/knowledge/{doc['id']}/review", json={"decision": "approved"}, headers=h(s))
    assert r.json()["approval_status"] == "approved"
    hits = api.get("/api/knowledge/search?q=soups").json()["results"]  # stemming: soups→soup
    assert hits and "«" in hits[0]["snippet"]

    detail = api.get(f"/api/knowledge/{doc['id']}").json()
    assert "ewedu" in detail["preview"]


def test_word_and_text_documents(api):
    s = register(api, "a@mamaput.ng")
    r = upload_doc(
        api, s, docx_file(["We deliver across Ibadan within one hour."]), name="about.docx"
    )
    assert r.status_code == 201, r.text
    r = api.post(
        "/api/knowledge/text",
        headers=h(s),
        json={"title": "FAQ", "content": "Do you cater for weddings? Yes, up to 500."},
    )
    assert r.status_code == 201 and r.json()["source"] == "text"
    assert api.get(f"/api/knowledge/{r.json()['id']}/file").status_code == 404


def test_duplicate_document_is_refused(api):
    s = register(api, "a@mamaput.ng")
    data = pdf("Same document twice over here")
    assert upload_doc(api, s, data).status_code == 201
    r = upload_doc(api, s, data, name="again.pdf")
    assert r.status_code == 409 and "already" in r.json()["detail"]


@pytest.mark.parametrize(
    "data,name",
    [
        (png(), "photo.png"),
        (b"MZ\x90\x00 program", "x.pdf"),
        (pdf(""), "empty.pdf"),
        (b"\xff\xfe\x00b\x00a\x00d", "utf16.txt"),
    ],
)
def test_bad_knowledge_files_are_refused(api, data, name):
    s = register(api, "a@mamaput.ng")
    assert upload_doc(api, s, data, name=name).status_code == 400


def test_deleting_document_removes_text_and_file(api, db):
    s = register(api, "a@mamaput.ng")
    doc = upload_doc(api, s, pdf("Delete me please, I am temporary")).json()
    assert api.delete(f"/api/knowledge/{doc['id']}", headers=h(s)).status_code == 204
    set_tenant_context(db, uuid.UUID(s["current_organization_id"]), None)
    assert db.scalar(select(func.count()).select_from(KnowledgeDocument)) == 0
    assert db.scalar(select(func.count()).select_from(KnowledgeChunk)) == 0


def test_uploads_refused_when_storage_not_set_up(api, monkeypatch):
    from app.core.config import get_settings

    s = register(api, "a@mamaput.ng")
    # As on a hosted server whose STORAGE_BACKEND is still "local".
    monkeypatch.setattr(type(get_settings()), "storage_ready", property(lambda self: False))
    r = upload_asset(api, s, png())
    assert r.status_code == 503 and "storage" in r.json()["detail"]


# --- S3 / Cloudflare R2 storage --------------------------------------------------------


def test_s3_storage_round_trip():
    import boto3
    from moto import mock_aws

    from app.core.storage import S3Storage, StorageError

    with mock_aws():
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="test-bucket")
        st = S3Storage("test-bucket", None, "us-east-1", "key", "secret")
        st.put("org/1/a.png", b"hello", "image/png")
        assert st.get("org/1/a.png") == b"hello"
        st.delete("org/1/a.png")
        with pytest.raises(StorageError):
            st.get("org/1/a.png")


def test_local_storage_cannot_escape_its_folder(tmp_path):
    from app.core.storage import LocalStorage, StorageError

    st = LocalStorage(str(tmp_path / "up"))
    st.put("org/x/a.txt", b"ok", "text/plain")
    assert st.get("org/x/a.txt") == b"ok"
    with pytest.raises(StorageError):
        st.put("../../evil.txt", b"x", "text/plain")


def test_storage_self_check():
    from app.core.storage import MemoryStorage, self_check

    assert self_check(MemoryStorage()) == "ok"

    class Broken(MemoryStorage):
        def put(self, key, data, content_type):
            from app.core.storage import StorageError

            raise StorageError("upload to storage failed: AccessDenied")

    assert self_check(Broken()) == "upload to storage failed: AccessDenied"
