# FCP Subtitler

> **Intel Mac(`x86_64`)을 위한 초경량 로컬 + 외부 API 하이브리드 Final Cut Pro AI 자막 생성기**

Apple Silicon 가속을 사용할 수 없는 Intel 기반 Mac에서도 **발열·팬 소음·대기 시간 없이** 자막을 만들고, **Final Cut Pro에 저장된 타이틀 템플릿(`.moti`)** 을 그대로 입힌 `.fcpxml`을 원클릭으로 열 수 있는 오픈소스 macOS 데스크톱 앱입니다.

---

## 주요 특징

- **Intel Mac 경량 하이브리드 구조**
  - 무거운 로컬 AI 모델(`whisper.cpp` GGML 수 GB, `PyTorch`, `CoreML`, `Electron`)을 사용하지 않습니다.
  - **Groq Whisper API**(`whisper-large-v3-turbo`)로 수 초 내 타임코드·단어 타임스탬프 추출 (SHA-256 해시 캐싱으로 재호출 방지)
  - **TinyASR 오프라인 엔진 선택 지원** (`dkaraush/tinyasr`, INT4 Zipformer, ~36MB 한국어 팩 온디맨드 다운로드) — API 키·할당량·인터넷 없이 Intel Mac CPU에서 로컬 전사 + 용어집 컨텍스트 바이어싱 지원
  - **Google Gemini API**(`google-genai` Structured Output)로 타임스탬프를 절대 깨뜨리지 않는 JSON(`[{id, text}]`) 문맥·오탈자·고유명사·추임새 교정 (503/지연 시 빠른 원본 폴백)
- **Final Cut Pro 타이틀 템플릿(`.moti`) 연동 & 원클릭 열기**
  - `~/Movies/Motion Templates.localized/Titles.localized/` 하위의 `.moti` 템플릿 자동 스캔 및 선택
  - 서체·크기·색상(영문/한국어 파라미터 키 대응)·불투명도·자간·윤곽선·그림자 XML 파싱
  - 프로젝트 FPS(`23.98`, `24`, `25`, `29.97`, `30`, `50`, `59.94`, `60`) 유리수 프레임 정렬 `.fcpxml` (`<title lane="1">`) 생성
  - **`Final Cut Pro에서 자막 확인하기`** 버튼으로 즉시 오픈
- **전면 커스텀 & 경량 로컬 후처리**
  - **4가지 분할 모드**: `표준` / `단어별` / `스마트`(한국어 종결·연결어미 우선 분할, 조사/보호 구문 분리 방지, 외톨이 단어 보정) / `타임라인`
  - **문자 일괄 지우기**: 제거할 기호 직접 입력 및 초기화
  - **프리셋 매니저**: 자막 규칙 + FPS + FCP 타이틀 템플릿 조합 저장·복제·불러오기·삭제
  - **원본 vs 교정본 비교·인라인 편집기**: 변경 하이라이트, 글자 수 초과 경고, 개별 원본 되돌리기, **API 미호출 즉시 재적용**
  - **실시간 `[모델 불러오기]`**: Groq / Gemini 계정에서 사용 가능한 최신 모델 목록 자동 조회
- **오픈소스 보안 (BYOK)**
  - API 키는 코드에 포함되지 않으며 **macOS Keychain (`keyring`)** 에 암호화 저장됩니다.
  - `.gitignore`, `scripts/check_secrets.py`, `.githooks/pre-commit`, GitHub Actions 시크릿 검사가 기본 적용되어 있습니다.

---

## 사전 준비

1. **FFmpeg 설치** (24MB 초과 오디오 경량화 및 영상 FPS 자동 감지용)
   - Intel Mac 기본 경로(`/usr/local/bin/ffmpeg`)를 자동 탐색합니다.
2. **무료/본인 API 키 발급**
   - **Groq API Key**: https://console.groq.com/keys
   - **Gemini API Key**: https://aistudio.google.com/apikey

---

## 무료 티어 한도 및 초과 시 동작

| 서비스 | 주요 무료 한도 (변동 가능) | 한도 초과(`429`) 시 앱 동작 |
| :--- | :--- | :--- |
| **Groq Whisper** (`whisper-large-v3-turbo`) | 파일당 **25 MB** (`24 MB` 초과 시 자동 경량화)<br>시간당 **30분** · 일일 **2시간** 오디오<br>분당 10회 · 일일 100회 요청 | 최대 **3회 자동 재시도** (`Retry-After` 반영)<br>최종 실패 시 작업 중단 및 오류 팝업 표시 |
| **Google Gemini** (`google-genai`) | 모델·계정별 분당/일일 요청 및 토큰 한도 상이<br>(Google AI Studio에서 실시간 한도 확인) | 배치당 최대 **2회 자동 재시도**<br>실패한 배치만 **Groq 원본 텍스트로 자동 폴백** (전체 자막 생성은 계속 완료) |

- **무료 한도 절약 팁**
  - 한 번 전사한 오디오는 로컬 SHA-256 캐시에 저장되므로, 자막 규칙·FCP 타이틀 템플릿 변경 시 **`규칙·템플릿 즉시 재적용 (API 미호출)`** 버튼을 사용하면 토큰을 전혀 소모하지 않습니다.
  - Gemini 한도가 부족하거나 빠른 추출만 필요할 때는 메인 화면의 **`Gemini 교정 건너뛰기`** 를 체크하거나, `설정 > API & 시스템`에서 더 가벼운 Flash-Lite 계열 모델을 선택하세요.
  - 각 서비스의 정확한 최신 한도는 Groq Console / Google AI Studio 정책에 따라 달라질 수 있습니다.

---

## 개발 환경 실행

```bash
git clone https://github.com/zxcndx1/fcp-subtitler.git
cd fcp-subtitler

# Git 커밋 전 시크릿 검사 훅 활성화
git config core.hooksPath .githooks

# 의존성 설치 (uv)
uv sync --extra dev

# GUI 앱 실행
uv run fcp-subtitler-gui

# CLI 실행 (예시)
uv run fcp-subtitler templates
uv run fcp-subtitler run "/경로/오디오.mp3" --open-fcp
```

개발/CLI 환경에서 키체인 대신 `.env` 파일을 쓰려면 `.env.example`을 `.env`로 복사해 키를 입력하세요.

---

## Intel Mac (`x86_64`) `.app` / `.dmg` 패키징

```bash
chmod +x packaging/build_macos_x86_64.sh
./packaging/build_macos_x86_64.sh
```

빌드 산출물:
- `dist/FCP Subtitler.app`
- `dist/FCP-Subtitler-0.1.0-x86_64.dmg`

### 최초 실행 시 macOS Gatekeeper 안내
유료 Apple Developer 공증(Notarization)이 없는 오픈소스 Ad-hoc 서명 앱이므로, 다른 Mac에서 처음 실행할 때 경고가 뜨면 터미널에서 아래 명령을 한 번 실행하세요.

```bash
xattr -cr "/Applications/FCP Subtitler.app"
```

---

## 테스트 및 품질 검사

```bash
QT_QPA_PLATFORM=offscreen uv run pytest -v
uv run ruff check src tests scripts
python3 scripts/check_secrets.py --all
```

---

## 참고 및 영감 (Acknowledgements)

- 오프라인 STT 엔진은 [dkaraush/tinyasr](https://github.com/dkaraush/tinyasr) (Apache-2.0 License) C API(`libtinyasr.dylib`)와 Hugging Face `TelegramMessenger/TinyASR` 모델 팩을 사용합니다.
- Final Cut Pro 자막 워크플로우(분할 모드 개념, 문자 일괄 지우기, `.moti` 타이틀 템플릿 연동 아이디어)는 **Whisper Auto Captions** 등 기존 도구에서 영감을 받았으며, 코드·바이너리·모델·템플릿 자산은 포함하지 않고 Intel Mac용 경량 하이브리드 구조로 **독립 구현**했습니다.
- 앱 UI 디자인 토큰(`DESIGN.md`)은 [getdesign.md](https://getdesign.md/apple/design-md) / [VoltAgent/awesome-design-md](https://github.com/VoltAgent/awesome-design-md)의 Apple 디자인 시스템을 참고했습니다.

---

## 라이선스

[MIT License](LICENSE)
