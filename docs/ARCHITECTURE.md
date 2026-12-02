# LangTea 최종 프로젝트 기획 및 상세 설계서 (v2.0)

> **한 줄 요약:** Intel Core Ultra(NPU/iGPU) 기반 로컬 AI로 영어 다독·다청 인풋에서 **핵심 청크(Chunk) 추출, 발화 전사(STT), Anki 카드 생성**을 자동화하고, **개인정보(PII) 및 저작권 오염을 원천 차단한 순수 학습 청크 덱만 GitHub에 공유**하는 로컬 퍼스트(Local-First) 언어 학습 스튜디오입니다.

---

## 1. 기존 초안 대비 핵심 개선 사항 (Design Review)

기존 AI 초안 설계서의 실무적·법적·구조적 허점을 분석하여 다음 6가지를 대폭 수정·보완했습니다.

| 영역 | 기존 초안의 문제점 | 최종 설계 개선안 (`langtea` v2.0) |
| --- | --- | --- |
| **1. 개인정보(PII) 유출 위험** | 자유 발화 전사본(`transcripts/`)을 Git 추적 대상(`study/`)에 포함하여 학교, 실명, 지인, 일상 사생활이 GitHub에 그대로 노출될 위험이 큼 | **Public(`study/`) / Private(`private/`) 저장소 완전 분리.** 발화 녹음·전사본·클라우드 교정 프롬프트는 전량 `private/`(`.gitignore`)에만 격리 저장 |
| **2. 저작권(Copyright) 침해 위험** | 기사/유튜브의 원문 문장(`original`)과 출처 링크(`origin_url`)를 그대로 발췌해 공개 저장소에 올리면 저작권 분쟁 소지 발생 | `original`·`origin_url` 필드 폐기. 저작권 보호 대상이 아닌 **단문 관용구/청크(2~6단어)**만 추출하고, 예문은 100% 새로 합성. **원문 유사도 차단기(`SequenceMatcher` + 연속 어절 검사)**로 원문 복붙 원천 차단 |
| **3. 다중 안전장치 부재** | 사용자가 실수로 민감 데이터를 커밋할 가능성에 대한 방어 수단 없음 | 4단계 방어선 구축: ① 프롬프트 제약 → ② 정규식+금지어 사전 PII 스캐너 → ③ 원문 유사도 검사 → ④ `langtea check` 및 **Git `pre-commit` 훅**으로 오염 파일 커밋 강제 차단 (금지어 사전 자체도 `private/`에 격리) |
| **4. OpenVINO NPU 실 구동 이슈** | NPU 컴파일 지연(매 실행 재컴파일), `.m4a`/비표준 오디오 입력 시 `WhisperPipeline` 크래시, 모델 미설치 시 실행 불가 | OpenVINO `CACHE_DIR` 영구 캐싱, `NPU → GPU → CPU` 자동 폴백, 16kHz Mono PCM 오디오 리샘플러 내장, 모델 미설치 학습자도 즉시 체험 가능한 휴리스틱 폴백 엔진 제공 |
| **5. 자막 및 Anki 호환성** | 유튜브 자동자막(`.vtt`)의 롤링 중복 문장 미처리, 쉼표(`,`) 포함 영어 예문으로 인한 Anki CSV 열 깨짐 | 롤링 자막 중복 제거 알고리즘(`ingest.py`) 탑재 및 Anki 공식 메타 헤더(`#separator:tab`, `#html:true`) 기반 UTF-8 TSV 익스포터 구현 |
| **6. GUI 및 오픈소스 친화성** | 터미널 전용이라 청크 검수/편집과 복습 드릴이 불편함 | **`chan-log.mooo.com` 감성의 초미니멀 로컬 웹 스튜디오(`langtea ui`)** 탑재. 외부 프레임워크 없이 깔끔한 타이포그래피(`Inter` + `Pretendard`), 다크/라이트 테마, 브라우저 즉시 음성 녹음(16kHz WAV), 드릴 가리기 모드 지원 |

---

## 2. 시스템 아키텍처 및 데이터 흐름 (Public / Private 이원화)

```text
[입력 소스 (Local Only)]
 ├── 영문 텍스트 / 아티클 (.txt, 직접 붙여넣기)
 ├── 유튜브 URL (yt-dlp 자막 추출 + 롤링 중복 제거)
 └── 발화 녹음 (웹 UI 16kHz WAV 직접 녹음 / .wav / .m4a)
           │
           ▼
[로컬 처리 엔진 (Python + OpenVINO GenAI / Fallback)]
 ├── 1. Ingest & Audio  : 텍스트 정제, VTT 중복 제거, 16kHz Mono PCM 변환
 ├── 2. Chunk Engine    : 로컬 LLM (INT4, GPU/NPU) → 관용 청크 + 신규 합성 드릴 생성
 ├── 3. Speech Engine   : 로컬 Whisper (NPU/CPU) → 개인 발화 고속 전사
 └── 4. Privacy & Copyright Guard (guard.py)
        ├── PII 정규식 스캐너 (이메일, 전화번호, 경로, 학번/주민번호, URL, 계정)
        ├── 사용자 지정 금지어 사전 (private/blocklist.txt — Git 비추적)
        └── 원문 유사도 검사기 (원문 문장 직인용 및 연속 6어절 이상 일치 차단)
           │
           ├───────────────────────────────────────────────┐
           ▼ [검증 통과 데이터만 저장]                      ▼ [무조건 로컬 격리]
[Public 저장소: study/ (Git 추적 · 오픈소스 공유)]   [Private 저장소: private/ (Git 제외)]
 └── study/weekXX/YYYY-MM-DD_slug.md                ├── private/raw_input/      (원본 텍스트/자막)
     (100% 자체 합성 예문 + 순수 영어 청크 덱)        ├── private/audio/          (원본 음성 녹음)
           │                                        ├── private/transcripts/    (개인 발화 전사본)
           │                                        ├── private/bundles/        (저녁 AI 교정 번들)
           ▼                                        └── private/blocklist.txt   (개인 고유명사 사전)
[공유 및 학습 출력]
 ├── Anki TSV 덱 (private/exports/anki_weekXX.tsv — 원클릭 임포트)
 ├── README.md 주간 현황판 자동 업데이트 (langtea stats --write)
 └── Git pre-commit 훅 (study/ 내 PII·저작권 위반 감지 시 커밋 즉시 차단)
```

---

## 3. 기술 스택 및 코드 품질 관리

불필요한 무거운 프레임워크를 배제하고 **Python 표준 라이브러리 + OpenVINO 생태계 + Ruff 엄격 관리**로 구성합니다.

| 구분 | 기술 / 도구 | 선정 이유 |
| --- | --- | --- |
| **언어 및 패키지 관리** | Python 3.11+, `uv`, `src/` 레이아웃 | 빠른 가상환경 동기화, 표준 패키징(`pyproject.toml`) 준수 |
| **린터 및 포매터** | `ruff` (`check` + `format`) | `PTH`(`pathlib` 강제), `UP`(최신 타입 힌트), `B`, `SIM`, `I`, `RUF` 등 Pythonic 코드 품질 유지 |
| **핵심 런타임 의존성** | `pyyaml`, `numpy` | 최소한의 가벼운 코어 의존성으로 클론 즉시 GUI/Anki/검사기 실행 가능 |
| **선택 의존성 (`[ai]`, `[youtube]`)** | `openvino-genai`, `huggingface-hub`, `yt-dlp` | Intel Core Ultra NPU/iGPU 추론 및 유튜브 자막 추출 시에만 선택 설치 |
| **로컬 웹 GUI** | `http.server`(`ThreadingHTTPServer`) + Vanilla HTML/CSS/JS | `chan-log.mooo.com` 디자인 토큰 완벽 재현, 0초 기동, 웹 오디오 녹음 지원 |
| **테스트** | `pytest` | Guard(개인정보/저작권), 파서, 자막 정제, Anki 익스포터, 웹 API 자동 검증 |

---

## 4. 디렉토리 구조

```text
langtea/
├── docs/
│   └── ARCHITECTURE.md             # 본 최종 기획 및 아키텍처 설계서
├── pyproject.toml                  # uv 프로젝트 메타데이터, 선택 의존성, Ruff·Pytest 설정
├── .gitignore                      # private/, models/, .venv/ 등 민감·대용량 경로 원천 차단
├── README.md                       # 오픈소스 스타터 가이드 및 주간 청크 학습 현황판
├── src/
│   ├── __init__.py
│   ├── config.py                   # 경로 정책(Public/Private), OpenVINO 디바이스·캐시 설정
│   ├── schemas.py                  # dataclass 기반 도메인 스키마 및 검증 모델
│   ├── guard.py                    # PII 스캐너, 원문 유사도 저작권 가드, Git 스테이징 검사기
│   ├── ingest.py                   # 로컬 텍스트/클립보드 정제 및 yt-dlp VTT 롤링 중복 제거
│   ├── audio.py                    # WAV 네이티브 리샘플러(16kHz Mono float32) 및 FFmpeg 연동
│   ├── parser.py                   # LLM JSON/구분자 복원 파서 및 YAML+Markdown 렌더러
│   ├── repository.py               # study/(Public) 및 private/(Private) 안전한 입출력 계층
│   ├── exporter.py                 # Anki TSV 생성기, PII 마스킹 교정 번들러, README 통계 갱신
│   ├── engines/
│   │   ├── __init__.py
│   │   ├── base.py                 # ChunkEngine / SpeechEngine Protocol 정의
│   │   ├── openvino_llm.py         # OpenVINO GenAI LLMPipeline (캐싱 및 디바이스 폴백)
│   │   ├── openvino_stt.py         # OpenVINO GenAI WhisperPipeline 래퍼
│   │   └── heuristic.py            # 모델 미설치 시 동작하는 오프라인 구문 추출·데모 엔진
│   ├── web/
│   │   ├── __init__.py
│   │   ├── server.py               # 로컬 전용(127.0.0.1) REST API 및 정적 파일 서버
│   │   └── static/
│   │       ├── index.html          # Chan's Log 스타일 단일 컬럼 에디토리얼 웹 스튜디오
│   │       ├── style.css           # chan-log.mooo.com 컬러/타이포그래피 시스템
│   │       └── app.js              # 청크 드릴, 실시간 Guard 프리뷰, 16kHz WAV 녹음기
│   └── cli.py                      # 통합 CLI (extract, transcribe, bundle, export, check, stats, hooks, ui)
├── study/                          # [Git 추적 · Public] 누구나 클론해 학습 가능한 클린 청크 덱
│   └── week01/
│       └── 2026-12-02_focus-and-routine.md
├── models/                         # [Git 제외] OpenVINO INT4/FP16 로컬 모델 가중치
├── private/                        # [Git 제외] 전사본, 원본 텍스트/오디오, 교정 번들, 금지어 사전
└── tests/                          # 단위 및 통합 테스트 스위트
```

---

## 5. 핵심 데이터 스키마 (`.md`)

### 5.1 공개 청크 파일 (`study/week01/2026-12-02_focus-and-routine.md` — Git 추적)

저작권과 개인정보 문제를 원천 제거하기 위해 `origin_url`과 원문 발췌(`original`)를 두지 않고, **누구나 바로 Anki와 스피킹 드릴에 쓸 수 있는 보편적 예문 구조**만 저장합니다.

```markdown
---
date: "2026-12-02"
week: 1
topic: "Focus and Daily Routine"
tags:
  - focus
  - productivity
  - routine
license: "CC0-1.0"
guard_verified: true
---

## 1. get sidetracked
- **meaning:** to lose focus and start doing something less important
- **meaning_ko:** 곁길로 새다, 본래 하던 일에서 주의가 흐트러지다
- **example:** It is easy to get sidetracked when message alerts keep popping up.
- **drill_past:** I got sidetracked for twenty minutes while organizing my desk.
- **drill_question:** What usually makes you get sidetracked when working on a long task?

## 2. carve out time
- **meaning:** to intentionally make time for an important activity in a busy schedule
- **meaning_ko:** 바쁜 일정 속에서 일부러 시간을 따로 내다
- **example:** Even on busy days, try to carve out time for quiet reading.
- **drill_past:** She carved out thirty minutes every morning to review her notes.
- **drill_question:** How do you carve out time for rest during a busy week?
```

### 5.2 비공개 발화 전사본 (`private/transcripts/2026-12-02_retelling.md` — Git 완전 제외)

```markdown
---
date: "2026-12-02"
kind: "retelling"
duration_sec: 142.5
visibility: "private"
---

### Transcript
Today I practiced using two chunks about focus. Sometimes I get sidetracked when...
```

---

## 6. 개인정보(PII) 및 저작권 방어 설계 (`guard.py`)

다른 학습자들이 안심하고 포크·활용할 수 있도록 **`study/` 디렉토리에는 아래 검사를 100% 통과한 문서만 기록**됩니다.

1. **금지 메타데이터 차단:** `origin_url`, `source_url`, `author`, `raw_text`, `original_quote` 등 저작물 출처/직인용 메타데이터 포함 시 즉시 거부.
2. **PII 패턴 자동 탐지:**
   - 이메일 주소, 국내외 전화번호(`010-xxxx-xxxx`, `+82...`), 주민등록번호/학번 패턴
   - 로컬 파일 시스템 경로(`C:\Users\...`, `/home/...`, `/Users/...`)
   - 웹 URL(`http://`, `https://`), IP 주소, `@핸들`
3. **개인 고유명사 블락리스트 (`private/blocklist.txt`):**
   - 본인 이름(영문/한글), 소속 학교/연구실/직장명, 지인 이름, 거주지 등을 줄 단위로 등록하면 대소문자 무시 매칭으로 차단.
   - `private/blocklist.txt` 파일 자체는 `.gitignore`에 등록되어 금지어 목록이 Git에 노출되는 역설을 방지.
4. **저작권 원문 유사도 가드 (Verbatim Lift Guard):**
   - 추출 시 입력된 원문 문장들과 생성된 `example`, `drill_past`, `drill_question` 간 유사도를 비교(`difflib.SequenceMatcher` 비율 $\ge 0.65$ 또는 타깃 청크 제외 연속 6어절 이상 동일 일치 시 차단).
   - 기사 전문이나 가사/대본 덩어리가 섞여 들어가는 현상을 원천 방지.
5. **Git 커밋 훅 연동 (`langtea hooks install`):**
   - `.git/hooks/pre-commit`을 자동 생성하여 `git commit` 시 `langtea check`를 실행, 오염된 파일이나 `private/`류 파일이 스테이징되면 커밋을 즉시 중단.

---

## 7. GUI 디자인 시스템 (`chan-log.mooo.com` 레퍼런스 반영)

블로그(`Chan's Log`)의 실제 스타일시트 구조와 조형 언어를 그대로 계승하여 **조용하고 집중도 높은 엔지니어링 노트북 감성**으로 설계합니다.

* **색상 팔레트 (`prefers-color-scheme` 자동 연동 + 수동 전환 지원):**
  * **Light:** 배경 `#ffffff`, 본문 `#111111`, 보조 `#666666`, 경계선 `#e2e2e2`, 링크 `#0055aa`, 코드/표면 `#f5f5f5`
  * **Dark:** 배경 `#161616`, 본문 `#e6e6e6`, 보조 `#888888`, 경계선 `#2e2e2e`, 링크 `#64b5f6`, 코드/표면 `#222222`
* **타이포그래피:**
  * 본문/제목: `Inter, Pretendard, -apple-system, BlinkMacSystemFont, sans-serif` (`16px`, `line-height: 1.65`, 한글 `word-break: keep-all`)
  * 날짜/주차/메타/유틸리티 버튼: `ui-monospace, SFMono-Regular, Menlo, Consolas, monospace`
* **레이아웃 및 인터랙션 원칙:**
  * `max-width: 740px` 중앙 단일 컬럼, `1px solid var(--border-color)` 헤어라인 구분선, 그림자(`box-shadow`) 배제, 절제된 모서리(`3px~4px`).
  * 알록달록한 뱃지 대신 `week01 · focus · routine` 형태의 가운뎃점(`·`) 모노스페이스 메타데이터 표기.
  * **핵심 화면 5탭:**
    1. **Deck:** 날짜·주차별 청크 목록(`Chan's Log` 글 목록 레이아웃) + **스피킹 드릴 모드(뜻/예문 가리기 토글)**
    2. **Extract:** 텍스트/유튜브 입력 → 로컬 AI 청크 추출 → **실시간 PII/저작권 Guard 검증 배지** 및 인라인 수정 후 `study/` 저장
    3. **Speak (Private):** 브라우저 마이크 즉시 녹음(16kHz Mono WAV 인코딩) 또는 파일 업로드 → 로컬 Whisper 전사 (`private/` 전용 격리 안내)
    4. **Export:** 주차별 Anki `.tsv` 다운로드 및 PII 마스킹 처리된 저녁 클라우드 AI 교정 번들 원클릭 복사
    5. **Guard:** `study/` 전체 무결성 검사, 개인 블락리스트(`private/blocklist.txt`) 편집, 디바이스 상태 확인

---

## 8. CLI 명령어 체계

```bash
# 1. 로컬 웹 스튜디오 실행 (Chan's Log 스타일 GUI)
uv run langtea ui

# 2. 텍스트 파일 또는 유튜브 URL에서 청크 추출 → 검증 후 study/week01/ 저장
uv run langtea extract path/to/article.txt --week 1 --topic "Deep Work"

# 3. 발화 녹음 전사 → private/transcripts/ 에 안전 격리 저장
uv run langtea transcribe private/audio/speaking.wav --kind retelling

# 4. 저녁 클라우드 AI 교정용 번들 생성 (PII 자동 마스킹 적용)
uv run langtea bundle --date 2026-12-02

# 5. 주차별 Anki 임포트용 TSV 일괄 생성
uv run langtea export --week 1

# 6. 공개 폴더(study/) 개인정보·저작권 무결성 검사 및 Git 훅 설치
uv run langtea check
uv run langtea hooks install

# 7. README.md 주간 학습 통계 자동 갱신
uv run langtea stats --write
```
