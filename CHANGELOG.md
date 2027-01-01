# Changelog

이 프로젝트의 주요 변경 사항을 버전별로 기록합니다.  
형식은 [Keep a Changelog](https://keepachangelog.com/ko/1.1.0/)를 따릅니다.

## [Unreleased]

### Added
- **TinyASR 오프라인 STT 엔진 지원** (`dkaraush/tinyasr`, Apache-2.0)
  - Intel Mac(`x86_64`) 네이티브 라이브러리(`libtinyasr.dylib`, 1.4MB) 내장
  - 한국어 모델 팩(`ko.tzf`, ~36MB) 및 `silero_vad.onnx` 온디맨드 자동 다운로드
  - 인터넷·API 키·토큰 제한 없는 로컬 전사 + SHA-256 캐싱 + 사용자 용어집 컨텍스트 바이어싱
  - 메인 화면 **`STT 엔진`** 선택 드롭다운 및 **`설정 > API & 시스템`** 모델 다운로드·CPU 스레드 설정 추가
- **Gemini 지연·혼잡(503) 빠른 폴백**
  - 요청 타임아웃(기본 `30초`, `설정 > API & 시스템`에서 `10~180초` 조절 가능) 및 SDK 장기 재시도 차단
  - `503 UNAVAILABLE` / `429 RESOURCE_EXHAUSTED` / 타임아웃 시 재시도 없이 즉시 원본 자막으로 폴백
  - 2개 배치 연속 지연/혼잡 시 남은 배치 자동 스킵

### Fixed
- **TinyASR 한국어 글자별 띄어쓰기 현상 수정**: `"join": true` 토큰 플래그를 반영해 어절 단위로 자연스럽게 결합
- **커스텀 `.moti` 템플릿 원본 포맷 유지**: 사용자 타이틀 템플릿 선택 시 `<text-style-def>`로 폰트·크기·색상을 덮어쓰지 않도록 수정 (`기본 Basic Title` 선택 시에만 기본 스타일 출력)
- **결과 생성 시 창 하단 잘림 현상 수정**: 메인 화면 본문을 스크롤 영역(`QScrollArea`)으로 감싸고 하단 유틸리티 바를 고정해 Dock 아래로 넘치지 않도록 개선

### Changed
- `README.md` 클론 저장소 URL을 실제 주소(`zxcndx1/fcp-subtitler`)로 수정
- `ARCHITECTURE.md` 디렉터리 구조 예시 경로 일반화

## [0.1.0] - 2026-12-22

### Added
- Intel Mac(`x86_64`) 경량 하이브리드 자막 생성 데스크톱 앱(`.app` / `.dmg`) 최초 릴리스
- `Groq Whisper` 초고속 STT + SHA-256 로컬 캐시
- `Google Gemini`(`google-genai`) 타임스탬프 불변 JSON 문맥·고유명사·추임새 교정
- 4가지 자막 분할 모드(`표준` / `단어별` / `스마트` / `타임라인`) 및 문자 일괄 지우기
- Final Cut Pro 타이틀 템플릿(`.moti`) 스캔·연동 및 FPS 프레임 정렬 `.fcpxml` 원클릭 열기
- 원본 vs 교정본 비교·인라인 편집기, API 미호출 즉시 재적용, 프리셋 매니저
- macOS Keychain(`keyring`) API 키 암호화 저장 및 시크릿 유출 검사(`check_secrets.py`, pre-commit hook, GitHub Actions)
- Apple 디자인 토큰 기반 UI 테마 및 macOS 스쿼클 앱 아이콘
