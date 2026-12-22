# TECH_STACK: 기술 스택 및 선정 근거 (초안)

## 1. 기술 선정 대전제
1. **Intel Mac (`x86_64`) 경량 하이브리드 앱**:
   - 무거운 AI 추론(음성 인식, 문맥 교정)은 **외부 API**로 처리해 발열과 대기 시간을 없앱니다.
   - 경량 로컬 처리(`ffmpeg` 전처리, 한국어 규칙 기반 자막 분할, 문자 일괄 지우기, **`.moti` 스타일 파싱 및 `.fcpxml` 빌드**)는 순수 Python 표준/경량 라이브러리로 수행합니다.
   - 로컬 `whisper.cpp` / `PyTorch` / `CoreML` / `Electron`은 **모두 배제**합니다.
2. **단일 언어(Python) 코어 + 네이티브급 macOS GUI (`PySide6`)**: `x86_64` / `universal2` 공식 휠을 지원하며, 파일 드래그 앤 드롭·테이블 편집·비동기 `QThread`·패키징(`PyInstaller`)이 모두 안정적입니다.
3. **추가 구독 비용 \$0 (BYOK)**: 사용자가 본인의 Groq 무료 API 키와 Gemini API 키를 등록해 사용합니다.

---

## 2. 전체 기술 스택 요약

| 구분 | 선택 기술 | 역할 및 Intel Mac 적합성 |
| :--- | :--- | :--- |
| **타겟 플랫폼** | **macOS (`x86_64` Primary)** | Intel Mac 네이티브 동작 최우선 보장 (`universal2` 호환) |
| **언어 / 환경 관리** | `Python 3.12+` + `uv` (`pyproject.toml`) | 빠른 의존성 해결 및 재현 가능한 빌드 환경 (Homebrew Intel 지원 종료 영향 없이 `uv`가 사전 빌드 Python 관리) |
| **macOS 데스크톱 GUI** | **`PySide6` (Qt 6)** | 공식 `universal2`(`x86_64`) 휠, 드롭존·설정/고급 도구 오버레이·비교 테이블·`QThread` 비동기 실행 |
| **앱 패키징 / 배포** | **`PyInstaller`** + `hdiutil` / `create-dmg` | `target_arch='x86_64'`로 독립 실행 `.app` 및 `.dmg` 빌드 |
| **시크릿 보안 저장** | **`keyring`** (macOS Keychain) | 사용자 API 키를 시스템 키체인에 암호화 보관 (개발/CLI용 `.env` 폴백) |
| **오디오 전처리 / FPS 감지** | 시스템 **`ffmpeg` / `ffprobe`** (`subprocess`) | 24MB 초과 MP3를 16kHz 모노 64kbps 압축 및 영상 파일 FPS 자동 감지 (`/usr/local/bin/ffmpeg` 자동 탐색) |
| **음성 인식 (STT)** | **Groq Cloud API** (`groq` SDK)<br>기본 모델: `whisper-large-v3-turbo` | 초고속 타임스탬프 추출 (`verbose_json`: 세그먼트 + **단어 단위 타임스탬프** 포함 — `단어별`/`스마트` 분할 모드에 필수) |
| **문맥·오탈자 교정** | **Google Gemini API** (`google-genai` SDK)<br>기본 모델: 최신 Flash 계열 (UI 변경 가능) | Structured Output(`[{id, text}]`)으로 타임코드 불변 오탈자·고유명사·추임새 교정 |
| **FCP 타이틀 파싱 / FCPXML 생성** | Python 표준 **`xml.etree.ElementTree`** + `re` + `fractions.Fraction` | 추가 무거운 의존성 없이 `~/Movies/Motion Templates.localized/Titles.localized/`의 **`.moti` XML 파싱** 및 프레임 유리수 정렬 **`.fcpxml` 생성** |
| **Final Cut Pro 연동** | macOS **`open -b com.apple.FinalCut`** (`subprocess`) / `QDesktopServices` | 생성된 `.fcpxml`을 Final Cut Pro에서 원클릭으로 즉시 오픈 |
| **데이터 검증 / 설정** | `pydantic` v2 | `SubtitleProfile`, 프리셋, `.moti` 파싱 모델, Gemini JSON 스키마 검증 |
| **SRT 직렬화 / 파싱** | `srt` (순수 Python) | Final Cut Pro 표준 UTF-8 `.srt` 출력 및 타임코드 겹침 보정 |
| **테스트 / 코드 품질** | `pytest`, `ruff` | 스마트 분할 규칙, `.moti` 파싱, `.fcpxml` 프레임 정렬, ID 매핑 폴백 단위 테스트 |

---

## 3. 벤치마킹 기술 선별 결과 (`Whisper Auto Captions.app` 대비)

| 분석된 기술 요소 | Intel Mac 적합성 | 채택 여부 및 우리 방식 |
| :--- | :--- | :--- |
| `.moti` XML 스타일 파싱 & `.fcpxml` (`lane="1"`) 생성 | ✅ 매우 가볍고 핵심 가치 높음 | **✅ 필수 채택** (`core/moti_parser.py`, `core/fcpxml_builder.py`) |
| Final Cut Pro(`com.apple.FinalCut`) 원클릭 실행 | ✅ 네이티브 명령 1줄 | **✅ 필수 채택** |
| 한국어 어미/조사 분리 방지 규칙 + 4모드 분할 프리셋 | ✅ 순수 텍스트 연산 (CPU 부담 0) | **✅ 채택** (`core/caption_splitter.py`, `NLTagger` 대신 경량 Python 규칙/사전 기반 구현) |
| 문자 일괄 지우기(사용자 정의 기호 문자열) | ✅ 초경량 | **✅ 채택** |
| FPS 자동 감지 및 최근접 프레임 레이트 매칭 | ✅ `ffprobe` 초경량 | **✅ 채택** |
| `whisper.cpp` GGML 모델(1.5~3.1GB) + 모델 다운로더 | ❌ Intel Mac 발열/느림/용량 과다 | **❌ 제외** (Groq Whisper API로 대체) |
| Apple Silicon `CoreML` 가속 인코더 | ❌ Intel Mac 미지원 | **❌ 제외** |
| 외장 SSD 모델 폴더 Security-Scoped Bookmark | ❌ 로컬 모델 미사용으로 불필요 | **❌ 제외** |

---

## 4. macOS 저장소 및 패키징 고려사항
- **사용자 설정/프리셋/캐시**: `~/Library/Application Support/FCPSubtitler/` (`settings.json`, `presets/`, `glossary.json`, `cache/`)
- **FCP 타이틀 템플릿 스캔 경로**: `~/Movies/Motion Templates.localized/Titles.localized/` (읽기 전용 스캔, 앱은 템플릿 파일을 수정하지 않음)
- **외부 `ffmpeg` 안내**: 시스템 설치 경로(`/usr/local/bin/ffmpeg` 등)를 자동 탐색하며 미설치 시 안내 배너와 수동 경로 지정 기능을 제공합니다.
- **macOS Gatekeeper**: 유료 공증 없이 GitHub Releases 배포 시 Ad-hoc 서명(`codesign --force --deep -s -`)을 적용하고 `README.md`에 최초 실행 안내(`xattr -cr`)를 포함합니다.
