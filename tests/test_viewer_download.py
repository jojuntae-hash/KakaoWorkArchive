import sys
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from kakao_archive.viewer_download import download_viewer_range


def test_viewer_partial_progress_updates_analysis_queue(tmp_path):
    from PySide6.QtCore import QSettings
    from kakao_archive.app import MainWindow

    path = str(tmp_path / "archive.ini")
    settings = QSettings(path, QSettings.Format.IniFormat)
    archive = SimpleNamespace(queue_settings=settings, viewer_scope_key="range",
                              viewer_archived_ids={11: None})
    MainWindow.record_viewer_photo(archive, 11, "2026-12-05")
    MainWindow.record_viewer_photo(archive, 12, "2026-12-04")

    reopened = QSettings(path, QSettings.Format.IniFormat)
    assert reopened.value("viewer_saved_scope") == "range"
    assert reopened.value("viewer_saved_date") == "2026-12-04"
    assert json.loads(reopened.value("viewer_saved_ids")) == [11, 12]
    assert json.loads(reopened.value("photo_batch_pending_ids")) == [11, 12]


def test_resume_uses_saved_day_and_keeps_original_scope(tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QDialog, QPushButton
    from kakao_archive.app import MainWindow

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    qt = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / "archive.ini"), QSettings.Format.IniFormat)
    scope = json.dumps([".", "2026-12-01", "2026-12-05"])
    for key, value in {
        "viewer_room": ".", "viewer_first": "2026-12-01", "viewer_last": "2026-12-05",
        "viewer_saved_scope": scope, "viewer_saved_date": "2026-12-04",
    }.items():
        settings.setValue(key, value)
    timer = SimpleNamespace(isActive=lambda: False, start=lambda _: None)
    window = SimpleNamespace(
        settings=settings, queue_settings=settings, viewer_timer=timer, drawer_timer=timer, viewer_job=None,
        chat_capture_timer=timer, chat_capture_job=None,
        analysis_job=None, chat_batch=None, status=SimpleNamespace(setText=lambda _: None),
    )
    monkeypatch.setattr("kakao_archive.app.QDialog", lambda _: QDialog())

    def resume(dialog):
        button = next(b for b in dialog.findChildren(QPushButton) if "이어받기" in b.text())
        assert button.isEnabled()
        button.click()
        return dialog.result()

    monkeypatch.setattr(QDialog, "exec", resume)
    MainWindow.prepare_viewer_download(window)
    assert window.viewer_scope == (".", date(2026, 12, 1), date(2026, 12, 4))
    assert window.viewer_scope_key == scope
    assert window.viewer_resume
    assert settings.value("viewer_last") == "2026-12-05"
    qt.processEvents()


def test_viewer_download_skips_newer_and_stops_before_older(tmp_path, monkeypatch):
    days = iter(("2026-12-06", "2026-12-05", "2026-12-04", "2026-11-27"))
    state = {"day": next(days), "active": 1}
    keys = []
    kept = []

    def send_keys(key, **_):
        keys.append(key)
        if key == "^s":
            state["active"] = 2
        if key == "{ESC}":
            state["active"] = 1
        if key == "{LEFT}":
            state["day"] = next(days)

    def invoke():
        Path(state["target"]).write_bytes(b"photo")
        state["active"] = 1

    dialog = SimpleNamespace()
    dialog.child_window = lambda **_: dialog
    dialog.wrapper_object = lambda: dialog
    dialog.get_value = lambda: f"KakaoTalk_{state['day'].replace('-', '')}_093000000.jpg"
    dialog.set_edit_text = lambda target: state.update(target=target)
    dialog.invoke = invoke
    monkeypatch.setitem(sys.modules, "pywinauto", SimpleNamespace(
        Desktop=lambda **_: SimpleNamespace(window=lambda **_: dialog),
    ))
    monkeypatch.setattr("kakao_archive.viewer_download.process_image_name", lambda _: "kakaotalk.exe")
    monkeypatch.setitem(sys.modules, "pywinauto.keyboard", SimpleNamespace(send_keys=send_keys))
    monkeypatch.setitem(sys.modules, "win32con", SimpleNamespace(GW_OWNER=4))
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(
        GetForegroundWindow=lambda: state["active"], GetClassName=lambda _: "#32770",
        GetWindow=lambda *_: 1,
        GetWindowText=lambda handle: f". {state['day']}" if handle == 1 else "다른 이름으로 저장",
    ))
    monkeypatch.setitem(sys.modules, "win32process", SimpleNamespace(GetWindowThreadProcessId=lambda _: (1, 9)))
    result = download_viewer_range(
        ".", date(2026, 12, 4), date(2026, 12, 5), tmp_path, lambda: False,
        lambda path, sent, _: kept.append((path.read_bytes(), sent.date())),
    )
    assert kept == [(b"photo", date(2026, 12, 5)), (b"photo", date(2026, 12, 4))]
    assert keys == ["^s", "{ESC}", "{LEFT}", "^s", "{LEFT}", "^s", "{LEFT}"]
    assert "시작일 이전" in result
    keys.clear()
    result = download_viewer_range(
        ".", date(2026, 12, 4), date(2026, 12, 5), tmp_path, lambda: False,
        lambda *_: None, resume=True,
    )
    assert "2026-12-05" in result
    assert not keys
