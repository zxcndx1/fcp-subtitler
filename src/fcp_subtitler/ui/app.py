"""PySide6 macOS GUI 앱 진입점."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from fcp_subtitler.ui.main_window import MainWindow
from fcp_subtitler.ui.theme import apply_apple_theme


def _resolve_app_icon_path() -> Path | None:
    """개발 환경 및 PyInstaller 번들 환경에서 앱 아이콘 PNG 경로를 찾는다."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "fcp_subtitler" / "ui" / "assets" / "icon.png")
    candidates.append(Path(__file__).resolve().parent / "assets" / "icon.png")
    for path in candidates:
        if path.is_file():
            return path
    return None


def main() -> int:
    """`fcp-subtitler-gui` 실행 함수."""
    app = QApplication(sys.argv)
    app.setApplicationName("FCP Subtitler")
    app.setOrganizationName("FCPSubtitler")
    app.setStyle("Fusion")
    apply_apple_theme(app)

    icon_path = _resolve_app_icon_path()
    if icon_path is not None:
        app.setWindowIcon(QIcon(str(icon_path)))

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
