import json
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile, TemporaryDirectory
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile


MANIFEST = "backup.json"
DATABASE = "archive.db"


def write_backup(repo, base, target):
    with TemporaryDirectory() as temporary:
        snapshot = Path(temporary) / DATABASE
        with closing(repo.connect()) as source, closing(sqlite3.connect(snapshot)) as db, db:
            source.backup(db)
            files = []
            for item_id, value in db.execute(
                "SELECT id, original_path FROM archive_items WHERE original_path IS NOT NULL"
            ).fetchall():
                original = base / value
                if not original.is_file():
                    raise ValueError(f"첨부 원본이 없는 자료가 있습니다 (자료 #{item_id}).")
                member = f"originals/{item_id}/{original.name}"
                files.append((original, member))
                db.execute("UPDATE archive_items SET original_path=? WHERE id=?", (member, item_id))
        with NamedTemporaryFile(dir=target.parent, suffix=".tmp", delete=False) as pending:
            bundle = Path(pending.name)
        try:
            with ZipFile(bundle, "w", ZIP_DEFLATED) as archive:
                archive.writestr(MANIFEST, json.dumps({"format": 1}))
                archive.write(snapshot, DATABASE)
                for original, member in files:
                    archive.write(original, member)
            bundle.replace(target)
        finally:
            bundle.unlink(missing_ok=True)


def restore_backup(source, destination):
    destination.mkdir(parents=True, exist_ok=True)
    restored = destination / uuid4().hex
    with TemporaryDirectory(dir=destination) as temporary, ZipFile(source) as archive:
        stage = Path(temporary) / "archive"
        stage.mkdir()
        members = archive.infolist()
        names = {member.filename for member in members}
        if (len(names) != len(members) or not {MANIFEST, DATABASE} <= names
                or archive.getinfo(MANIFEST).file_size > 1024
                or json.loads(archive.read(MANIFEST)) != {"format": 1}
                or sum(member.file_size for member in members) > shutil.disk_usage(destination).free):
            raise ValueError("백업 형식 또는 남은 디스크 공간을 확인하세요.")
        snapshot = stage / DATABASE
        with archive.open(DATABASE) as incoming, snapshot.open("wb") as outgoing:
            shutil.copyfileobj(incoming, outgoing)
        with closing(sqlite3.connect(snapshot)) as db, db:
            db.execute("PRAGMA trusted_schema=OFF")
            if (db.execute("PRAGMA integrity_check").fetchone() != ("ok",)
                    or db.execute("SELECT 1 FROM sqlite_master WHERE type IN ('trigger', 'view')").fetchone()):
                raise ValueError("백업 데이터베이스를 확인할 수 없습니다.")
            rows = db.execute("SELECT id, original_path FROM archive_items WHERE original_path IS NOT NULL").fetchall()
            expected = {MANIFEST, DATABASE}
            for item_id, member in rows:
                if type(item_id) is not int or item_id < 1:
                    raise ValueError("백업 자료 번호가 올바르지 않습니다.")
                prefix = f"originals/{item_id}/"
                if not isinstance(member, str) or not member.startswith(prefix) or member not in names:
                    raise ValueError("백업에서 첨부 원본을 찾지 못했습니다.")
                name = member.removeprefix(prefix)
                windows = PureWindowsPath(name)
                if (not name or name.endswith((".", " ")) or windows.name != name
                        or windows.is_reserved() or any(char in name for char in '\\/:*?"<>|\x00')):
                    raise ValueError("백업에 지원되지 않는 첨부 파일 이름이 있습니다.")
                expected.add(member)
                output = stage / "originals" / str(item_id) / name
                output.parent.mkdir(parents=True)
                with archive.open(member) as incoming, output.open("xb") as outgoing:
                    shutil.copyfileobj(incoming, outgoing)
                db.execute("UPDATE archive_items SET original_path=? WHERE id=?",
                           (str(restored / "originals" / str(item_id) / name), item_id))
            if expected != names:
                raise ValueError("백업에 예상하지 않은 파일이 들어 있습니다.")
        stage.rename(restored)
    return restored
