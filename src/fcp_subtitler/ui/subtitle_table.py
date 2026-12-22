"""원본(STT) vs 교정본 비교·인라인 편집 테이블 위젯."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from fcp_subtitler.core.models import SubtitleSegment

CHANGED_BG_COLOR = QColor(0, 102, 204, 22)
WARNING_BG_COLOR = QColor(255, 149, 0, 42)
TRANSPARENT_BG = QColor(0, 0, 0, 0)

COL_ID = 0
COL_TIME = 1
COL_RAW = 2
COL_EDITED = 3
COL_LENGTH = 4


def format_ms_display(ms: int) -> str:
    """밀리초 값을 `HH:MM:SS,mmm` 형식 문자열로 변환한다."""
    safe_ms = max(0, int(ms))
    hours, rem = divmod(safe_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def _max_line_length(text: str, count_spaces: bool) -> int:
    lines = text.splitlines() or [""]
    if count_spaces:
        return max(len(line) for line in lines)
    return max(len(line.replace(" ", "")) for line in lines)


class SubtitleCompareTable(QWidget):
    """원본 STT와 교정본을 나란히 비교하고 교정본을 인라인 수정할 수 있는 테이블."""

    segments_edited = Signal(list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._segments: list[SubtitleSegment] = []
        self._max_chars_per_line = 20
        self._count_spaces = True
        self._updating = False
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        toolbar = QHBoxLayout()
        self.summary_label = QLabel("총 0개 | 교정됨 0개 | 글자 수 초과 0개")
        self.summary_label.setObjectName("MutedLabel")
        self.revert_btn = QPushButton("선택 행 원본으로 되돌리기")
        self.revert_btn.clicked.connect(self.revert_selected_rows)
        toolbar.addWidget(self.summary_label, 1)
        toolbar.addWidget(self.revert_btn)
        layout.addLayout(toolbar)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["#", "타임코드", "원본 (STT)", "교정본 (더블클릭 편집)", "글자 수"]
        )
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(COL_ID, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(COL_TIME, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(COL_RAW, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(COL_EDITED, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(COL_LENGTH, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(True)
        self.table.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self.table, 1)

    def _apply_row_style(self, row: int) -> tuple[bool, bool]:
        """단일 행의 변경 하이라이트와 글자 수 초과 경고를 갱신하고 `(is_changed, is_over)`를 반환한다."""
        seg = self._segments[row]
        raw_text = seg.raw_text if seg.raw_text is not None else seg.text
        is_changed = raw_text.strip() != seg.text.strip()
        max_len = _max_line_length(seg.text, self._count_spaces)
        is_over = max_len > self._max_chars_per_line

        edited_item = self.table.item(row, COL_EDITED)
        if edited_item is not None:
            edited_item.setBackground(CHANGED_BG_COLOR if is_changed else TRANSPARENT_BG)

        len_item = self.table.item(row, COL_LENGTH)
        if len_item is not None:
            len_item.setText(f"⚠ {max_len}자" if is_over else f"{max_len}자")
            len_item.setBackground(WARNING_BG_COLOR if is_over else TRANSPARENT_BG)

        return is_changed, is_over

    def _update_summary(self) -> None:
        changed = 0
        over = 0
        for row in range(len(self._segments)):
            c, o = self._apply_row_style(row)
            if c:
                changed += 1
            if o:
                over += 1
        self.summary_label.setText(
            f"총 {len(self._segments)}개 | 교정됨 {changed}개 | 글자 수 초과 {over}개"
        )

    def set_segments(
        self,
        segments: list[SubtitleSegment],
        max_chars_per_line: int,
        count_spaces: bool = True,
    ) -> None:
        """테이블에 자막 목록을 표시하고 변경·경고 상태를 계산한다."""
        self._segments = [seg.model_copy(deep=True) for seg in segments]
        self._max_chars_per_line = max(1, int(max_chars_per_line))
        self._count_spaces = count_spaces

        self._updating = True
        try:
            self.table.setRowCount(len(self._segments))
            for row, seg in enumerate(self._segments):
                id_item = QTableWidgetItem(str(seg.id))
                id_item.setFlags(id_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                id_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

                time_item = QTableWidgetItem(
                    f"{format_ms_display(seg.start_ms)}\n→ {format_ms_display(seg.end_ms)}"
                )
                time_item.setFlags(time_item.flags() & ~Qt.ItemFlag.ItemIsEditable)

                raw_text = seg.raw_text if seg.raw_text is not None else seg.text
                raw_item = QTableWidgetItem(raw_text)
                raw_item.setFlags(raw_item.flags() & ~Qt.ItemFlag.ItemIsEditable)

                edited_item = QTableWidgetItem(seg.text)

                len_item = QTableWidgetItem("")
                len_item.setFlags(len_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                len_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

                self.table.setItem(row, COL_ID, id_item)
                self.table.setItem(row, COL_TIME, time_item)
                self.table.setItem(row, COL_RAW, raw_item)
                self.table.setItem(row, COL_EDITED, edited_item)
                self.table.setItem(row, COL_LENGTH, len_item)

            self._update_summary()
            self.table.resizeRowsToContents()
        finally:
            self._updating = False

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._updating or item.column() != COL_EDITED:
            return
        row = item.row()
        if not (0 <= row < len(self._segments)):
            return
        self._updating = True
        try:
            new_text = item.text()
            self._segments[row] = self._segments[row].model_copy(update={"text": new_text})
            self._update_summary()
            self.table.resizeRowToContents(row)
        finally:
            self._updating = False
        self.segments_edited.emit(self.get_segments())

    def revert_selected_rows(self) -> int:
        """선택한 행들의 교정본을 원본 STT 텍스트로 되돌리고 되돌린 행 수를 반환한다."""
        selected_rows = sorted({idx.row() for idx in self.table.selectedIndexes()})
        if not selected_rows:
            return 0
        reverted = 0
        self._updating = True
        try:
            for row in selected_rows:
                if not (0 <= row < len(self._segments)):
                    continue
                seg = self._segments[row]
                raw_text = seg.raw_text if seg.raw_text is not None else seg.text
                if seg.text != raw_text:
                    self._segments[row] = seg.model_copy(update={"text": raw_text})
                    item = self.table.item(row, COL_EDITED)
                    if item is not None:
                        item.setText(raw_text)
                    reverted += 1
            if reverted:
                self._update_summary()
                self.table.resizeRowsToContents()
        finally:
            self._updating = False
        if reverted:
            self.segments_edited.emit(self.get_segments())
        return reverted

    def get_segments(self) -> list[SubtitleSegment]:
        """현재 편집 상태가 반영된 세그먼트 목록의 복사본을 반환한다."""
        return [seg.model_copy(deep=True) for seg in self._segments]
