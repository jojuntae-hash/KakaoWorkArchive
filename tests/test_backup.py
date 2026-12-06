from pathlib import Path
from zipfile import ZipFile

import pytest

from kakao_archive.backup import restore_backup, write_backup
from kakao_archive.storage import ArchiveRepository


def test_backup_restores_external_attachment_tags_and_analysis(tmp_path):
    original = tmp_path / "photo.jpg"
    original.write_bytes(b"example photo")
    home = tmp_path / "home"
    repo = ArchiveRepository(home / "archive.db")
    item = repo.import_attachment_record(original, tmp_path / "external")
    repo.save_analysis(item["id"], '{"summary":"sample"}')
    repo.set_tags(item["id"], ["현장"])
    backup = tmp_path / "backup.zip"
    write_backup(repo, home, backup)
    restored = ArchiveRepository(restore_backup(backup, tmp_path / "restored") / "archive.db")
    row = restored.recent()[0]
    assert Path(row["original_path"]).is_relative_to(tmp_path / "restored")
    assert Path(row["original_path"]).read_bytes() == b"example photo"
    assert restored.get_analysis(item["id"]) == '{"summary":"sample"}'
    assert restored.search("", "", 10, photos=True, tag="현장")[0]["id"] == item["id"]
    assert Path(item["original_path"]).is_file()

    with ZipFile(backup, "a") as bundle:
        bundle.writestr("../invalid.txt", "unexpected member")
    with pytest.raises(ValueError, match="예상하지 않은"):
        restore_backup(backup, tmp_path / "restored")
    assert not (tmp_path / "invalid.txt").exists()
