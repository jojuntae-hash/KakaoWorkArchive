import sqlite3
import hashlib
import shutil
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from .models import ArchiveItem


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

    def add(self, item: ArchiveItem, fingerprint: str | None = None) -> int:
        with self.connect() as db:
            cursor = db.execute(
                "INSERT INTO archive_items(source,title,content,evidence_status,original_path,source_fingerprint) VALUES(?,?,?,?,?,?)",
                (item.source, item.title, item.content, item.evidence_status.value, item.original_path, fingerprint),
            )
            return int(cursor.lastrowid)

    def import_attachment(self, source: Path, originals: Path | None = None) -> bool:
        folder = (originals or self.path.parent / "originals").resolve() / uuid4().hex
        folder.mkdir(parents=True)
        copy = folder / source.name
        keep = False
        try:
            shutil.copyfile(source, copy)
            with copy.open("rb") as stream:
                key = "download:" + hashlib.file_digest(stream, "sha256").hexdigest()
            with closing(self.connect()) as db, db:
                result = db.execute(
                    """INSERT INTO archive_items
                    (source,title,content,evidence_status,original_path,source_fingerprint)
                    VALUES (?,?,?,?,?,?) ON CONFLICT(source_fingerprint) DO NOTHING""",
                    ("download", source.name, "", "needs_review", str(copy), key),
                )
            keep = result.rowcount == 1
            return keep
        finally:
            if not keep:
                copy.unlink(missing_ok=True)
                folder.rmdir()

    def recent(self, limit: int = 50):
        with self.connect() as db:
            db.row_factory = sqlite3.Row
            return db.execute("SELECT * FROM archive_items ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

