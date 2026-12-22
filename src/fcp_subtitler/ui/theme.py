"""Apple `DESIGN.md` 디자인 토큰 기반 중앙 PySide6 스타일시트(QSS) 모듈."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QDoubleSpinBox,
    QHBoxLayout,
    QPushButton,
    QSpinBox,
    QWidget,
)

# DESIGN.md (getdesign.md/apple/design-md) 핵심 컬러 토큰
APPLE_TOKENS: dict[str, str] = {
    "primary": "#0066cc",
    "primary_focus": "#0071e3",
    "ink": "#1d1d1f",
    "ink_muted_80": "#333333",
    "ink_muted_48": "#7a7a7a",
    "canvas": "#ffffff",
    "canvas_parchment": "#f5f5f7",
    "surface_pearl": "#fafafc",
    "hairline": "#e0e0e0",
    "divider_soft": "#f0f0f0",
    "chip": "#d2d2d7",
    "hover_blue_tint": "#e8f1fb",
    "drop_hover_bg": "#f2f7fd",
}


def _resolve_chevron_path() -> str:
    """개발 환경 및 PyInstaller 번들 환경에서 드롭다운 화살표 SVG 경로를 반환한다."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "fcp_subtitler" / "ui" / "assets" / "chevron_down.svg")
    candidates.append(Path(__file__).resolve().parent / "assets" / "chevron_down.svg")
    for path in candidates:
        if path.is_file():
            return path.as_posix()
    return ""


def build_apple_stylesheet() -> str:
    """`APPLE_TOKENS`를 반영한 Apple 감성 미니멀 라이트 테마 QSS를 반환한다."""
    t = APPLE_TOKENS
    chevron_path = _resolve_chevron_path()
    down_arrow_rule = (
        f"image: url('{chevron_path}');\n        width: 12px;\n        height: 12px;"
        if chevron_path
        else ""
    )
    return f"""
    /* 전역 기본 타이포그래피 및 캔버스 */
    QWidget {{
        font-family: "SF Pro Text", "SF Pro Display", "Apple SD Gothic Neo", -apple-system, sans-serif;
        font-size: 13px;
        color: {t['ink']};
    }}

    QMainWindow, QDialog {{
        background-color: {t['canvas_parchment']};
    }}

    /* 타이포그래피 계층 */
    QLabel#AppTitle {{
        font-family: "SF Pro Display", "Apple SD Gothic Neo", sans-serif;
        font-size: 22px;
        font-weight: 700;
        color: {t['ink']};
        padding-bottom: 2px;
    }}

    QLabel#AppSubtitle {{
        font-size: 13px;
        color: {t['ink_muted_48']};
    }}

    QLabel#MutedLabel {{
        font-size: 12px;
        color: {t['ink_muted_48']};
    }}

    QLabel#InfoBadge {{
        background-color: {t['canvas']};
        border: 1px solid {t['chip']};
        border-radius: 13px;
        color: {t['ink_muted_80']};
        font-size: 13px;
        font-weight: 600;
        min-width: 26px;
        max-width: 26px;
        min-height: 26px;
        max-height: 26px;
        qproperty-alignment: AlignCenter;
    }}

    QLabel#InfoBadge:hover {{
        border-color: {t['primary_focus']};
        color: {t['primary']};
    }}

    /* 드롭존 카드 */
    QFrame#DropZone {{
        background-color: {t['canvas']};
        border: 1.5px dashed {t['chip']};
        border-radius: 16px;
    }}

    QFrame#DropZone[hover="true"] {{
        background-color: {t['drop_hover_bg']};
        border: 1.5px dashed {t['primary_focus']};
    }}

    /* 순백 카드 그룹박스 */
    QGroupBox {{
        background-color: {t['canvas']};
        border: 1px solid {t['hairline']};
        border-radius: 14px;
        margin-top: 14px;
        padding: 18px 16px 14px 16px;
        font-weight: 600;
        color: {t['ink']};
    }}

    QGroupBox::title {{
        subcontrol-origin: margin;
        subcontrol-position: top left;
        left: 14px;
        top: 2px;
        padding: 0 6px;
        color: {t['ink_muted_80']};
        font-size: 12px;
        font-weight: 600;
        background-color: {t['canvas_parchment']};
        border-radius: 4px;
    }}

    /* 버튼 계층 */
    QPushButton {{
        background-color: {t['canvas']};
        border: 1px solid {t['chip']};
        border-radius: 9px;
        color: {t['ink']};
        padding: 6px 14px;
        font-weight: 500;
    }}

    QPushButton:hover {{
        background-color: {t['canvas_parchment']};
        border-color: #b8b8bf;
    }}

    QPushButton:pressed {{
        background-color: {t['divider_soft']};
    }}

    QPushButton:disabled {{
        background-color: {t['divider_soft']};
        border-color: {t['hairline']};
        color: {t['ink_muted_48']};
    }}

    /* 주요 Action Blue Pill 버튼 */
    QPushButton[variant="primary"] {{
        background-color: {t['primary_focus']};
        border: none;
        border-radius: 18px;
        color: {t['canvas']};
        font-size: 14px;
        font-weight: 600;
        padding: 8px 22px;
    }}

    QPushButton[variant="primary"]:hover {{
        background-color: {t['primary']};
    }}

    QPushButton[variant="primary"]:disabled {{
        background-color: {t['chip']};
        color: {t['canvas']};
    }}

    /* 다크 잉크 강조 버튼 (Final Cut Pro 열기) */
    QPushButton[variant="accent-dark"] {{
        background-color: {t['ink']};
        border: none;
        border-radius: 17px;
        color: {t['canvas']};
        font-size: 13px;
        font-weight: 600;
        padding: 8px 20px;
    }}

    QPushButton[variant="accent-dark"]:hover {{
        background-color: {t['ink_muted_80']};
    }}

    QPushButton[variant="accent-dark"]:disabled {{
        background-color: {t['chip']};
        color: {t['canvas']};
    }}

    /* 세그먼트 버튼 (고급 도구 4모드) */
    QPushButton[variant="segment"] {{
        background-color: {t['canvas_parchment']};
        border: 1px solid {t['hairline']};
        border-radius: 9px;
        color: {t['ink_muted_80']};
        font-weight: 500;
        padding: 6px 12px;
    }}

    QPushButton[variant="segment"]:hover {{
        background-color: {t['divider_soft']};
    }}

    QPushButton[variant="segment"]:checked {{
        background-color: {t['ink']};
        border-color: {t['ink']};
        color: {t['canvas']};
        font-weight: 600;
    }}

    /* 보조 텍스트형 버튼 */
    QPushButton[variant="subtle"] {{
        background-color: transparent;
        border: none;
        border-radius: 8px;
        color: {t['primary']};
        font-weight: 500;
        padding: 6px 12px;
    }}

    QPushButton[variant="subtle"]:hover {{
        background-color: {t['hover_blue_tint']};
    }}

    /* 입력 컨트롤 */
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit {{
        background-color: {t['canvas']};
        border: 1px solid {t['chip']};
        border-radius: 8px;
        padding: 5px 10px;
        color: {t['ink']};
        selection-background-color: {t['primary_focus']};
        selection-color: {t['canvas']};
    }}

    QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {{
        border: 1.5px solid {t['primary_focus']};
    }}

    QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
        background-color: {t['canvas_parchment']};
        color: {t['ink_muted_48']};
    }}

    QComboBox {{
        padding-right: 26px;
    }}

    QComboBox::drop-down {{
        subcontrol-origin: padding;
        subcontrol-position: top right;
        border: none;
        width: 24px;
    }}

    QComboBox::down-arrow {{
        {down_arrow_rule}
    }}

    /* 기본 SpinBox 화살표 제거 (커스텀 Apple Stepper 버튼 사용) */
    QSpinBox, QDoubleSpinBox {{
        min-height: 20px;
        padding: 4px 10px;
    }}

    QSpinBox::up-button, QSpinBox::down-button,
    QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
        width: 0px;
        height: 0px;
        border: none;
    }}

    /* Apple 감성 − / + Stepper 버튼 */
    QPushButton[variant="stepper"] {{
        background-color: {t['canvas_parchment']};
        border: 1px solid {t['chip']};
        border-radius: 8px;
        color: {t['ink']};
        font-size: 15px;
        font-weight: 600;
        padding: 0px;
        min-width: 28px;
        max-width: 28px;
        min-height: 28px;
        max-height: 28px;
    }}

    QPushButton[variant="stepper"]:hover {{
        background-color: #e8e8ed;
        border-color: #b8b8bf;
    }}

    QPushButton[variant="stepper"]:pressed {{
        background-color: {t['chip']};
    }}

    QPushButton[variant="stepper"]:disabled {{
        background-color: {t['divider_soft']};
        border-color: {t['hairline']};
        color: {t['ink_muted_48']};
    }}

    /* 체크박스 */
    QCheckBox {{
        spacing: 8px;
        color: {t['ink']};
    }}

    /* 프로그레스 바 */
    QProgressBar {{
        background-color: {t['hairline']};
        border: none;
        border-radius: 3px;
        min-height: 6px;
        max-height: 6px;
    }}

    QProgressBar::chunk {{
        background-color: {t['primary_focus']};
        border-radius: 3px;
    }}

    /* 슬라이더 */
    QSlider::groove:horizontal {{
        height: 4px;
        background-color: {t['hairline']};
        border-radius: 2px;
    }}

    QSlider::sub-page:horizontal {{
        background-color: {t['primary_focus']};
        border-radius: 2px;
    }}

    QSlider::handle:horizontal {{
        background-color: {t['canvas']};
        border: 1px solid {t['chip']};
        width: 16px;
        height: 16px;
        margin: -6px 0;
        border-radius: 8px;
    }}

    QSlider::handle:horizontal:hover {{
        border-color: {t['primary_focus']};
    }}

    /* 테이블 */
    QTableWidget {{
        background-color: {t['canvas']};
        alternate-background-color: {t['surface_pearl']};
        border: 1px solid {t['hairline']};
        border-radius: 10px;
        gridline-color: {t['divider_soft']};
        selection-background-color: {t['hover_blue_tint']};
        selection-color: {t['ink']};
    }}

    QHeaderView::section {{
        background-color: {t['canvas_parchment']};
        color: {t['ink_muted_48']};
        border: none;
        border-bottom: 1px solid {t['hairline']};
        padding: 7px 8px;
        font-size: 12px;
        font-weight: 600;
    }}

    /* 탭 위젯 */
    QTabWidget::pane {{
        background-color: {t['canvas']};
        border: 1px solid {t['hairline']};
        border-radius: 12px;
        padding: 10px;
        top: -1px;
    }}

    QTabBar::tab {{
        background-color: transparent;
        color: {t['ink_muted_48']};
        padding: 8px 16px;
        margin-right: 4px;
        border-bottom: 2px solid transparent;
        font-weight: 500;
    }}

    QTabBar::tab:selected {{
        color: {t['ink']};
        border-bottom: 2px solid {t['primary_focus']};
        font-weight: 600;
    }}

    QTabBar::tab:hover:!selected {{
        color: {t['ink']};
    }}

    /* 툴팁 */
    QToolTip {{
        background-color: {t['ink']};
        color: {t['canvas']};
        border: none;
        border-radius: 8px;
        padding: 8px 10px;
        font-size: 12px;
    }}
    """


def apply_apple_theme(app: QApplication) -> None:
    """`QApplication`에 Apple 감성 스타일시트를 적용한다."""
    app.setStyleSheet(build_apple_stylesheet())


def wrap_with_apple_stepper(
    spin: QSpinBox | QDoubleSpinBox,
    *,
    min_input_width: int = 72,
) -> QWidget:
    """`QSpinBox`/`QDoubleSpinBox` 기본 화살표를 숨기고 깔끔한 `−` / `+` 스텝퍼 버튼을 결합한다."""
    spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
    spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
    spin.setMinimumWidth(min_input_width)

    container = QWidget()
    layout = QHBoxLayout(container)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(6)

    minus_btn = QPushButton("−")
    minus_btn.setProperty("variant", "stepper")
    minus_btn.setAutoRepeat(True)
    minus_btn.setAutoRepeatDelay(350)
    minus_btn.setAutoRepeatInterval(80)
    minus_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    minus_btn.clicked.connect(spin.stepDown)

    plus_btn = QPushButton("+")
    plus_btn.setProperty("variant", "stepper")
    plus_btn.setAutoRepeat(True)
    plus_btn.setAutoRepeatDelay(350)
    plus_btn.setAutoRepeatInterval(80)
    plus_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    plus_btn.clicked.connect(spin.stepUp)

    layout.addWidget(spin)
    layout.addWidget(minus_btn)
    layout.addWidget(plus_btn)
    layout.addStretch(1)
    return container
