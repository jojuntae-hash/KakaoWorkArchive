from pathlib import Path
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

