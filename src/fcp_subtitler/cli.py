"""FCPSubtitler 경량 CLI 진입점 (`typer` + `rich`)."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from fcp_subtitler.core.fcpxml_builder import open_in_final_cut_pro
from fcp_subtitler.core.moti_parser import DEFAULT_MOTION_TITLES_DIR, scan_motion_templates
from fcp_subtitler.core.pipeline import run_pipeline
from fcp_subtitler.core.settings import SettingsStore

app = typer.Typer(
    name="fcp-subtitler",
    help="Intel Mac용 경량 로컬 + 외부 API 하이브리드 Final Cut Pro AI 자막 생성기",
    no_args_is_help=True,
)
console = Console()


@app.command("templates")
def list_templates(
    titles_dir: Annotated[
        Path | None,
        typer.Option(
            "--dir",
            help="스캔할 Motion Titles.localized 디렉터리 경로 (미지정 시 macOS 기본 경로)",
        ),
    ] = None,
) -> None:
    """로컬 Final Cut Pro 타이틀 템플릿(.moti) 목록을 출력합니다."""
    root = titles_dir or DEFAULT_MOTION_TITLES_DIR
    templates = scan_motion_templates(root)
    if not templates:
        console.print(f"[yellow]감지된 .moti 템플릿이 없습니다.[/yellow] (경로: {root})")
        return

    table = Table(title=f"Final Cut Pro 타이틀 템플릿 ({len(templates)}개)")
    table.add_column("카테고리", style="cyan")
    table.add_column("템플릿명", style="green")
    table.add_column("경로", style="dim")
    for tpl in templates:
        table.add_row(tpl.category, tpl.name, tpl.path)
    console.print(table)


@app.command("run")
def run_command(
    audio_path: Annotated[
        Path,
        typer.Argument(exists=True, dir_okay=False, help="입력 오디오/비디오 파일 (.mp3 등)"),
    ],
    output_dir: Annotated[
        Path | None,
        typer.Option("--out-dir", "-o", help="출력 디렉터리 (기본: 입력 파일 폴더)"),
    ] = None,
    fps: Annotated[
        str | None,
        typer.Option("--fps", help="프로젝트 FPS (23.98, 24, 25, 29.97, 30, 50, 59.94, 60)"),
    ] = None,
    language: Annotated[
        str | None,
        typer.Option("--lang", "-l", help="음성 언어 코드 (예: ko, en, auto)"),
    ] = None,
    template: Annotated[
        str | None,
        typer.Option("--template", "-t", help="FCP 타이틀 템플릿 이름 또는 .moti 경로"),
    ] = None,
    raw_only: Annotated[
        bool,
        typer.Option("--raw-only", help="Gemini 교정을 생략하고 원본 STT 결과만 생성"),
    ] = False,
    no_cache: Annotated[
        bool,
        typer.Option("--no-cache", help="로컬 STT 캐시 무시"),
    ] = False,
    open_fcp: Annotated[
        bool,
        typer.Option("--open-fcp", help="완료 후 생성된 .fcpxml을 Final Cut Pro에서 열기"),
    ] = False,
) -> None:
    """오디오/비디오 파일에서 `.srt`, `.txt`, `.fcpxml` 자막을 생성합니다."""
    store = SettingsStore()
    profile = store.load_profile()

    updates: dict[str, object] = {}
    if fps:
        updates["fps"] = fps
    if language:
        updates["language"] = language
    if template:
        updates["selected_template_path"] = template
    if no_cache:
        updates["use_cache"] = False
    if updates:
        profile = profile.model_copy(update=updates)

    def on_progress(pct: int, msg: str) -> None:
        console.print(f"[cyan][{pct:3d}%][/cyan] {msg}")

    result = run_pipeline(
        input_path=audio_path,
        profile=profile,
        output_dir=output_dir,
        raw_only=raw_only,
        settings_store=store,
        progress_cb=on_progress,
    )

    console.print("\n[bold green]자막 생성이 완료되었습니다.[/bold green]")
    if result.srt_path:
        console.print(f"  • SRT:    {result.srt_path}")
    if result.raw_srt_path:
        console.print(f"  • RAW:    {result.raw_srt_path}")
    if result.txt_path:
        console.print(f"  • TXT:    {result.txt_path}")
    if result.fcpxml_path:
        console.print(f"  • FCPXML: {result.fcpxml_path}")

    for warn in result.warnings:
        console.print(f"[yellow]경고:[/yellow] {warn}")

    if open_fcp and result.fcpxml_path:
        opened = open_in_final_cut_pro(result.fcpxml_path)
        if not opened:
            console.print("[yellow]Final Cut Pro를 자동으로 열지 못해 Finder에서 위치를 표시했습니다.[/yellow]")
