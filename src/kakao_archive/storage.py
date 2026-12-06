import sqlite3
import hashlib
import shutil
from contextlib import closing
from datetime import date
from pathlib import Path
from uuid import uuid4

from .models import ArchiveItem


def new_attachment_folder(originals: Path) -> Path:
    today = date.today()
    folder = originals.resolve() / f"{today.year:04d}" / f"{today.month:02d}" / uuid4().hex
    folder.mkdir(parents=True)
    return folder


SCHEMA = """
CREATE TABLE IF NOT EXISTS archive_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    evidence_status TEXT NOT NULL CHECK(evidence_status IN ('fact','inference','needs_review')),
    original_path TEXT,
    source_fingerprint TEXT UNIQUE,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS collection_checkpoints (
    room_key TEXT PRIMARY KEY,
    last_seen_fingerprint TEXT,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS item_analyses (
    item_id INTEGER PRIMARY KEY REFERENCES archive_items(id),
    result_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS item_tags (
    item_id INTEGER NOT NULL REFERENCES archive_items(id),
    tag TEXT NOT NULL,
    PRIMARY KEY (item_id, tag)
);
CREATE INDEX IF NOT EXISTS item_tags_by_tag ON item_tags(tag, item_id);
"""


class ArchiveRepository:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self.connect() as db:
            db.executescript(SCHEMA)

    def connect(self):
        return sqlite3.connect(self.path)

    def save_analysis(self, item_id: int, result_json: str):
        with closing(self.connect()) as db, db:
            db.execute(
                "INSERT INTO item_analyses VALUES (?, ?) "
                "ON CONFLICT(item_id) DO UPDATE SET result_json=excluded.result_json",
                (item_id, result_json),
            )

    def get_analysis(self, item_id: int) -> str | None:
        with closing(self.connect()) as db:
            row = db.execute("SELECT result_json FROM item_analyses WHERE item_id=?", (item_id,)).fetchone()
            return row[0] if row else None

    def pending_photo_records(self, ids):
        with closing(self.connect()) as db:
            db.row_factory = sqlite3.Row
            query = """SELECT a.id,a.title,a.content,a.original_path FROM archive_items a
                       WHERE a.id=? AND a.original_path IS NOT NULL
                       AND NOT EXISTS (SELECT 1 FROM item_analyses WHERE item_id=a.id)"""
            return [dict(row) for item_id in ids if (row := db.execute(query, (item_id,)).fetchone())]

    def add(self, item: ArchiveItem, fingerprint: str | None = None) -> int:
        with self.connect() as db:
            cursor = db.execute(
                "INSERT INTO archive_items(source,title,content,evidence_status,original_path,source_fingerprint) VALUES(?,?,?,?,?,?)",
                (item.source, item.title, item.content, item.evidence_status.value, item.original_path, fingerprint),
            )
            return int(cursor.lastrowid)

    def import_attachment(self, source: Path, originals: Path | None = None) -> bool:
        return self.import_attachment_record(source, originals) is not None

    def import_attachment_record(self, source: Path, originals: Path | None = None, *,
                                 expected=None, created_at=None, return_existing=False):
        folder = new_attachment_folder(originals or self.path.parent / "originals")
        copy = folder / source.name
        keep = False
        try:
            shutil.copyfile(source, copy)
            if expected is not None:
                metadata = source.lstat()
                if (metadata.st_ino, metadata.st_size, metadata.st_mtime_ns) != expected:
                    return None
            with copy.open("rb") as stream:
                key = "download:" + hashlib.file_digest(stream, "sha256").hexdigest()
            with closing(self.connect()) as db, db:
                db.row_factory = sqlite3.Row
                result = db.execute(
                    """INSERT INTO archive_items
                    (source,title,content,evidence_status,original_path,source_fingerprint,created_at)
                    VALUES (?,?,?,?,?,?,COALESCE(?, CURRENT_TIMESTAMP))
                    ON CONFLICT(source_fingerprint) DO NOTHING""",
                    ("download", source.name, "", "needs_review", str(copy), key, created_at),
                )
                inserted = result.rowcount == 1
                existing = db.execute(
                    "SELECT id,title,content,original_path FROM archive_items WHERE source_fingerprint=?",
                    (key,),
                ).fetchone() if return_existing and not inserted else None
            keep = inserted
            if keep:
                return {"id": int(result.lastrowid), "title": source.name, "content": "", "original_path": str(copy)}
            return dict(existing) if existing is not None else None
        finally:
            if not keep:
                copy.unlink(missing_ok=True)
                folder.rmdir()

    def recent(self, limit: int = 50):
        with self.connect() as db:
            db.row_factory = sqlite3.Row
            return db.execute("SELECT * FROM archive_items ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    def search(self, query: str, status: str, limit: int, *,
               photos: bool = False, tag: str = "", offset: int = 0):
        with closing(self.connect()) as db:
            db.row_factory = sqlite3.Row
            return db.execute(
                """SELECT * FROM archive_items
                   WHERE (:status = '' OR evidence_status = :status)
                   AND (instr(lower(title), lower(:query)) > 0
                        OR instr(lower(content), lower(:query)) > 0)
                   AND (:photos = 0 OR lower(original_path) GLOB '*.jpg' OR lower(original_path) GLOB '*.png'
                        OR lower(original_path) GLOB '*.jpeg' OR lower(original_path) GLOB '*.webp'
                        OR lower(original_path) GLOB '*.gif' OR lower(original_path) GLOB '*.bmp'
                        OR lower(original_path) GLOB '*.heic' OR lower(original_path) GLOB '*.heif'
                        OR lower(original_path) GLOB '*.tif' OR lower(original_path) GLOB '*.tiff')
                   AND (:tag = '' OR EXISTS (
                       SELECT 1 FROM item_tags WHERE item_id = archive_items.id AND tag = :tag
                   ))
                   ORDER BY id DESC LIMIT :limit OFFSET :offset""",
                {"query": query, "status": status, "limit": limit, "photos": photos,
                 "tag": tag, "offset": offset},
            ).fetchall()

    def tags(self, item_id: int | None = None) -> list[str]:
        with closing(self.connect()) as db:
            return [row[0] for row in db.execute(
                "SELECT DISTINCT tag FROM item_tags WHERE (? IS NULL OR item_id = ?) ORDER BY tag",
                (item_id, item_id),
            )]

    def set_tags(self, item_id: int, tags: list[str]):
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM item_tags WHERE item_id = ?", (item_id,))
            db.executemany("INSERT INTO item_tags (item_id, tag) VALUES (?, ?)",
                           ((item_id, tag) for tag in tags))

