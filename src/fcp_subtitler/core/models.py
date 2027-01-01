"""코어 데이터 모델 및 설정 스키마 (Pydantic v2)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

ProofreadLevel = Literal["minimal", "standard", "polish"]
SplitMode = Literal["standard", "word", "smart", "timeline"]
SttEngine = Literal["groq", "tinyasr"]
ColorRGBA = tuple[float, float, float, float]


class WordToken(BaseModel):
    """Whisper 단어 단위 타임스탬프 토큰."""

    text: str
    start_ms: int
    end_ms: int


class SubtitleSegment(BaseModel):
    """단일 자막 세그먼트 (밀리초 단위 불변 타임스탬프)."""

    id: int
    start_ms: int
    end_ms: int
    text: str
    raw_text: str | None = None
    words: list[WordToken] = Field(default_factory=list)


class ProofreadItem(BaseModel):
    """Gemini Structured Output 개별 교정 항목."""

    id: int
    text: str


class ProofreadBatchResponse(BaseModel):
    """Gemini Structured Output 배치 교정 응답 스키마."""

    items: list[ProofreadItem]


class GlossaryEntry(BaseModel):
    """사용자 정의 고유명사·전문용어 교정 사전 항목."""

    source: str = ""
    target: str
    note: str = ""


class MotiTemplateInfo(BaseModel):
    """Final Cut Pro Motion 타이틀 템플릿(.moti) 메타데이터."""

    name: str
    category: str
    path: str
    fcp_uid: str


class MotiStyle(BaseModel):
    """`.moti` XML에서 파싱한 타이틀 스타일 속성."""

    font_name: str = "Apple SD Gothic Neo"
    font_size: float = 48.0
    tracking: float = 0.0
    face_color: ColorRGBA = (1.0, 1.0, 1.0, 1.0)
    outline_enabled: bool = False
    outline_width: float = 0.0
    outline_color: ColorRGBA = (0.0, 0.0, 0.0, 1.0)
    shadow_enabled: bool = False
    shadow_distance: float = 0.0
    shadow_angle: float = 0.0
    shadow_color: ColorRGBA = (0.0, 0.0, 0.0, 0.75)


class SubtitleProfile(BaseModel):
    """앱 UI와 코어 파이프라인 전체가 공유하는 사용자 커스텀 자막 설정 모델."""

    preset_name: str = "표준 (Standard)"

    # 프로젝트 & FCP 타이틀 템플릿
    fps: str = "30"
    language: str = "ko"
    selected_template_path: str = ""

    # 문자 일괄 지우기
    remove_symbols: bool = True
    symbols_to_remove: str = ', . - "'

    # AI 교정 (Gemini)
    remove_fillers: bool = True
    filler_words: list[str] = Field(default_factory=lambda: ["음", "어", "그", "아", "이제"])
    proofread_level: ProofreadLevel = "standard"
    custom_instruction: str = ""

    # 자막 콘트롤 & 분할 모드 (로컬 경량 엔진)
    split_mode: SplitMode = "smart"
    max_chars_per_line: int = 20
    min_chars_per_line: int = 2
    count_spaces: bool = True
    max_lines: Literal[1, 2] = 2
    max_duration_ms: int = 5000
    split_flex: int = 5
    timeline_interval_ms: int = 3000

    # 싱크 및 출력 옵션
    min_duration_ms: int = 700
    min_gap_ms: int = 40
    global_offset_ms: int = 0
    save_raw_srt: bool = True
    save_txt: bool = True
    save_fcpxml: bool = True

    # API 모델 및 시스템 옵션
    stt_engine: SttEngine = "groq"
    groq_model: str = "whisper-large-v3-turbo"
    gemini_model: str = "gemini-3.8-flash"
    gemini_timeout_sec: int = 30
    tinyasr_threads: int = 4
    tinyasr_beam: int = 4
    batch_size: int = 60
    ffmpeg_path: str = ""
    use_cache: bool = True


class PipelineResult(BaseModel):
    """전체 자막 생성 파이프라인 실행 결과."""

    raw_segments: list[SubtitleSegment] = Field(default_factory=list)
    corrected_segments: list[SubtitleSegment] = Field(default_factory=list)
    segments: list[SubtitleSegment] = Field(default_factory=list)
    srt_path: Path | None = None
    raw_srt_path: Path | None = None
    txt_path: Path | None = None
    fcpxml_path: Path | None = None
    detected_fps: str | None = None
    from_cache: bool = False
    warnings: list[str] = Field(default_factory=list)
