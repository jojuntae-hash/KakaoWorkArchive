import re

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QDialog, QPushButton, QRadioButton, QSpinBox

from kakao_archive import app
from kakao_archive.app import THEMES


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
