from types import SimpleNamespace
import sys
import pytest

from kakao_archive.kakao_probe import expand_drawer_selection


@pytest.mark.parametrize(("handles", "additional", "download", "expected_keys"), [
    ([41, 41, 41, 42], 5, True, ["+{RIGHT}", "+{RIGHT}"]),
    ([41] * 6, 1, True, ["+{RIGHT}", "{TAB}", "{TAB}", "{TAB}", "{ENTER}"]),
    ([41, 41], 1, False, ["+{RIGHT}"]),
])
def test_drawer_keyboard_sequence(monkeypatch, handles, additional, download, expected_keys):
    active = iter(handles)
    keys = []
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(
        GetForegroundWindow=lambda: next(active), GetWindowText=lambda _: "채팅방 서랍",
    ))
    monkeypatch.setitem(sys.modules, "win32process", SimpleNamespace(
        GetWindowThreadProcessId=lambda _: (1, 9),
    ))
    monkeypatch.setitem(sys.modules, "pywinauto.application", SimpleNamespace(
        process_module=lambda _: r"C:\Kakao\KakaoTalk.exe",
    ))
    monkeypatch.setitem(sys.modules, "pywinauto.keyboard", SimpleNamespace(
        send_keys=lambda key, **_: keys.append(key),
    ))
    assert expand_drawer_selection(additional, download=download) == expected_keys.count("+{RIGHT}")
    assert keys == expected_keys
