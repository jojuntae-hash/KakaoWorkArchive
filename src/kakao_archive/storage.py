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
CREATE TABLE IF NOT EXISTS photo_context (
    item_id INTEGER PRIMARY KEY REFERENCES archive_items(id),
    room TEXT NOT NULL,
    sent_utc TEXT NOT NULL
);
"""


class ArchiveRepository:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self.connect() as db:
            db.executescript(SCHEMA)

    def connect(self):
        return sqlite3.connect(self.path)

    def save_analysis(self, item_id: int, result_json: str, *, tags=()):
        with closing(self.connect()) as db, db:
            db.execute(
                "INSERT INTO item_analyses VALUES (?, ?) "
                "ON CONFLICT(item_id) DO UPDATE SET result_json=excluded.result_json",
                (item_id, result_json),
            )
            db.executemany("INSERT OR IGNORE INTO item_tags (item_id, tag) VALUES (?, ?)",
                           ((item_id, tag) for tag in tags))

    def link_photo_context(self, item_id, room, sent_utc, *, replace=False):
        with closing(self.connect()) as db, db:
            if replace:
                db.execute("INSERT INTO photo_context VALUES (?, ?, ?) ON CONFLICT(item_id) "
                           "DO UPDATE SET room=excluded.room, sent_utc=excluded.sent_utc",
                           (item_id, room, sent_utc))
            else:
                db.execute("INSERT OR IGNORE INTO photo_context VALUES (?, ?, ?)", (item_id, room, sent_utc))

    def photo_context_link(self, item_id):
        with closing(self.connect()) as db:
            return db.execute("SELECT room, sent_utc FROM photo_context WHERE item_id=?", (item_id,)).fetchone()

    def photo_context_messages(self, item_id):
        with closing(self.connect()) as db:
            return db.execute(
                """SELECT a.created_at, a.content
                   FROM photo_context AS p JOIN archive_items AS a
                   ON a.source='kakao_export' AND substr(a.title, 1, instr(a.title, '] ')) = '[' || p.room || ']'
                   AND a.created_at BETWEEN datetime(p.sent_utc, '-10 minutes') AND datetime(p.sent_utc, '+10 minutes')
                   WHERE p.item_id=? AND trim(a.content)<>''
                   ORDER BY abs(julianday(a.created_at) - julianday(p.sent_utc)), a.created_at, a.id
                   LIMIT 40""", (item_id,),
            ).fetchall()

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
               photos: bool = False, tag: str = "", offset: int = 0,
               mode: str = "", day: str = ""):
        with closing(self.connect()) as db:
            db.row_factory = sqlite3.Row
            return db.execute(
                """SELECT archive_items.*, p.sent_utc AS photo_sent_utc FROM archive_items
                   LEFT JOIN photo_context p ON p.item_id=archive_items.id
                   WHERE (:status = '' OR evidence_status = :status)
                   AND (:mode <> 'chat' OR source = 'kakao_export')
                   AND (:mode <> 'analysis' OR EXISTS (SELECT 1 FROM item_analyses r WHERE r.item_id=archive_items.id))
                   AND (:day = '' OR substr(datetime(COALESCE(p.sent_utc, created_at), '+9 hours'), 1, length(:day)) = :day)
                   AND (instr(lower(title), lower(:query)) > 0
                        OR instr(lower(content), lower(:query)) > 0
                        OR EXISTS (SELECT 1 FROM item_tags t WHERE t.item_id=archive_items.id
                                   AND instr(lower(t.tag), lower(:query)) > 0)
                        OR EXISTS (SELECT 1 FROM item_analyses r WHERE r.item_id=archive_items.id
                                   AND instr(lower(r.result_json), lower(:query)) > 0)
                        OR EXISTS (
                            SELECT 1 FROM photo_context p JOIN archive_items c
                              ON c.source='kakao_export' AND substr(c.title, 1, instr(c.title, '] ')) = '[' || p.room || ']'
                              AND c.created_at BETWEEN datetime(p.sent_utc, '-10 minutes') AND datetime(p.sent_utc, '+10 minutes')
                            WHERE p.item_id=archive_items.id AND instr(lower(c.content), lower(:query)) > 0
                        ))
                   AND (:photos = 0 OR lower(original_path) GLOB '*.jpg' OR lower(original_path) GLOB '*.png'
                        OR lower(original_path) GLOB '*.jpeg' OR lower(original_path) GLOB '*.webp'
                        OR lower(original_path) GLOB '*.gif' OR lower(original_path) GLOB '*.bmp'
                        OR lower(original_path) GLOB '*.heic' OR lower(original_path) GLOB '*.heif'
                        OR lower(original_path) GLOB '*.tif' OR lower(original_path) GLOB '*.tiff')
                   AND (:tag = '' OR EXISTS (
                       SELECT 1 FROM item_tags WHERE item_id = archive_items.id AND tag = :tag
                   ))
                   ORDER BY archive_items.id DESC LIMIT :limit OFFSET :offset""",
                {"query": query, "status": status, "limit": limit, "photos": photos,
                 "tag": tag, "offset": offset, "mode": mode, "day": day},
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

    def attachment_analyses(self):
        with closing(self.connect()) as db:
            return db.execute(
                "SELECT a.id, a.original_path, r.result_json FROM archive_items a "
                "JOIN item_analyses r ON r.item_id=a.id WHERE a.original_path IS NOT NULL"
            ).fetchall()

    def add_tags(self, entries):
        with closing(self.connect()) as db, db:
            return db.executemany("INSERT OR IGNORE INTO item_tags VALUES (?, ?)", entries).rowcount

