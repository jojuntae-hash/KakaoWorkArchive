# 카카오톡 AI 업무자료 아카이브

Windows 카카오톡의 지정 업무방에서 신규 대화·사진·첨부를 수집하고, 원본은 로컬에 보관하면서 GPT API로 업무자료를 정리하는 독립형 프로그램입니다.

## 현재 상태

- 신규 프로젝트 골격과 로컬 SQLite 저장소 구현
- 업무자료 수동 추가와 사실/추정 구분 구현
- PySide6 기반 업무용 대시보드 1차 화면 구현
- 카카오톡 실행 창 탐지 프로브 구현
- 실제 채팅방 메시지/사진 수집: **미검증·미구현**

카카오톡 일반 채팅을 읽는 공식 API가 없으므로, UI 자동화는 카카오톡 버전과 화면 상태에 영향을 받습니다. 자동 수집은 `docs/UI_AUTOMATION_VALIDATION.md`의 합격 기준을 통과한 뒤에만 활성화합니다.

## 실행

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python -m kakao_archive.app
```

카카오톡 창 탐지만 확인하려면:

```powershell
python -m kakao_archive.kakao_probe
```

## 데이터 원칙

- 원본 파일은 사용자 PC에만 보관합니다.
- AI 분석 결과는 근거와 신뢰도를 함께 저장합니다.
- 확인되지 않은 내용은 `추정` 또는 `확인 필요`로 표시합니다.
- ERP와 독립 운영하며, 연동은 향후 선택 기능으로만 추가합니다.
- 기능 변경 시 설계서와 `CHANGELOG.md`를 같은 버전으로 함께 갱신합니다.

