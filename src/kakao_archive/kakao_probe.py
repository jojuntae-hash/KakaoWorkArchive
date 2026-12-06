from dataclasses import dataclass
from pathlib import PureWindowsPath


@dataclass(frozen=True)
class ProbeResult:
    process_found: bool
    window_found: bool
    window_title: str | None
    detail: str


def probe() -> ProbeResult:
    try:
        from pywinauto import Desktop
        windows = Desktop(backend="uia").windows(process=None)
        matches = [w for w in windows if "카카오톡" in (w.window_text() or "")]
        if not matches:
            return ProbeResult(False, False, None, "카카오톡 창을 찾지 못했습니다.")
        title = matches[0].window_text()
        return ProbeResult(True, True, title, "창 탐지 성공. 메시지/첨부 수집은 별도 검증이 필요합니다.")
    except Exception as exc:
        return ProbeResult(False, False, None, f"UI 자동화 초기화 실패: {exc}")


def expand_drawer_selection(additional: int, *, download: bool = False) -> int:
    """Extend a selection started by clicking a photo in the foreground drawer."""
    from pywinauto.application import process_module
    from pywinauto.keyboard import send_keys
    from win32gui import GetForegroundWindow, GetWindowText
    from win32process import GetWindowThreadProcessId

    if not 1 <= additional <= 30:
        raise ValueError("한 번에 추가할 항목 수는 1~30개입니다.")
    handle = GetForegroundWindow()
    if not handle or GetWindowText(handle) != "채팅방 서랍":
        return 0
    _, pid = GetWindowThreadProcessId(handle)
    if PureWindowsPath(process_module(pid)).name.casefold() != "kakaotalk.exe":
        return 0
    sent = 0
    for key in ["+{RIGHT}"] * additional:
        if GetForegroundWindow() != handle or GetWindowText(handle) != "채팅방 서랍":
            break
        send_keys(key, pause=0.04)
        sent += 1
    if download and sent == additional:
        # From the photo grid, Tab focuses clear, share, then download.
        for key in ("{TAB}", "{TAB}", "{TAB}", "{ENTER}"):
            if GetForegroundWindow() != handle or GetWindowText(handle) != "채팅방 서랍":
                raise RuntimeError("저장 키 입력 전에 카카오톡 서랍의 포커스가 변경됐습니다.")
            send_keys(key, pause=0.12)
    return sent


if __name__ == "__main__":
    print(probe())

