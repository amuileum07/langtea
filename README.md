# LangTea

로컬 NPU/iGPU(Intel Core Ultra + OpenVINO GenAI) 기반 **영어 청크(Chunk) 추출 · 개인 발화 전사(STT) · Anki 카드 자동화** 스튜디오입니다.

누구나 이 저장소를 클론해 `study/` 폴더의 검증된 영어 청크로 바로 학습을 시작하거나, 본인만의 로컬 영어 학습 파이프라인을 구축할 수 있습니다.

---

## 핵심 원칙

1. **Public / Private 완전 분리 (개인정보 원천 보호)**
   - **`study/` (Git 추적 · CC0 공유):** 개인정보(PII)와 저작권 침해 요소가 0건임이 검증된 순수 영어 청크 및 자체 합성 드릴 예문만 저장됩니다.
   - **`private/` (Git 완전 제외):** 개인 음성 녹음, 자유 발화 전사본(`transcripts/`), 원본 텍스트, 저녁 교정 프롬프트, 개인 금지어 사전(`blocklist.txt`)은 로컬에만 격리됩니다.
2. **저작권 클린 아키텍처**
   - 기사나 영상 자막의 원문 문장(`original`)이나 출처 URL을 발췌하지 않습니다.
   - 2~6단어 단위의 관용 표현만 추출하고 모든 예문을 새로 합성하며, 원문 유사도 차단기(`guard.py`)가 연속 어절 복사를 자동으로 거부합니다.
3. **미니멀 로컬 웹 스튜디오 (`langtea ui`)**
   - 외부 웹 프레임워크 없이 표준 라이브러리만으로 동작하는 에디토리얼 스타일 웹 GUI(드릴 가리기 모드, 실시간 Guard 검증, 16kHz WAV 마이크 녹음 지원)를 제공합니다.

---

## 빠른 시작 (Quick Start)

```bash
# 1. 기본 환경 동기화 (클론 즉시 웹 UI · 드릴 · Anki 추출 사용 가능)
uv sync

# 2. Git 커밋 전 개인정보/저작권 자동 차단 훅 설치
uv run langtea hooks install

# 3. 미니멀 로컬 웹 스튜디오 실행 (http://127.0.0.1:8765)
uv run langtea ui
```

### Intel Core Ultra 로컬 AI 가속 활성화 (선택)

```bash
# OpenVINO GenAI 및 유튜브 자막 추출 도구 설치
uv sync --extra all

# 사전 양자화된 로컬 LLM(INT4) 및 Whisper 모델 다운로드
uv run langtea models --download all
```

---

## 주요 CLI 명령어

| 명령어 | 설명 |
| --- | --- |
| `uv run langtea ui` | 미니멀 로컬 웹 스튜디오 실행 (청크 열람·드릴·추출·녹음·내보내기) |
| `uv run langtea extract <file\|url> --week 1` | 텍스트/자막에서 청크 추출 및 Guard 검증 후 `study/week01/` 저장 |
| `uv run langtea transcribe <audio.wav> --kind retelling` | 발화 녹음을 로컬 전사하여 `private/transcripts/`에 비공개 저장 |
| `uv run langtea export --week 1` | 주차별 Anki 바로 임포트용 `.tsv` 카드 생성 (`private/exports/`) |
| `uv run langtea bundle --date YYYY-MM-DD` | 개인정보가 자동 마스킹된 저녁 AI 교정용 프롬프트 번들 생성 |
| `uv run langtea check` | `study/` 전체 개인정보·저작권 무결성 검사 |

상세 설계는 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)를 참고하세요.

## Study Deck Progress

<!-- LANGTEA_STATS_START -->
Total public chunks: **5** across **1** sessions.

| Week | Sessions | Chunks | Topics |
| --- | ---: | ---: | --- |
| `week01` | 1 | 5 | Focus and Sustainable Study Routine |
<!-- LANGTEA_STATS_END -->
