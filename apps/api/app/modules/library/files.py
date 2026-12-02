"""Checking uploaded files and reading text out of them.

Rules:
- The real type is decided from the file's first bytes, never from its name or the browser.
- Images are re-drawn by Pillow and saved fresh: this removes hidden data (GPS location,
  camera details) and anything smuggled inside the file. SVG is refused (it can carry script).
- Text extraction runs in a separate process with a time limit, so a broken or hostile
  PDF cannot freeze the server.
"""

from __future__ import annotations

import io
import multiprocessing
import re
import unicodedata
import zipfile
from dataclasses import dataclass

MAX_IMAGE_PIXELS = 40_000_000
MAX_IMAGE_SIDE = 8000
MAX_PDF_PAGES = 300
MAX_TEXT_CHARS = 500_000
MAX_DOCX_UNPACKED = 80 * 1024 * 1024
EXTRACT_SECONDS = 30
CHUNK_CHARS = 1200


class FileRejected(ValueError):
    pass


IMAGE_TYPES = {"png": "image/png", "jpeg": "image/jpeg", "webp": "image/webp"}
DOC_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "txt": "text/plain",
}


def sniff(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if "word/document.xml" in z.namelist():
                    return "docx"
        except zipfile.BadZipFile:
            return None
        return None
    if _as_text(data) is not None:
        return "txt"
    return None


def _as_text(data: bytes) -> str | None:
    if b"\x00" in data[:8192]:
        return None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None


def safe_filename(name: str | None, fallback: str) -> str:
    """For display and downloads only; storage keys never use it."""
    name = unicodedata.normalize("NFKC", (name or "").split("/")[-1].split("\\")[-1])
    name = re.sub(r"[^\w.\- ()]+", "_", name).strip(" .")
    return (name or fallback)[:200]


@dataclass
class CleanImage:
    data: bytes
    kind: str
    width: int
    height: int


def clean_image(data: bytes) -> CleanImage:
    from PIL import Image, ImageOps

    kind = sniff(data)
    if kind not in IMAGE_TYPES:
        raise FileRejected("Images must be PNG, JPG or WebP")
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        with Image.open(io.BytesIO(data)) as probe:
            probe.verify()
        with Image.open(io.BytesIO(data)) as img:
            if max(img.size) > MAX_IMAGE_SIDE:
                raise FileRejected(f"Image is too large (max {MAX_IMAGE_SIDE} pixels a side)")
            img.load()
            img = ImageOps.exif_transpose(img)
            out = io.BytesIO()
            if kind == "jpeg":
                img.convert("RGB").save(out, "JPEG", quality=90, optimize=True)
            elif kind == "png":
                if img.mode not in ("RGB", "RGBA", "L", "LA", "P"):
                    img = img.convert("RGBA")
                img.save(out, "PNG", optimize=True)
            else:
                img.save(out, "WEBP", quality=90)
            return CleanImage(out.getvalue(), kind, img.width, img.height)
    except FileRejected:
        raise
    except Image.DecompressionBombError:
        raise FileRejected("Image is too large") from None
    except Exception:
        raise FileRejected("This image file is damaged or not supported") from None


# --- Text extraction -------------------------------------------------------------------


def _extract_pdf(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted and not reader.decrypt(""):
        raise FileRejected("This PDF is password protected")
    if len(reader.pages) > MAX_PDF_PAGES:
        raise FileRejected(f"PDF has too many pages (max {MAX_PDF_PAGES})")
    parts, total = [], 0
    for page in reader.pages:
        text = page.extract_text() or ""
        parts.append(text)
        total += len(text)
        if total > MAX_TEXT_CHARS:
            break
    return "\n\n".join(parts)


def _extract_docx(data: bytes) -> str:
    import docx

    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if sum(i.file_size for i in z.infolist()) > MAX_DOCX_UNPACKED:
            raise FileRejected("Word file is too large when unpacked")
    document = docx.Document(io.BytesIO(data))
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append(" | ".join(c.text.strip() for c in row.cells))
    return "\n".join(parts)


def _extract(kind: str, data: bytes) -> str:
    if kind == "pdf":
        return _extract_pdf(data)
    if kind == "docx":
        return _extract_docx(data)
    text = _as_text(data)
    if text is None:
        raise FileRejected("Text files must be UTF-8")
    return text


def _worker(kind: str, data: bytes, queue) -> None:
    try:
        queue.put(("ok", _extract(kind, data)))
    except FileRejected as exc:
        queue.put(("rejected", str(exc)))
    except Exception:
        queue.put(("rejected", "Could not read this file. It may be damaged."))


def extract_text(kind: str, data: bytes, timeout: float = EXTRACT_SECONDS) -> str:
    """Read the text in a separate process. Raises FileRejected on any problem."""
    if kind == "txt":  # plain text needs no parser
        return normalise_text(_extract(kind, data))
    ctx = multiprocessing.get_context("spawn")
    queue = ctx.Queue()
    proc = ctx.Process(target=_worker, args=(kind, data, queue), daemon=True)
    proc.start()
    try:
        status, value = queue.get(timeout=timeout)
    except Exception:
        proc.kill()
        proc.join(2)
        raise FileRejected("Reading this file took too long") from None
    proc.join(5)
    if status != "ok":
        raise FileRejected(value)
    return normalise_text(value)


def normalise_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()[:MAX_TEXT_CHARS]


def chunk_text(text: str, size: int = CHUNK_CHARS) -> list[str]:
    """Split into pieces of about `size` characters, on paragraph breaks where possible."""
    chunks: list[str] = []
    current = ""
    for para in (p.strip() for p in text.split("\n\n")):
        if not para:
            continue
        while len(para) > size:
            cut = para.rfind(" ", 0, size)
            cut = cut if cut > size // 2 else size
            if current:
                chunks.append(current)
                current = ""
            chunks.append(para[:cut].strip())
            para = para[cut:].strip()
        if current and len(current) + len(para) + 2 > size:
            chunks.append(current)
            current = para
        else:
            current = f"{current}\n\n{para}" if current else para
    if current:
        chunks.append(current)
    return chunks
