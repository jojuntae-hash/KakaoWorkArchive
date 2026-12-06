import re

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QDialog, QPushButton, QRadioButton, QSpinBox

from kakao_archive import app
from kakao_archive.app import THEMES
from kakao_archive.models import ArchiveItem, EvidenceStatus


def test_theme_preview_palettes_are_complete():
    assert tuple(THEMES) == ("QUIET DESK", "GRID ERP", "COLOR BLOCK", "기존 디자인")
    for colors in THEMES.values():
        assert len(colors) == 4
        assert all(re.fullmatch(r"#[0-9A-F]{6}", color) for color in colors)


def test_appearance_selection_persists_and_resets(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    qt = QApplication.instance() or QApplication([])
    monkeypatch.setattr(app.QStandardPaths, "writableLocation", lambda _: str(tmp_path))
    monkeypatch.setattr(
        app, "QSettings", lambda *_: QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    )
    window = app.MainWindow()

    def select(dialog):
        choices = {button.text(): button for button in dialog.findChildren(QRadioButton)}
        assert set(choices) == set(THEMES)
        choices["COLOR BLOCK"].click()
        dialog.findChild(QSpinBox).setValue(125)
        assert (window.theme, window.scale) == ("COLOR BLOCK", 125)
        window.settings.sync()
        return 0

    monkeypatch.setattr(QDialog, "exec", select)
    window.appearance()
    reopened = app.MainWindow()
    assert (reopened.theme, reopened.scale) == ("COLOR BLOCK", 125)

    def reset(dialog):
        button = next(button for button in dialog.findChildren(QPushButton)
                      if button.text() == "기본값으로 초기화")
        button.click()
        return 0

    monkeypatch.setattr(QDialog, "exec", reset)
    reopened.appearance()
    assert (reopened.theme, reopened.scale) == ("QUIET DESK", 100)
    assert reopened.settings.value("theme") == "QUIET DESK"
    assert reopened.settings.value("scale", type=int) == 100
    window.close()
    reopened.close()
    qt.setStyleSheet("")


def test_archive_search_and_preview_share_selection(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    qt = QApplication.instance() or QApplication([])
    monkeypatch.setattr(app.QStandardPaths, "writableLocation", lambda _: str(tmp_path))
    monkeypatch.setattr(
        app, "QSettings", lambda *_: QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    )
    window = app.MainWindow()
    try:
        assert window.records.currentWidget() is window.empty_state
        old_id = window.repo.add(ArchiveItem("manual", "재고 확인", "볼트 요청", EvidenceStatus.NEEDS_REVIEW))
        for index in range(201):
            window.repo.add(ArchiveItem("manual", f"메모 {index}", "기록", EvidenceStatus.FACT))
        window.refresh()
        assert window.table.rowCount() == 200
        window.query.setText("볼트")
        window.refresh()
        assert window.selected_item()["id"] == old_id
        assert window.detail_body.toPlainText() == "볼트 요청"
        assert window.analyze_button.isEnabled()
        window.filter.setCurrentIndex(window.filter.findData("fact"))
        assert window.records.currentWidget() is window.empty_state
        assert not window.analyze_button.isEnabled()
        window.empty_action.click()
        assert window.table.rowCount() == 200

        before_photos = window.repo.recent()[0]["id"]
        for index in range(51):
            window.repo.add(ArchiveItem("manual", f"사진 {index}", "", EvidenceStatus.FACT, f"missing-{index}.JPG"))
        first_photo = window.repo.search("", "", 1, photos=True, offset=50)[0]["id"]
        window.repo.set_tags(first_photo, ["2층", "배관"])
        window.set_photo_view(True)
        assert window.table.rowCount() == 50
        assert window.next_page.isEnabled()
        window.next_page.click()
        assert window.table.rowCount() == 1
        assert window.selected_item()["id"] == first_photo
        assert window.photo_preview.text() == "이 사진을 미리 볼 수 없습니다."
        assert not window.next_page.isEnabled()
        window.tag_filter.setCurrentIndex(window.tag_filter.findData("배관"))
        assert window.photo_page == 0
        assert window.table.rowCount() == 1
        assert window.repo.tags(first_photo) == ["2층", "배관"]
        assert not window.repo.tags(before_photos)
        monkeypatch.setattr(app.QInputDialog, "getText", lambda *_, **__: ("입고, 입고, 배관", True))
        window.edit_tags_button.click()
        assert window.repo.tags(first_photo) == ["배관", "입고"]
    finally:
        window.close()
        qt.setStyleSheet("")
