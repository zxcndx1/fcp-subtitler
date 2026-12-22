# ROADMAP: 단계별 개발 로드맵 (초안)

> **대전제**: 모든 단계는 **Intel Mac (`macOS x86_64`)** 에서 발열·버벅임 없이 동작하는 **경량 로컬 + 외부 API 하이브리드 macOS 앱**을 완성하고, **Final Cut Pro 저장 타이틀(`.moti`) 선택 및 `.fcpxml` 원클릭 연동**을 핵심 기능으로 제공하여 GitHub에 오픈소스 배포하는 것을 목표로 합니다.

```mermaid
flowchart LR
    P1["Phase 1\n코어 API + FCP 템플릿(.moti/.fcpxml)"] --> P2["Phase 2\n경량 스마트 분할 & macOS GUI 앱"]
    P2 --> P3["Phase 3\n비교 편집기 & 프리셋 고도화"]
    P3 --> P4["Phase 4\nx86_64 패키징 & GitHub 공개"]
```

---

## Phase 1: 코어 하이브리드 엔진 & Final Cut Pro 템플릿(`.moti` → `.fcpxml`) 구축
**목표**: `.mp3` 입력 → Groq STT + Gemini 교정 → 선택한 Final Cut Pro 타이틀 템플릿 스타일이 적용된 `.srt` / `.txt` / `.fcpxml` 출력 파이프라인을 완성합니다.

- [x] `uv` 기반 프로젝트 초기화 (`pyproject.toml`, `.gitignore`, `.env.example`, `LICENSE`)
- [x] `core/models.py` & `core/settings.py`: `SubtitleProfile`(글자 수, 줄 수, 문자 일괄 지우기, 추임새, 분할 모드, FCP 템플릿 경로), `~/Library/Application Support/FCPSubtitler/` 저장소, macOS `Keychain`(`keyring`) 연동
- [x] `core/audio.py`: Intel Mac `ffmpeg`/`ffprobe` 탐색, 영상 FPS 자동 감지, 24MB 초과 `.mp3` 자동 경량화(`16kHz`, `mono`, `64kbps`)
- [x] `core/stt_groq.py`: Groq `whisper-large-v3-turbo` (`verbose_json`: 세그먼트 + 단어 타임스탬프) 및 SHA-256 해시 캐시
- [x] `core/llm_gemini.py`: `google-genai` Structured Output 기반 타임스탬프 불변 JSON 배치 교정 + 추임새/교정 강도/커스텀 지시문/용어집 주입 + 폴백
- [x] **`core/moti_parser.py` & `core/fcpxml_builder.py`**:
  - `~/Movies/Motion Templates.localized/Titles.localized/` 하위 `.moti` 템플릿 자동 스캔
  - 서체·크기·색상(영문/한국어 키)·불투명도·자간·외곽선·그림자 XML 파라미터 추출
  - FPS 유리수 프레임 정렬 `.fcpxml`(`<title lane="1">`) 빌드 및 `com.apple.FinalCut` 실행 유틸
- [x] `core/srt_builder.py`: UTF-8 `.srt`, `*.raw.srt` 백업, `.txt` 대본 출력

---

## Phase 2: 경량 스마트 분할 엔진 & macOS GUI 앱 MVP (`PySide6`)
**목표**: 터미널 없이 앱 창에서 템플릿과 모든 자막 옵션을 커스텀하고 드래그 앤 드롭만으로 자막을 생성해 Final Cut Pro로 바로 엽니다.

- [x] `core/caption_splitter.py`: 문자 일괄 지우기 + 4모드(`표준` / `단어별` / `스마트` / `타임라인`) + 한국어 어미/조사 분리 방지·외톨이 단어 보정 규칙 및 `pytest` 검증
- [x] 메인 윈도우(`main_window.py`):
  - `.mp3`/미디어 드래그 앤 드롭 영역
  - **FPS / 언어 / Final Cut Pro 타이틀 템플릿(`.moti`) 선택 드롭다운** (+ 새로고침)
  - 실시간 진행률·남은 시간 표시, `[취소]` 버튼, 하단 설정 요약 툴팁(`Intel x86_64`, 모델, FPS, 자막 모드, 템플릿 등)
- [x] 고급 도구 창(`tools_dialog.py`): 문자 일괄 지우기(기호 직접 입력/초기화), 4모드 탭, 프리셋(`내추럴`/`숏폼`/`표준`/`영화`/`커스텀`), 상세 슬라이더
- [x] 설정 창(`settings_dialog.py`): 추임새 제거 기본값·단어 편집, 교정 강도, 추가 프롬프트, 용어집 테이블, API 키(Keychain) + `[연결 테스트]`, 모델 선택, `ffmpeg` 상태, 캐시 관리
- [x] 결과 영역: `SRT / TXT / FCPXML 다운로드` 및 **`Final Cut Pro에서 자막 확인하기`** 원클릭 버튼

---

## Phase 3: 비교 편집기 & 프리셋 워크플로우 고도화
**목표**: Final Cut Pro로 넘기기 전 앱 안에서 결과를 빠르게 검수·수정하고 반복 작업 효율을 높입니다.

- [x] **원본 vs 교정본 비교·인라인 편집 테이블 (`subtitle_table.py`)**: 변경 하이라이트, 셀 더블클릭 수정, 개별 원본 되돌리기, 글자 수 초과 경고
- [x] **API 재호출 없는 즉시 재분할/재내보내기**: 분할 모드·글자 수·기호 지우기·FCP 타이틀 템플릿 변경 시 캐시된 결과로 즉시 `.srt`/`.fcpxml` 재생성
- [x] **프리셋 매니저**: 자막 규칙 + 기본 FCP 타이틀 템플릿 조합을 여러 프리셋으로 저장·복제·전환
- [x] 실제 Final Cut Pro 임포트 호환 포맷 검증 (23.98 / 29.97 / 30 / 60fps 유리수 프레임 정합성 및 한국어/영문 `.moti` 템플릿 XML 단위 테스트 통과)

---

## Phase 4: Intel Mac (`x86_64`) 패키징 & GitHub 오픈소스 공개
**목표**: 다른 Intel Mac 사용자도 간편하게 설치·사용할 수 있는 완성된 오픈소스 저장소와 `.dmg`를 공개합니다.

- [x] `packaging/fcp_subtitler.spec` & `build_macos_x86_64.sh` (`target_arch='x86_64'`, `.icns`, `Info.plist`, Ad-hoc 서명, `.dmg`)
- [ ] 클린 환경 단독 실행 검증 (로컬에서 `./packaging/build_macos_x86_64.sh` 실행 후 확인)
- [x] `README.md` 작성 (Intel Mac 최적화 취지, 무료 Groq/Gemini API 키 발급 가이드, Final Cut Pro 타이틀 템플릿 연동 안내, Gatekeeper 최초 실행 안내)
- [ ] (선택 확장) 기존 `.srt`/`.itt`/`.fcpxml` 불러와 Gemini 재교정·템플릿 재적용, 폴더 감시(Watch Folder), 다국어 번역 자막 동시 출력
