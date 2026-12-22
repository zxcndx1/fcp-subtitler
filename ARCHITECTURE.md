# ARCHITECTURE: 시스템 아키텍처 설계 (초안)

## 1. 아키텍처 핵심 방향
- **Intel Mac (`x86_64`) 경량 하이브리드 아키텍처**:
  - **외부 API**: Groq Whisper (`whisper-large-v3-turbo`, 세그먼트 + 단어 타임스탬프) + Google Gemini (`google-genai` 문맥·오탈자·추임새 교정)
  - **로컬 경량 처리**: `ffmpeg`/`ffprobe` 오디오 경량화 및 FPS 감지, 문자 일괄 지우기, 한국어 어미/조사 보호 기반 **4모드 자막 분할 엔진**, **Final Cut Pro `.moti` 템플릿 파싱 및 `.fcpxml` 생성**
- **Core / UI 완전 분리**: `core/` 패키지는 `PySide6`를 import하지 않아 단위 테스트(`pytest`), CLI, GUI 앱이 동일한 파이프라인을 공유합니다.

---

## 2. 전체 시스템 구조도

```mermaid
flowchart TB
    subgraph macOS_App["macOS Desktop App (x86_64 .app / PySide6)"]
        UI_Main["메인 워크스페이스\n(드롭존 + FPS / 언어 / FCP 타이틀 템플릿 선택)"]
        UI_Tools["고급 도구 설정\n(문자 일괄 지우기, 표준/단어별/스마트/타임라인, 프리셋)"]
        UI_Settings["설정 & 용어집\n(추임새, 교정 강도, Glossary, API 키, 캐시)"]
        UI_Result["결과 / 비교 편집기\n(원본 vs 교정본, SRT/TXT/FCPXML 저장, FCP 바로 열기)"]
        Worker["Background QThread Worker\n(비동기 실행 & 실시간 진행률)"]
    end

    subgraph Local_Mac["macOS 로컬 연동"]
        Keychain["macOS Keychain (keyring)\nGROQ_API_KEY / GEMINI_API_KEY"]
        AppSupport["~/Library/Application Support/FCPSubtitler/\nsettings.json, presets/, glossary.json, cache/"]
        MotionDir["~/Movies/Motion Templates.localized/\nTitles.localized/**/*.moti (읽기 전용 스캔)"]
        FCPApp["Final Cut Pro\n(com.apple.FinalCut)"]
    end

    subgraph Core_Engine["Core Pipeline Engine (Pure Python)"]
        Audio["audio.py\nffprobe FPS 감지 + 24MB 초과 ffmpeg 압축"]
        STT["stt_groq.py\nSHA-256 캐시 + Groq verbose_json (세그먼트+단어)"]
        LLM["llm_gemini.py\n타임스탬프 불변 JSON 배치 교정\n(추임새·강도·용어집·추가 프롬프트)"]
        Split["caption_splitter.py\n문자 일괄 지우기 + 4모드 분할\n(한국어 어미·조사 분리 방지)"]
        Moti["moti_parser.py\n.moti XML 스타일 추출"]
        FCPXML["fcpxml_builder.py\nFPS 프레임 정렬 <title lane='1'> .fcpxml 빌드"]
        SRT["srt_builder.py\nUTF-8 .srt / *.raw.srt / .txt 생성"]
    end

    UI_Main --> Worker
    UI_Main <--> MotionDir
    UI_Settings <--> AppSupport
    UI_Settings <--> Keychain
    UI_Tools <--> AppSupport

    Worker --> Audio --> STT --> LLM --> Split
    STT <--> AppSupport
    Split --> SRT
    Split --> FCPXML
    MotionDir --> Moti --> FCPXML
    SRT --> UI_Result
    FCPXML --> UI_Result
    UI_Result -->|"원클릭 오픈"| FCPApp
```

---

## 3. 핵심 모듈 설계

### 3.1 통합 설정 모델 (`SubtitleProfile` — `core/models.py`)
UI의 모든 커스텀 옵션이 단일 Pydantic 모델로 관리되어 `llm_gemini.py`, `caption_splitter.py`, `srt_builder.py`, `fcpxml_builder.py`에 일관되게 주입됩니다.

```python
class SubtitleProfile(BaseModel):
    preset_name: str = "표준 (Standard)"

    # 프로젝트 & FCP 타이틀 템플릿
    fps: str = "30"                                  # 23.98, 24, 25, 29.97, 30, 50, 59.94, 60
    selected_template_path: str = ""                 # ~/Movies/Motion Templates.localized/.../*.moti

    # 문자 일괄 지우기 (Whisper Auto Captions 벤치마킹)
    remove_symbols: bool = True
    symbols_to_remove: str = ', . - "'               # 사용자 직접 편집 + 기본값 초기화

    # AI 교정 (Gemini)
    remove_fillers: bool = True
    filler_words: list[str] = ["음", "어", "그", "아", "이제"]
    proofread_level: Literal["minimal", "standard", "polish"] = "standard"
    custom_instruction: str = ""

    # 자막 콘트롤 & 분할 모드 (로컬 경량 엔진)
    split_mode: Literal["standard", "word", "smart", "timeline"] = "smart"
    max_chars_per_line: int = 20                     # 공백 포함/제외 기준
    min_chars_per_line: int = 2                      # 외톨이 단어 방지
    count_spaces: bool = True
    max_lines: Literal[1, 2] = 2
    max_duration_ms: int = 5000                      # 최대 노출 시간
    split_flex: int = 5                              # 분할 유연성 버퍼
    timeline_interval_ms: int = 3000                 # 타임라인 모드 고정 간격

    # 싱크 및 출력 옵션
    min_duration_ms: int = 700
    min_gap_ms: int = 40
    global_offset_ms: int = 0
    save_raw_srt: bool = True
    save_txt: bool = True
    save_fcpxml: bool = True
```

### 3.2 Final Cut Pro `.moti` 파싱 및 `.fcpxml` 빌드 (`moti_parser.py`, `fcpxml_builder.py`)
1. **템플릿 스캔**: `~/Movies/Motion Templates.localized/Titles.localized/`를 재귀 탐색해 `.moti` 파일 목록(`카테고리 / 템플릿명`, 절대 경로, 상대 `~/Titles.localized/...` 참조 경로)을 수집합니다.
2. **스타일 파라미터 추출 (`moti_parser.py`)**:
   - `.moti` XML에서 서체(`<font>`), 크기(`Size` / `크기`), 색상(`Red`/`Green`/`Blue` 및 `빨간색`/`초록색`/`파란색`), 불투명도(`Opacity`), 자간(`Tracking`), 외곽선 두께(`Width`), 그림자(`Drop Shadow`: 거리·각도·불투명도)를 추출합니다.
   - 특정 파라미터가 없거나 파싱 실패 시에도 안전한 기본값으로 폴백하여 `.fcpxml` 생성이 중단되지 않도록 합니다.
3. **프레임 정렬 `.fcpxml` 생성 (`fcpxml_builder.py`)**:
   - 프로젝트 `fps`를 정확한 유리수 프레임 시간으로 매핑합니다 (예: `23.98` → `1001/24000s`, `29.97` → `1001/30000s`, `30` → `100/3000s`, `60` → `100/6000s`).
   - 각 자막 세그먼트의 `start_ms`, `end_ms`를 프레임 경계로 스냅해 타임라인 겹침·드리프트를 방지하고 `<effect ref="..."/>`로 사용자 `.moti`를 연결한 `<title lane="1">` 클립을 생성합니다.
   - 생성 완료 후 UI 버튼에서 `open -b com.apple.FinalCut <path.fcpxml>`로 즉시 열기를 실행합니다.

### 3.3 타임스탬프 불변 Gemini 교정 (`llm_gemini.py`)
1. Groq STT에서 `verbose_json`으로 세그먼트와 **단어 타임스탬프**를 확보해 SHA-256 해시 캐시(`cache/<hash>_stt.json`)에 저장합니다.
2. Gemini에는 `[{"id": int, "text": str}]`만 50~80개 배치(직전 3~5문장 참고 문맥 + 용어집 + 사용자 `SubtitleProfile` 규칙 포함)로 전달합니다.
3. Pydantic Structured Output으로 교정된 `[{id, text}]`만 수신하고 원본 타임스탬프에 재결합합니다.
4. 누락/오류 시 재시도 후 실패 세그먼트만 원본 텍스트로 안전 폴백합니다.

### 3.4 경량 로컬 자막 분할 엔진 (`caption_splitter.py`)
외부 AI 호출 없이 순수 Python 규칙으로 즉시 재실행 가능하며, 사용자가 슬라이더나 모드를 바꿀 때 **API 비용 0원으로 실시간 재적용**됩니다.
- **`standard`**: 교정된 문장 세그먼트를 그대로 유지하며 줄바꿈(`max_chars_per_line`, `max_lines`)만 적용
- **`word`**: 단어 단위 타임스탬프 기반으로 분할 (쇼츠/릴스 최적화)
- **`smart`**: 한국어 종결어미(`습니다`, `어요`, `네요`, `거든요`, `잖아요` 등)·연결어미(`면서`, `지만`, `는데`, `어서` 등)를 우선 분할점으로 삼고, 조사·접착어·보호 구문(영문 복합명사 등)이 분리되지 않도록 가중치 계산
- **`timeline`**: 고정 간격(`timeline_interval_ms`) 단위로 균일 분할
- 모든 모드에서 마지막 단계로 **문자 일괄 지우기(`symbols_to_remove`)**, `min_gap_ms` 보정, 빈 자막 제거 및 인덱스 `1..N` 재정렬을 수행합니다.

### 3.5 비동기 UI 스레드 분리 (`worker.py`)
- `ffmpeg`, Groq API, Gemini 배치 호출, `.fcpxml` 빌드는 모두 `QThread` 백그라운드 워커에서 실행하며 진행률(`0~100%`), 현재 단계, 남은 시간, `[작업 취소]` 신호를 메인 UI로 전달합니다.

---

## 4. 프로젝트 디렉터리 구조

```text
/Users/applemac/project/
├── GEMINI.md                     # AI 에이전트/개발자 가이드라인
├── PRD.md                        # 제품 요구사항 정의서
├── TECH_STACK.md                 # 기술 스택 및 선정 근거
├── ARCHITECTURE.md               # 시스템 아키텍처 설계서
├── ROADMAP.md                    # 단계별 개발 로드맵
├── DESIGN.md                     # Apple 디자인 토큰 정의
├── pyproject.toml                # uv / Python 프로젝트 설정 및 의존성
├── .env.example                  # 개발/CLI용 환경변수 예시
├── packaging/
│   ├── fcp_subtitler.spec        # PyInstaller macOS x86_64 .app 빌드 스펙
│   ├── build_macos_x86_64.sh     # .app 생성, ad-hoc 서명, .dmg 패키징 스크립트
│   └── assets/                   # 앱 아이콘 (icon.icns)
├── src/
│   └── fcp_subtitler/
│       ├── __init__.py
│       ├── core/                 # UI 비종속 순수 코어 엔진
│       │   ├── models.py         # Segment, WordToken, MotiStyle, SubtitleProfile
│       │   ├── settings.py       # App Support 설정/프리셋/용어집 & Keychain 연동
│       │   ├── audio.py          # ffmpeg/ffprobe 탐색, FPS 감지, 24MB 초과 압축
│       │   ├── stt_groq.py       # Groq Whisper API (verbose_json) & 해시 캐시
│       │   ├── llm_gemini.py     # 커스텀 규칙 기반 Gemini 배치 교정기
│       │   ├── caption_splitter.py # 문자 지우기 & 4모드 스마트 분할 엔진
│       │   ├── moti_parser.py    # Final Cut Pro .moti 템플릿 스캔 & XML 스타일 파싱
│       │   ├── fcpxml_builder.py # FPS 프레임 정렬 .fcpxml 생성 & FCP 실행 유틸
│       │   ├── srt_builder.py    # UTF-8 .srt / *.raw.srt / .txt 직렬화
│       │   └── pipeline.py       # 전체 단계 오케스트레이션
│       ├── ui/                   # macOS PySide6 데스크톱 앱
│       │   ├── app.py            # QApplication 진입점
│       │   ├── main_window.py    # 메인 창 (드롭존, FPS/언어/FCP 템플릿 선택, 하단 툴팁)
│       │   ├── subtitle_table.py # 원본 vs 교정본 비교·인라인 수정 및 미리보기
│       │   ├── tools_dialog.py   # 고급 도구 (문자 일괄 지우기, 4모드 분할, 프리셋)
│       │   ├── settings_dialog.py# API 키(Keychain), 추임새, 용어집, 캐시 설정
│       │   └── worker.py         # 백그라운드 파이프라인 QThread 워커
│       └── cli.py                # 경량 CLI 진입점
└── tests/
    ├── test_moti_fcpxml.py       # .moti 스캔/파싱 및 FPS 유리수 프레임 정렬 테스트
    ├── test_caption_splitter.py  # 4모드 분할, 한국어 어미/조사 보호, 기호 제거 테스트
    ├── test_llm_merge.py         # ID 매핑, 추임새 제거, 폴백 무결성 테스트
    └── test_settings.py          # 프리셋 저장/로드 테스트
```
