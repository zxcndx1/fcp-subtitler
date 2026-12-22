# macOS 앱 개발 플레이북 (`MACOS_APP_PLAYBOOK.md`)

> **목적**: **FCP Subtitler (Intel Mac용 경량 AI 자막 생성 앱)** 을 설계·구현·패키징하면서 직접 검증하고 해결한 노하우를 정리한 재사용 가이드입니다. 다음 macOS 데스크톱 앱을 만들 때 이 문서를 참고하거나 AI 에이전트에게 컨텍스트로 전달하세요.

---

## 1. Intel Mac (`x86_64`) 앱 아키텍처 원칙
- **경량 하이브리드 구조 우선**: Intel Mac에서는 Apple Silicon 가속(CoreML/MLX/ANE)이나 CUDA가 없으므로, 무거운 로컬 ML(`torch`, `openai-whisper`, `faster-whisper`, 대용량 GGML 모델)과 `Electron`을 배제합니다.
- **역할 분담**:
  - **로컬**: 가벼운 GUI(`PySide6`), 전처리(`ffmpeg`/`ffprobe`), 규칙 기반 후처리, XML 파싱/생성
  - **외부 API**: 무거운 AI 추론 (STT, LLM 교정 등) + 해시 캐싱으로 비용·대기 시간 최소화
- **Core / UI 엄격 분리**:
  - `src/<pkg>/core/`는 `PySide6`를 절대 `import`하지 않는 순수 비즈니스 로직으로 유지 → `pytest` 검증·CLI·GUI가 동일한 코어를 공유합니다.
  - CI나 검증 시 `grep -rn "PySide6" src/<pkg>/core/`로 분리 상태를 자동 확인합니다.
- **비동기 UI 필수**:
  - 파일 스캔, `ffmpeg`, API 호출, 연결 테스트, 모델 목록 조회는 모두 `QThread` 워커에서 실행해 UI 멈춤(Beachball)을 방지합니다.

---

## 2. 개발 환경 구축 팁 (Homebrew Intel 지원 종료 대응)
- Homebrew는 Intel macOS(`x86_64`)용 bottle 제공을 중단해 설치 시 소스 컴파일(발열/실패 위험)이 발생할 수 있습니다.
- **권장 설치 방식**:
  - **Python**: `uv` 사용 (사전 빌드된 `cpython-3.13.x-macos-x86_64` 자동 관리, `uv sync --extra dev`)
  - **Node.js**(MCP 서버 등에 필요한 경우): `brew install node` 대신 **https://nodejs.org 공식 `.pkg` 설치 파일** 사용
  - **PySide6**: 공식 `universal2`(`x86_64` 지원) 사전 빌드 휠이 바로 설치됨 (`QtWebEngine` 등 불필요한 모듈은 `PyInstaller` `excludes`로 제외해 번들 용량 절감)

---

## 3. 외부 AI API 연동 패턴 (안정성 · 비용 절약)
1. **Groq Whisper STT (`groq` SDK)**
   - 무료 한도(파일당 25MB) 대비 **`24MB` 초과 시 `ffmpeg`로 `16kHz`, `mono`, `64kbps MP3` 자동 압축**.
   - `response_format="verbose_json"`, `timestamp_granularities=["segment", "word"]`로 세그먼트·단어 타임스탬프를 함께 확보해 `단어별`/`스마트` 분할에 활용.
   - 입력 오디오의 **SHA-256 해시 캐시**를 `~/Library/Application Support/<App>/cache/`에 저장해 규칙·템플릿만 수정할 때 API를 다시 호출하지 않도록 함.
   - `429` 발생 시 `Retry-After` 헤더를 존중하는 지수 백오프 재시도 적용.
2. **Google Gemini 교정 (`google-genai` SDK)**
   - 반드시 최신 `from google import genai` 사용 (레거시 `google-generativeai` 금지).
   - **타임스탬프 불변 원칙**: 타임코드는 절대 LLM에 맡기지 않고 `[{"id": int, "text": str}]` Pydantic Structured Output만 받아 원본 타임스탬프에 재결합.
   - 배치 단위(50~80개) + 직전 3~5문장 `previous_context` 전달.
   - **부분 실패 폴백**: 배치 재시도 실패나 누락 `id` 발생 시 앱이 죽지 않고 **해당 세그먼트만 원본 텍스트로 유지** + 경고 요약 안내.
3. **실시간 모델 목록 불러오기**:
   - 모델 콤보박스는 `setEditable(True)`로 열어 두고, API 키 옆 **`[모델 불러오기]`** 버튼으로 계정에서 호출 가능한 최신 모델 목록을 비동기 조회(임베딩·이미지·영상·TTS 등 비텍스트 모델 필터링).

---

## 4. 오픈소스 보안 4중 방어 (BYOK 앱 필수)
1. **런타임 저장**: GUI 앱은 API 키를 **macOS Keychain (`keyring`)** 에 저장 (개발/CLI에서만 `.env` 폴백).
2. **`.gitignore`**: `.env`, `.env.*`(`!.env.example` 예외), `*.pem`, `*.key`, `secrets.*`, `settings.json`, `glossary.json`, `cache/`, `presets/`, `dist/`, `*.app`, `*.dmg` 차단.
3. **자동 시크릿 스캐너 (`scripts/check_secrets.py`)**: `gsk_...`, `AIza...` 및 키 대입 패턴을 탐지해 **실제 값은 절대 출력하지 않고** 파일명·줄 번호만 보고하며 차단.
4. **Git 훅 + CI 이중 검사**: `.githooks/pre-commit` (`git config core.hooksPath .githooks`) + `.github/workflows/secret-scan.yml`.

---

## 5. `PySide6` Apple 감성 GUI & 테스트 노하우
- **중앙 테마 모듈 (`ui/theme.py`)**:
  - `DESIGN.md` 컬러 토큰(`#f5f5f7` 캔버스, `#ffffff` 카드, `#0071e3`/`#0066cc` Action Blue, `#1d1d1f` 잉크 텍스트, `#e0e0e0` 헤어라인)을 한곳에서 관리.
  - 버튼 계층은 동적 프로퍼티(`setProperty("variant", "primary" | "accent-dark" | "segment" | "subtle" | "stepper")`)로 분리해 유지보수성을 높임.
- **Qt Fusion `QSpinBox` / `QDoubleSpinBox` 화살표 깨짐 해결**:
  - 기본 화살표 버튼이 둥근 입력창 끝에서 찌그러지므로 **`NoButtons` + QSS 숨김** 처리하고, 공용 `wrap_with_apple_stepper()` 헬퍼로 깔끔한 `−` / `+` 버튼을 붙여 사용.
- **헤드리스 GUI 테스트**:
  - `QT_QPA_PLATFORM=offscreen uv run pytest -v`로 터미널 환경에서 창을 띄우지 않고 위젯·다이얼로그·시그널·테마를 빠르게 검증.
- **Typer CLI + Ruff 팁**:
  - `typer.Option(...)`/`typer.Argument(...)`는 `B008` 린트 경고를 피하기 위해 `Annotated[Type, typer.Option(...)] = default` 패턴 사용.

---

## 6. macOS 앱 아이콘 (`.icns`) 제작 노하우
- **Dock 둥근 사각형(Squircle) 필수**:
  - macOS Dock은 `.icns`를 자동으로 둥글게 자르지 않습니다.
  - `1024×1024` **완전 투명 캔버스** 중앙에 **`824×824`(상하좌우 `100px` 여백)** 영역을 두고 연속 곡률 초타원(`n=5.0`)으로 클리핑해야 기본 앱들과 크기·곡률이 정확히 맞습니다.
  - 외곽에 인위적인 계단식 그림자 링을 그리지 말고, **투명 여백 + 미세 유리 테두리**만 남기면 macOS Dock이 자체 그림자를 자연스럽게 렌더링합니다.
- **`iconutil -c icns`가 실패(`Invalid Iconset.`)할 때의 대안**:
  - `PySide6`의 `QImage`(`Format_RGBA8888`) + `QBuffer`로 각 해상도 PNG 바이트를 만든 뒤 표준 Apple ICNS 컨테이너(`b"icns" + >I total_size` + `icp4/icp5/icp6/ic07/ic08/ic09/ic10/ic11/ic12/ic13/ic14` 청크)를 순수 Python으로 직접 작성.
  - 생성 후 `file icon.icns`와 `sips -g hasAlpha -g pixelWidth -g pixelHeight icon.icns`로 유효성과 투명 알파 채널을 검증.
- **런타임 창 아이콘 + 번들 아이콘 이중 적용**:
  - `.app` 번들 아이콘: `packaging/assets/icon.icns`
  - 런타임 창 아이콘: `src/<pkg>/ui/assets/icon.png` (`_MEIPASS` 번들 경로와 개발 경로 모두 탐색)

---

## 7. Final Cut Pro 연동 (`.moti` → `.fcpxml`) 노하우
- **템플릿 스캔 경로**: `~/Movies/Motion Templates.localized/Titles.localized/` (macOS 권한/미존재 환경 대비 `OSError` 예외 안전 처리 필수).
- **한/영 파라미터 키 동시 대응**: Motion XML은 OS 언어에 따라 `<parameter name="서체">` / `"Face"`, `"크기"` / `"Size"`, `"빨간색"` / `"Red"` 등을 섞어 쓰므로 파라미터 `id`(`83`, `3`, `79`, `14`, `21`, `30`)와 한/영 `name`을 모두 매칭.
- **FPS 유리수 프레임 정렬**: `23.98`(`1001/24000s`), `29.97`(`1001/30000s`), `30`(`100/3000s`), `60`(`100/6000s`) 프레임 경계로 스냅해 싱크 드리프트 방지.
- **원클릭 실행**: `open -b com.apple.FinalCut <file.fcpxml>` (실패 시 `open -R`로 Finder 위치 표시).

---

## 8. `.app` / `.dmg` 패키징 체크리스트
1. `python3 scripts/check_secrets.py --all` 시크릿 검사 통과 확인
2. `uv run --with pyinstaller pyinstaller --clean --noconfirm packaging/<app>.spec` (`target_arch="x86_64"`, 불필요한 대용량 모듈 제외)
3. Ad-hoc 서명 및 검증:
   ```bash
   codesign --force --deep --sign - "dist/App Name.app"
   codesign --verify --deep --strict "dist/App Name.app"
   ```
4. `hdiutil create -volname ... -format UDZO`로 `/Applications` 심볼릭 링크 포함 `.dmg` 생성
5. `README.md`에 Gatekeeper 최초 실행 안내(`xattr -cr "/Applications/App Name.app"`) 명시

---

## 9. 다음 새 앱 시작 시 빠른 체크리스트
- [ ] `GEMINI.md` / `PRD.md` / `TECH_STACK.md` / `ARCHITECTURE.md` / `ROADMAP.md` 초안 작성
- [ ] `pyproject.toml`, `.gitignore`, `.env.example`, `scripts/check_secrets.py`, `.githooks/pre-commit` 복사
- [ ] `src/<pkg>/core/` (순수 로직) ↔ `src/<pkg>/ui/` (`PySide6` + `theme.py` + `worker.py`) 분리
- [ ] `packaging/` 빌드 스펙 + `824×824` Squircle `icon.icns` 생성
- [ ] `QT_QPA_PLATFORM=offscreen uv run pytest -v` · `ruff check` · `check_secrets.py --all` 통과 후 커밋
