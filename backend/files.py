"""Private files, original downloads and normalized previews."""

import re
import uuid
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote, urlparse

from flask import (
    Blueprint,
    current_app,
    g,
    jsonify,
    request,
    send_from_directory,
)
from PIL import Image, ImageOps
from pypdf import PdfReader

from backend.access import (
    actor_member,
    actor_role,
    can_write_trip,
    trip_row,
)
from backend.settings import ALLOWED_IMAGE_EXTENSIONS, MAX_ATTACHMENT_BYTES, UPLOAD_DIR
from backend.transactions import connection

bp = Blueprint("files", __name__)


def public_image_url(storage_key):
    key = str(storage_key or "").strip()
    if not key:
        return ""
    key = key.split("#", 1)[0]
    if key.startswith("http://") or key.startswith("https://") or key.startswith("/"):
        return key
    if key.startswith("data:"):
        return key
    return f"/uploads/{key}"


ATTACHMENT_OWNER_TABLES = {
    "itinerary_item": "itinerary_items",
    "expense": "expenses",
}


def attachment_owner_exists(db, trip_id, owner_type, owner_id):
    if owner_type == "trip":
        return owner_id == trip_id
    table = ATTACHMENT_OWNER_TABLES.get(owner_type)
    if not table:
        return False
    return bool(
        db.execute(
            f"SELECT 1 FROM {table} WHERE id = ? AND trip_id = ? AND deleted_at IS NULL",
            (owner_id, trip_id),
        ).fetchone()
    )


def attachment_api(row):
    return {
        "id": row["id"],
        "revision": row["revision"],
        "owner_type": row["owner_type"],
        "owner_id": row["owner_id"],
        "kind": row["kind"],
        "purpose": row["purpose"],
        "is_receipt": bool(row.get("is_receipt")),
        "url": public_image_url(row["storage_key"]),
        "original_name": row.get("original_name") or "",
        "mime_type": row.get("mime_type") or "",
        "size_bytes": int(row.get("size_bytes") or 0),
        "width": row.get("width"),
        "height": row.get("height"),
        "page_count": row.get("page_count"),
        "caption": row.get("caption") or "",
        "sort_order": int(row.get("sort_order") or 0),
    }


def delete_attachment_file(storage_key):
    key = str(storage_key or "").split("#", 1)[0]
    if not key.startswith("/uploads/"):
        return False
    if local_upload_filename(key):
        return delete_local_upload(key)
    upload_root = UPLOAD_DIR.resolve()
    target = (upload_root / key.removeprefix("/uploads/")).resolve()
    try:
        target.relative_to(upload_root)
    except ValueError:
        return False
    if not target.is_file():
        return False
    try:
        target.unlink()
        return True
    except OSError as error:
        current_app.logger.warning("Failed to delete attachment %s: %s", target.name, error)
        return False


def local_upload_filename(url):
    parsed = urlparse(str(url).strip())
    if parsed.scheme or parsed.netloc:
        return None
    path = unquote(parsed.path)
    if not path.startswith("/uploads/"):
        return None
    filename = path.removeprefix("/uploads/")
    if not filename or "/" in filename or "\\" in filename:
        return None
    if Path(filename).suffix.lower() not in ALLOWED_IMAGE_EXTENSIONS:
        return None
    return filename


def delete_local_upload(url):
    filename = local_upload_filename(url)
    if not filename:
        return False
    upload_root = UPLOAD_DIR.resolve()
    target = (upload_root / filename).resolve()
    try:
        target.relative_to(upload_root)
    except ValueError:
        return False
    targets = [target]
    if filename.endswith("-1280.webp"):
        stem = filename.removesuffix("-1280.webp")
        targets.extend(upload_root / f"{stem}-{size}.webp" for size in (320, 640))
        targets.append(upload_root / "originals" / stem)
    deleted = False
    for candidate in targets:
        if not candidate.is_file():
            continue
        try:
            candidate.unlink()
            deleted = True
        except OSError as error:
            current_app.logger.warning("Failed to delete upload %s: %s", candidate.name, error)
    return deleted


def save_image_variants(image, extension):
    """Store a private original and serve only normalized WebP previews inline."""
    original_dir = UPLOAD_DIR / "originals"
    original_dir.mkdir(parents=True, exist_ok=True)
    stem = uuid.uuid4().hex
    preview = f"/uploads/{stem}-1280.webp"
    expected = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".gif": "GIF", ".webp": "WEBP"}
    try:
        with Image.open(image.stream, formats=list(set(expected.values()))) as opened:
            if opened.format != expected[extension] or opened.width * opened.height > 32_000_000:
                raise ValueError("图片格式或像素数无效")
            mime_type = Image.MIME[opened.format]
            source = ImageOps.exif_transpose(opened)
            width, height = source.size
            if source.mode not in {"RGB", "RGBA"}:
                source = source.convert("RGBA" if "transparency" in source.info else "RGB")
            for limit in (1280, 640, 320):
                source.thumbnail((limit, limit * 2), Image.Resampling.LANCZOS)
                source.save(UPLOAD_DIR / f"{stem}-{limit}.webp", format="WEBP", quality=82, method=4)
        image.stream.seek(0)
        image.save(original_dir / stem)
    except Exception:
        delete_local_upload(preview)
        raise
    return preview, mime_type, width, height


def trip_files(db, trip_id):
    """Keep illustrations separate from documents even while their item is removed."""
    rows = db.execute(
        """SELECT a.*, i.id AS item_id,
          EXISTS (SELECT 1 FROM expenses e WHERE e.attachment_id=a.id AND e.deleted_at IS NULL) AS is_receipt
        FROM attachments a
        LEFT JOIN itinerary_items i ON a.owner_type='itinerary_item' AND i.id=a.owner_id
          AND i.trip_id=a.trip_id AND i.deleted_at IS NULL
        WHERE a.trip_id=? AND a.deleted_at IS NULL
        ORDER BY (a.purpose='photo' AND i.cover_attachment_id=a.id) IS TRUE DESC,
                 a.sort_order, a.created_at, a.id""",
        (trip_id,),
    ).fetchall()
    for row in rows:
        if row["is_receipt"]:
            row["purpose"] = "attachment"
        elif row["purpose"] == "photo" and not row["item_id"]:
            # Leave the stored link intact so undo restores the original gallery.
            row["purpose"] = "reference"
        yield attachment_api(row)


@bp.get("/api/trips/<slug>/attachments")
def list_trip_attachments(slug):
    purpose = request.args.get("purpose", "attachment")
    if purpose not in ("attachment", "photo", "reference"):
        return jsonify(error="文件用途无效"), 400
    owner_type = request.args.get("owner_type", "").strip()
    owner_id = request.args.get("owner_id", "").strip()
    return jsonify(
        [
            f
            for f in trip_files(g.db, g.trip["id"])
            if f["purpose"] == purpose
            and (not owner_type or f["owner_type"] == owner_type)
            and (not owner_id or f["owner_id"] == owner_id)
        ]
    )


@bp.post("/api/trips/<slug>/attachments")
def upload_trip_attachment(slug):
    owner_type = request.form.get("owner_type", "trip").strip() or "trip"
    owner_id = request.form.get("owner_id", "").strip()
    caption = request.form.get("caption", "").strip()[:300]
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_write_trip(db, trip["id"]):
            return jsonify({"error": "无权修改该行程"}), 403
        if owner_type not in {"trip", "itinerary_item", "expense"}:
            return jsonify({"error": "附件归属类型无效"}), 400
        if owner_type == "trip":
            owner_id = trip["id"]
        if not owner_id:
            return jsonify({"error": "请指定附件归属项目"}), 400
        if not attachment_owner_exists(db, trip["id"], owner_type, owner_id):
            return jsonify({"error": "Attachment owner not found"}), 404
        member = actor_member(db, trip["id"])
        trip_id = trip["id"]
        uploaded_by_member_id = member["id"] if member else None

    file = request.files.get("file") or request.files.get("attachment")
    if not file or not file.filename:
        return jsonify({"error": "请选择文件"}), 400
    original_name = re.sub(r"[\x00-\x1f\x7f]", "", Path(file.filename.replace("\\", "/")).name)
    extension = Path(original_name).suffix.lower()
    if extension not in ALLOWED_IMAGE_EXTENSIONS | {".pdf"}:
        return jsonify({"error": "不支持的文件类型"}), 400
    kind = "image" if extension in ALLOWED_IMAGE_EXTENSIONS else "pdf" if extension == ".pdf" else "file"
    item_image = owner_type == "itinerary_item" and kind == "image"
    purpose = request.form.get("purpose", "photo" if item_image else "attachment")
    if purpose != "attachment" and not (purpose == "photo" and item_image):
        return jsonify(error="只有安排下的图片可以用作展示图"), 400
    width = height = None
    size_bytes = file.stream.seek(0, 2)
    file.stream.seek(0)
    if size_bytes > MAX_ATTACHMENT_BYTES:
        return jsonify(error="附件不能超过 20 MB"), 413
    page_count = None
    try:
        if kind == "image":
            url, mime_type, width, height = save_image_variants(file, extension)
        else:
            data = file.read(MAX_ATTACHMENT_BYTES + 1)
            if len(data) > MAX_ATTACHMENT_BYTES:
                return jsonify({"error": "附件不能超过 20 MB"}), 413
            if not data:
                return jsonify({"error": "文件为空"}), 400
            if not data.startswith(b"%PDF-"):
                return jsonify(error="文件不是 PDF"), 400
            try:
                reader = PdfReader(BytesIO(data))
                if not reader.is_encrypted:
                    page_count = len(reader.pages)
            except Exception:
                pass  # damaged PDFs are download only
            mime_type = "application/pdf"
            attachment_dir = UPLOAD_DIR / "attachments"
            attachment_dir.mkdir(parents=True, exist_ok=True)
            filename = f"{uuid.uuid4().hex}{extension}"
            target = attachment_dir / filename
            try:
                target.write_bytes(data)
            except OSError:
                target.unlink(missing_ok=True)
                raise
            url = f"/uploads/attachments/{filename}"
            size_bytes = len(data)
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        current_app.logger.warning("Cannot process attachment (%s)", type(error).__name__)
        return jsonify({"error": "文件无法读取或格式不受支持"}), 400

    attachment_id = f"att-{uuid.uuid4().hex[:12]}"
    try:
        with connection() as db:
            next_order = db.execute(
                """SELECT COALESCE(MAX(sort_order), -1) + 1 AS value
                FROM attachments WHERE trip_id = ? AND owner_type = ? AND owner_id = ?
                  AND deleted_at IS NULL""",
                (trip_id, owner_type, owner_id),
            ).fetchone()["value"]
            db.execute(
                """INSERT INTO attachments
                (id, trip_id, owner_type, owner_id, kind, storage_key, original_name,
                 mime_type, size_bytes, caption, sort_order, uploaded_by_member_id, page_count,width,height,purpose)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    attachment_id,
                    trip_id,
                    owner_type,
                    owner_id,
                    kind,
                    url,
                    original_name,
                    mime_type,
                    size_bytes,
                    caption,
                    int(next_order),
                    uploaded_by_member_id,
                    page_count,
                    width,
                    height,
                    purpose,
                ),
            )
            row = db.execute("SELECT * FROM attachments WHERE id = ?", (attachment_id,)).fetchone()
    except Exception:
        delete_attachment_file(url)
        raise
    g.remove_on_rollback = lambda: delete_attachment_file(url)
    return jsonify(attachment_api(row)), 201


@bp.put("/api/trips/<slug>/attachments/<attachment_id>")
def change_image_purpose(slug, attachment_id):
    purpose = (request.get_json(silent=True) or {}).get("purpose")
    if purpose not in ("attachment", "photo", "reference"):
        return jsonify(error="文件用途无效"), 400
    row = g.db.execute(
        """UPDATE attachments a SET purpose=?, updated_at=now()
        WHERE a.trip_id=? AND a.id=? AND a.deleted_at IS NULL AND a.kind='image'
          AND a.owner_type IN ('trip','itinerary_item')
          AND (?<>'photo' OR (a.owner_type='itinerary_item' AND EXISTS
            (SELECT 1 FROM itinerary_items i WHERE i.id=a.owner_id AND i.trip_id=a.trip_id
             AND i.deleted_at IS NULL)))
          AND (?='attachment' OR NOT EXISTS
            (SELECT 1 FROM expenses e WHERE e.attachment_id=a.id AND e.deleted_at IS NULL))
          RETURNING a.*""",
        (purpose, g.trip["id"], attachment_id, purpose, purpose),
    ).fetchone()
    if not row:
        return jsonify(error="图片不存在或不支持这种用途"), 404
    return jsonify(attachment_api(row))


@bp.delete("/api/trips/<slug>/attachments/<attachment_id>")
def delete_trip_attachment(slug, attachment_id):
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_write_trip(db, trip["id"]):
            return jsonify({"error": "无权修改该行程"}), 403
        existing = db.execute(
            """SELECT * FROM attachments
            WHERE id = ? AND trip_id = ? AND deleted_at IS NULL""",
            (attachment_id, trip["id"]),
        ).fetchone()
        if not existing:
            return jsonify({"error": "Attachment not found"}), 404
        db.execute(
            """UPDATE attachments SET deleted_at = now(), updated_at = now()
            WHERE id = ? AND trip_id = ?""",
            (attachment_id, trip["id"]),
        )
        still_used = db.execute(
            """SELECT 1 FROM attachments
            WHERE split_part(storage_key,'#',1) = split_part(?,'#',1) AND deleted_at IS NULL LIMIT 1""",
            (existing["storage_key"],),
        ).fetchone()
        storage_key = existing["storage_key"]
    if not still_used:
        g.remove_on_commit = lambda: delete_attachment_file(storage_key)
    return "", 204


@bp.get("/uploads/<path:filename>")
def uploaded_image(filename):
    canonical = re.sub(r"-(320|640)\.webp$", "-1280.webp", filename)
    with connection() as db:
        row = db.execute(
            """SELECT trip_id,original_name,kind,page_count FROM attachments
            WHERE split_part(storage_key,'#',1) IN (?,?,?,?) AND deleted_at IS NULL LIMIT 1""",
            (filename, "/uploads/" + filename, canonical, "/uploads/" + canonical),
        ).fetchone()
        if not row or not actor_role(db, row["trip_id"]):
            return jsonify(error="附件不可用"), 404
    download = (
        request.args.get("download") == "1"
        or row["kind"] == "file"
        or (row["kind"] == "pdf" and not row["page_count"])
    )
    if download and row["kind"] == "image" and re.fullmatch(r"[a-f0-9]{32}-1280\.webp", canonical):
        stem = canonical.removesuffix("-1280.webp")
        if (UPLOAD_DIR / "originals" / stem).is_file():
            return send_from_directory(
                UPLOAD_DIR / "originals",
                stem,
                as_attachment=True,
                mimetype="application/octet-stream",
                download_name=row["original_name"],
            )
    return send_from_directory(
        UPLOAD_DIR,
        filename,
        as_attachment=download,
        download_name=(row["original_name"] or filename)
        if download and row["kind"] != "image"
        else filename,
    )
