# LangTea

읽거나 들은 영어에서 자주 쓰이는 표현(청크)을 추려 연습하고, 직접 말해 본 내용을 기록하는 로컬 영어 학습 앱입니다.

`study/` 폴더에는 출처 원문이나 개인정보가 없는 깔끔한 마크다운 노트만 남아 누구나 이 저장소를 클론해 바로 학습을 시작할 수 있습니다.

---

## 폴더 구성

- **`study/` (Git 추적):** 새로 작성된 예문과 영어 표현 노트가 주차별로 저장됩니다.
- **`private/` (로컬 전용 · Git 제외):** 음성 녹음, 말하기 전사본, 첨삭용 프롬프트, 제외 단어 목록(`blocklist.txt`)이 보관됩니다.
- **`models/` (로컬 전용 · Git 제외):** OpenVINO 로컬 추론 모델(LLM, Whisper)이 저장됩니다.

---

## 실행 방법

```bash
# 1. 환경 설치
uv sync

# 2. 커밋 전 검사 훅 등록
uv run langtea hooks install

# 3. 데스크톱 앱 실행
uv run langtea
```

### 로컬 AI 모델 설치 (Intel Core Ultra NPU / iGPU)

```bash
uv sync --extra all
uv run langtea models --download all
```

---

## CLI 명령어

| 명령어 | 설명 |
| --- | --- |
| `uv run langtea` | 데스크톱 앱 실행 |
| `uv run langtea extract <file\|url> --week 1` | 텍스트/자막에서 청크 추출 후 `study/week01/` 저장 |
| `uv run langtea transcribe <audio.wav> --kind retelling` | 음성 파일을 받아적어 `private/transcripts/`에 저장 |
| `uv run langtea export --week 1` | 주차별 Anki 가져오기용 `.tsv` 파일 생성 |
| `uv run langtea bundle --date YYYY-MM-DD` | 첨삭 요청용 텍스트 묶음 생성 |
| `uv run langtea check` | `study/` 폴더 개인정보·중복 문장 검사 |

상세 아키텍처는 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)를 참고하세요.

## Study Deck Progress

<!-- LANGTEA_STATS_START -->
Total public chunks: **392** across **56** sessions.

| Week | Sessions | Chunks | Topics |
| --- | ---: | ---: | --- |
| `week01` | 21 | 147 | 아침 일과와 외출 준비, 안부 묻기와 근황 토크, 약속 잡기와 시간 조율, 컨디션과 기분 표현하기 |
| `week02` | 21 | 147 | 자연스럽게 맞장구치기, 정중하게 부탁하고 도움 주고받기, 의견 말하기와 부드러운 반대, 못 알아들었을 때 되묻고 확인하기 |
| `week03` | 7 | 49 | 공부 습관과 집중력 지키기, 과제·업무 진행과 협업, 문제 상황 대처하고 수습하기, 선택지 좁히고 결정 내리기 |
| `week04` | 7 | 49 | 여행 준비와 설레는 출발, 있었던 일과 경험담 풀어내기, 다행·놀람·아쉬움 생생하게 말하기, 인간관계와 어울림 표현하기 |
<!-- LANGTEA_STATS_END -->
