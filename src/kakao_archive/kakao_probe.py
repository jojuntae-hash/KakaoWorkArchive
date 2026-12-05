from dataclasses import dataclass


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


if __name__ == "__main__":
    print(probe())

