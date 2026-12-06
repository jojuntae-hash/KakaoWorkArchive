from pathlib import Path
from datetime import date
from kakao_archive.models import ArchiveItem, EvidenceStatus
from kakao_archive.storage import ArchiveRepository


def test_add_and_read(tmp_path: Path):
    repo = ArchiveRepository(tmp_path / "archive.db")
    repo.add(ArchiveItem("manual", "현장 메모", "직접 추가 자료", EvidenceStatus.FACT))
    rows = repo.recent()
    assert rows[0]["title"] == "현장 메모"
    assert rows[0]["evidence_status"] == "fact"


def test_import_skips_same_bytes_after_reopen(tmp_path: Path):
    first = tmp_path / "photo.jpg"
    first.write_bytes(b"sample")
    renamed = tmp_path / "renamed.jpg"
    renamed.write_bytes(first.read_bytes())
    db = tmp_path / "archive.db"
    assert ArchiveRepository(db).import_attachment(first)
    archive = ArchiveRepository(db)
    assert not archive.import_attachment(renamed)
    rows = archive.recent()
    assert len(rows) == 1
    assert (tmp_path / rows[0]["original_path"]).read_bytes() == first.read_bytes()


def test_executable_photo_folder_keeps_existing_originals_and_custom_path(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from kakao_archive import app

    folder = tmp_path / "program"
    data = tmp_path / "user-data"
    monkeypatch.setattr(app.sys, "frozen", True, raising=False)
    monkeypatch.setattr(app.sys, "executable", str(folder / "KakaoWorkArchive.exe"))
    configs = {}
    window = SimpleNamespace(
        data=data, archive_root=data, originals_setting="originals",
        settings=SimpleNamespace(value=lambda key, default, **_: configs.get(key, default)),
    )
    source = tmp_path / "photo.jpg"
    source.write_bytes(b"first")
    repo = ArchiveRepository(data / "archive.db")
    old = repo.import_attachment_record(source, data / "originals")
    source.write_bytes(b"second")
    new = repo.import_attachment_record(source, app.MainWindow.originals.fget(window))
    today = date.today()
    assert Path(new["original_path"]).is_relative_to(folder / "photo" / str(today.year) / f"{today.month:02d}")
    assert Path(old["original_path"]).read_bytes() == b"first"
    configs["originals"] = str(tmp_path / "custom")
    assert app.MainWindow.originals.fget(window) == tmp_path / "custom"

