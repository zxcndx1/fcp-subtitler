# GEMINI.md — AI 에이전트 및 개발 가이드라인

이 문서는 AI 코딩 에이전트(Antigravity / Gemini)와 개발자가 본 프로젝트를 구현·수정할 때 반드시 준수해야 하는 프로젝트 대전제와 기술 규칙을 정의합니다.

---

## 1. 프로젝트 핵심 컨텍스트 및 대전제
- **대전제 (Intel Mac Target)**: 본 앱은 **Intel 기반 macOS (`x86_64`)** 환경(기준 기기: 2019 MacBook Pro 16", Intel Core i7 6-Core, 32GB RAM)에서 발열·팬 소음·속도 저하 없이 자막을 생성하기 위해 제작하는 **경량 로컬 + 외부 API 하이브리드 macOS 데스크톱 앱(`.app`)** 입니다.
- **최종 배포 형태**: **GitHub 오픈소스 프로젝트**로 공개 및 배포(`.app` / `.dmg`)하며, 사용자가 코드 수정 없이 앱 UI에서 본인 API 키(BYOK), 자막 생성 규칙(한 줄 최대 글자 수, 줄 수, 추임새 제거, 문자 일괄 지우기, 프리셋 등), **Final Cut Pro 타이틀 템플릿**을 자유롭게 선택·커스텀할 수 있어야 합니다.
- **핵심 파이프라인**:
  1. Final Cut Pro 추출 `.mp3` (최장 20분, 확장: `.m4a`/`.wav`/영상) 입력
  2. 로컬 `ffmpeg` 경량화(24MB 초과 시) 및 FPS 감지/선택
  3. **Groq Whisper API** 타임코드·토큰 추출 (해시 캐싱)
  4. **Google Gemini API** 문맥·오탈자·고유명사·추임새 교정 (타임스탬프 불변 JSON)
  5. **로컬 경량 후처리 엔진**: 문자 일괄 지우기 + 한국어 어미/조사 보호 스마트 분할(`표준`/`단어별`/`스마트`/`타임라인`)
  6. 앱 내 비교/편집 → **`.srt` / `.txt` / `.fcpxml` (Final Cut Pro 저장 타이틀 `.moti` 적용)** 출력 및 **Final Cut Pro 원클릭 열기**

---

## 2. 절대 준수 규칙 (Hard Constraints)

1. **무거운 로컬 ML 및 비대해진 런타임 금지 (Intel Mac 보호)**
   - `torch`, `torchaudio`, `tensorflow`, `openai-whisper`, `faster-whisper`, 로컬 `whisper.cpp` GGML 대용량 모델(`ggml-*.bin`), `CoreML` 인코더 번들링 등 무거운 로컬 추론 의존성을 **절대 추가하지 않습니다.**
   - 크로미움을 통째로 번들링하는 `Electron`을 사용하지 않으며, 네이티브 위젯 기반의 경량 Python GUI(`PySide6`, `universal2`/`x86_64` 호환)를 사용합니다.
   - 로컬에서는 `ffmpeg` 경량 전처리, 텍스트 규칙 기반 후처리, `.moti` XML 파싱, `.fcpxml` 빌드만 수행합니다.
2. **최신 공식 Gemini SDK 사용**
   - 반드시 **`google-genai`** 패키지의 `from google import genai` 인터페이스를 사용합니다.
   - 레거시 패키지인 `google-generativeai` (`genai.configure(...)`) 코드는 절대 작성하지 않습니다.
3. **타임스탬프 불변 원칙 (Timestamp Immutability)**
   - Gemini에게 `.srt` 또는 `.fcpxml` 타임코드 문자열을 직접 생성하거나 수정하게 하지 않습니다.
   - 항상 `id` 기반 JSON 세그먼트(`[{"id": int, "text": str}]`)만 교정받아 원본 Whisper 타임스탬프와 재결합합니다.
4. **Final Cut Pro 타이틀 템플릿(`.moti`) 연동 필수 원칙**
   - 사용자의 macOS에 저장된 `~/Movies/Motion Templates.localized/Titles.localized/` 하위 **Final Cut Pro 타이틀 템플릿(`.moti`)** 을 자동 스캔·선택할 수 있어야 합니다.
   - 선택한 `.moti` XML의 스타일 속성(서체, 크기, 색상, 불투명도, 자간, 외곽선, 그림자 — 영문/한국어 로컬라이징 파라미터 키 모두 대응)을 파싱하고, 프로젝트 **FPS 프레임 유리수 시간**에 정확히 맞춘 `.fcpxml` (`lane="1"` `<title>`)을 생성합니다.
   - 타인의 상용/독점 `.moti` 템플릿 파일은 GitHub 저장소에 무단 포함하지 않고, 사용자 로컬 템플릿을 스캔하는 것을 기본으로 합니다.
5. **오픈소스 보안 및 macOS 표준 경로 준수**
   - `GROQ_API_KEY`, `GEMINI_API_KEY` 등 어떠한 시크릿이나 개인 경로도 코드·설정·테스트·Git 기록에 하드코딩하지 않습니다.
   - GUI 앱에서는 사용자 API 키를 **macOS Keychain (`keyring`)** 에 저장하고(개발/CLI에서는 `.env` 폴백 허용), 사용자 설정·프리셋·용어집·캐시는 `~/Library/Application Support/FCPSubtitler/`에 저장합니다.
6. **모든 자막 규칙의 데이터화 (No Hardcoded Style Rules)**
   - 한 줄 최대 글자 수, 최소 글자 수, 최대 줄 수, 최대 노출 시간, 분할 유연성, 추임새 제거 기본값/단어, 제거 기호 문자열, 마침표 제거, 교정 강도, 싱크 오프셋, FPS, 모델명, 기본 FCP 타이틀 템플릿 등은 반드시 `SubtitleProfile` 설정 모델을 통해 UI에서 변경·프리셋 저장이 가능해야 합니다.
7. **출력 호환성 및 UI 비동기성**
   - `.srt`는 **UTF-8 (BOM 없음)**, 순차 인덱스(`1..N`), 쉼표 밀리초 구분자(`HH:MM:SS,mmm --> HH:MM:SS,mmm`)를 엄격히 준수합니다.
   - `.fcpxml` 생성 및 교정 실패 시 원본 폴백 안전장치를 유지합니다.
   - 파일 변환, API 호출, `.moti` 스캔/파싱은 반드시 백그라운드 워커(`QThread`)에서 실행해 macOS 앱 UI가 멈추지(Beachball 현상) 않도록 합니다.

---

## 3. 코드 스타일 및 아키텍처 컨벤션
- **Core / UI 엄격 분리**:
  - `src/fcp_subtitler/core/`: `PySide6`를 import하지 않는 순수 비즈니스 로직
    - `models.py`, `settings.py`, `audio.py`, `stt_groq.py`, `llm_gemini.py`, `caption_splitter.py`, `moti_parser.py`, `fcpxml_builder.py`, `srt_builder.py`, `pipeline.py`
  - `src/fcp_subtitler/ui/`: `PySide6` 기반 macOS 데스크톱 UI
    - `main_window.py`, `subtitle_table.py`, `settings_dialog.py`, `tools_dialog.py`, `worker.py`
  - `packaging/`: `PyInstaller` `x86_64` `.app` / `.dmg` 패키징 스크립트 및 리소스
- **타입 힌트 필수**: 모든 함수 시그니처와 설정 구조에 Python Type Hints 및 `pydantic` 모델을 명시합니다.
- **언어 규칙**:
  - 앱 UI 텍스트, 사용자 안내 메시지, 주석의 도메인 설명, 문서는 **한국어**를 기본으로 작성합니다.
  - 변수명, 함수명, 클래스명, 설정 키는 명확한 **영어** 식별자를 사용합니다.

---

## 4. 문서 동기화 규칙
- 아키텍처, 커스텀 설정 항목, 의존성 패키지, FCPXML/템플릿 처리 방식, 빌드 방식에 변경이 발생하면 `PRD.md`, `TECH_STACK.md`, `ARCHITECTURE.md`, `ROADMAP.md`의 해당 항목도 함께 최신 상태로 업데이트합니다.
