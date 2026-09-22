"""
High-performance sequence-alignment widget for the Variant Databank page.

The alignment is a grid of variant rows × sequence-position columns. Every cell
shows a one-letter residue coloured by a configurable scheme (see
:mod:`primut.gui.alignment_colors`).

Performance (inspired by PyMol-style MSA viewers):

- The coloured grid is rendered **once** into a :class:`QPixmap` cache whenever
  the alignment or the colour scheme changes. :meth:`paintEvent` simply blits
  that cache, so scrolling and redraws are a single blit rather than tens of
  thousands of draw calls.
- Column **selection** only draws a light overlay (a semi-transparent fade over
  the unselected columns and a highlight ring over the selected ones) on top of
  the cached grid, so toggling a selection is cheap even for large alignments.

The one-letter code is always drawn on the cell, so no information is conveyed
by colour alone.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import QWidget

if TYPE_CHECKING:
    from primut.gui.alignment_colors import AlignmentColorScheme
    from primut.gui.theme import ColorPalette


class AlignmentView(QWidget):
    """Render an aligned set of variant sequences as a coloured, selectable grid."""

    def __init__(self, parent: QWidget | None = None) -> None:
        """
        Create an empty alignment view.

        :param parent: the parent widget.
        """
        super().__init__(parent)
        self._rows: list[tuple[str, str]] = []  # (label, sequence)
        self._scheme: AlignmentColorScheme | None = None
        self._palette: ColorPalette | None = None
        self._selected: set[int] = set()  # selected column indices (0-based)
        self._distinct: list[int] = []  # distinct residue count per column
        self._grid_pixmap: QPixmap | None = None  # cached coloured grid
        self._col_width: int = 18
        self._row_height: int = 20
        self._label_width: int = 140
        self._header_height: int = 18
        self._set_font_sizes()

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------

    def set_alignment(self, rows: list[tuple[str, str]], scheme: AlignmentColorScheme, palette: ColorPalette) -> None:
        """
        Load the aligned rows and invalidate the grid cache.

        :param rows: ``(label, sequence)`` pairs, one per aligned variant.
        :param scheme: the alignment colour scheme.
        :param palette: the active colour palette (background, foreground, …).
        """
        self._rows = list(rows)
        self._scheme = scheme
        self._palette = palette
        self._selected.clear()
        self._distinct = self._compute_distinct()
        self._grid_pixmap = None
        self.updateGeometry()
        self.update()

    def set_scheme(self, scheme: AlignmentColorScheme) -> None:
        """
        Change the colour scheme and re-render the cached grid.

        :param scheme: the new alignment colour scheme.
        """
        if scheme == self._scheme:
            return
        self._scheme = scheme
        self._grid_pixmap = None
        self.update()

    def set_palette(self, palette: ColorPalette) -> None:
        """
        Update the palette (e.g. after a colour-scheme change) and re-render.

        :param palette: the active colour palette.
        """
        if palette == self._palette:
            return
        self._palette = palette
        self._grid_pixmap = None
        self.update()

    def clear_selection(self) -> None:
        """Clear the column selection (return to the fully coloured view)."""
        if self._selected:
            self._selected.clear()
            self.update()

    def selected_positions(self) -> set[int]:
        """Return the set of selected column indices (0-based positions)."""
        return set(self._selected)

    def has_selection(self) -> bool:
        """Return ``True`` if any column is selected."""
        return bool(self._selected)

    def num_columns(self) -> int:
        """Return the number of aligned positions (columns)."""
        return max((len(seq) for _label, seq in self._rows), default=0)

    def num_rows(self) -> int:
        """Return the number of aligned variants (rows)."""
        return len(self._rows)

    def _compute_distinct(self) -> list[int]:
        """Precompute the number of distinct residues in each column."""
        ncols = self.num_columns()
        distinct: list[int] = []
        for col in range(ncols):
            residues = set()
            for _label, seq in self._rows:
                if col < len(seq):
                    residues.add(seq[col])
            distinct.append(len(residues))
        return distinct

    def _set_font_sizes(self) -> None:
        """Scale the base geometry to the current DPI factor."""
        from primut.gui.theme import scale_factor

        s = scale_factor()
        self._col_width = round(18 * s)
        self._row_height = round(20 * s)
        self._label_width = round(140 * s)
        self._header_height = round(18 * s)

    # ------------------------------------------------------------------
    # Geometry
    # ------------------------------------------------------------------

    def _grid_width(self) -> int:
        """Total width of the grid (label column + all position columns)."""
        return self._label_width + self.num_columns() * self._col_width

    def _grid_height(self) -> int:
        """Total height of the grid (header + all variant rows)."""
        return self._header_height + len(self._rows) * self._row_height

    def sizeHint(self) -> QSize:
        """Report the full grid size so a scroll area can scroll both ways."""
        return QSize(max(1, self._grid_width()), max(1, self._grid_height()))

    def minimumSizeHint(self) -> QSize:
        """Report a modest minimum so the widget is usable in narrow layouts."""
        return QSize(round(200 * 1.0), round(120 * 1.0))

    def _cell_rect(self, row: int, col: int) -> QRect:
        """Return the rectangle of the cell at ``(row, col)`` (1px gap)."""
        x = self._label_width + col * self._col_width
        y = self._header_height + row * self._row_height
        return QRect(x, y, max(1, self._col_width - 1), max(1, self._row_height - 1))

    def _column_at(self, pos_x: float) -> int:
        """
        Return the 0-based column index under an x coordinate, or ``-1``.

        :param pos_x: the x coordinate in widget-local pixels.
        """
        x = int(pos_x)
        if x < self._label_width:
            return -1
        col = (x - self._label_width) // self._col_width
        return col if 0 <= col < self.num_columns() else -1

    # ------------------------------------------------------------------
    # Grid rendering (cached)
    # ------------------------------------------------------------------

    def _render_grid(self) -> None:
        """Render the coloured grid into the pixmap cache (once per change)."""
        from primut.gui.alignment_colors import alignment_text_color, get_alignment_color

        width = max(1, self._grid_width())
        height = max(1, self._grid_height())
        pixmap = QPixmap(width, height)
        pixmap.fill(QColor(self._palette.bg if self._palette else "#1e293b"))
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        header_font = QFont()
        header_font.setPointSize(max(7, round(8 * (self._row_height / 20.0))))
        cell_font = QFont()
        cell_font.setPointSize(max(8, round(9 * (self._row_height / 20.0))))
        cell_font.setBold(True)
        label_font = QFont()
        label_font.setPointSize(max(8, round(9 * (self._row_height / 20.0))))

        # Position header (a number every tenth column, 1-based).
        fg_secondary = self._palette.fg_secondary if self._palette else "#94a3b8"
        painter.setFont(header_font)
        for col in range(self.num_columns()):
            if (col + 1) % 10 == 0:
                x = self._label_width + col * self._col_width
                painter.setPen(QColor(fg_secondary))
                painter.drawText(
                    QRect(x, 0, self._col_width, self._header_height),
                    Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom,
                    str(col + 1),
                )

        total = len(self._rows)
        for row, (label, seq) in enumerate(self._rows):
            y = self._header_height + row * self._row_height
            # Row label (left column).
            painter.setFont(label_font)
            painter.setPen(QColor(self._palette.fg if self._palette else "#f1f5f9"))
            painter.drawText(
                QRect(0, y, self._label_width - 4, self._row_height),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                label,
            )
            # Cells.
            painter.setFont(cell_font)
            for col in range(len(seq)):
                residue = seq[col]
                distinct = self._distinct[col] if col < len(self._distinct) else 1
                scheme = self._scheme
                if scheme is None:
                    color = "#888888"
                    text = "#ffffff"
                else:
                    color = get_alignment_color(residue, scheme, distinct=distinct, total=total)
                    text = alignment_text_color(residue, scheme, distinct=distinct, total=total)
                rect = self._cell_rect(row, col)
                painter.fillRect(rect, QColor(color))
                painter.setPen(QColor(text))
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, residue)

        painter.end()
        self._grid_pixmap = pixmap

    # ------------------------------------------------------------------
    # Painting
    # ------------------------------------------------------------------

    def paintEvent(self, event: Any) -> None:
        """Blit the cached grid, then draw the selection fade + highlight."""
        painter = QPainter(self)
        if not self._rows or self._scheme is None:
            painter.setPen(QColor(150, 150, 150))
            font = QFont()
            font.setPointSize(max(9, round(10 * 1.0)))
            painter.setFont(font)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No variants to align")
            return

        if self._grid_pixmap is None:
            self._render_grid()
        if self._grid_pixmap is None:
            painter.end()
            return
        painter.drawPixmap(QPoint(0, 0), self._grid_pixmap)

        if self._selected:
            self._draw_selection(painter)
        painter.end()

    def _draw_selection(self, painter: QPainter) -> None:
        """Fade the unselected columns and ring the selected ones."""
        from PySide6.QtGui import QPen

        bg = self._palette.bg if self._palette else "#1e293b"
        accent = self._palette.accent if self._palette else "#3b82f6"
        ncols = self.num_columns()
        top = self._header_height
        bottom = top + len(self._rows) * self._row_height
        # Fade: a semi-transparent wash over every unselected column. The wash is
        # a neutral (hueless) tone, so unselected cells keep their shape and
        # letter but lose most of their hue — visible, but clearly de-emphasised.
        fade = QColor(bg)
        fade.setAlpha(150)
        painter.fillRect(QRect(self._label_width, top, ncols * self._col_width, bottom - top), fade)
        # Reveal the selected columns at full colour by blitting them from cache,
        # then ring them with the accent colour.
        for col in sorted(self._selected):
            if col >= ncols:
                continue
            x = self._label_width + col * self._col_width
            source = QRect(x, top, self._col_width, bottom - top)
            painter.drawPixmap(source, self._grid_pixmap)  # type: ignore[arg-type]
            ring = QPen(QColor(accent), 2)
            painter.setPen(ring)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRect(x, top, self._col_width, bottom - top))

    # ------------------------------------------------------------------
    # Interaction
    # ------------------------------------------------------------------

    def mousePressEvent(self, event: Any) -> None:
        """Toggle column selection on click (Shift for a range, Ctrl to add)."""
        if event.button() != Qt.MouseButton.LeftButton or not self._rows:
            return super().mousePressEvent(event)
        col = self._column_at(event.position().x())
        if col < 0:
            return
        modifiers = event.modifiers()
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            anchor = min(self._selected) if self._selected else col
            lo, hi = sorted((anchor, col))
            for c in range(lo, hi + 1):
                self._selected.add(c)
        elif modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier):
            if col in self._selected:
                self._selected.discard(col)
            else:
                self._selected.add(col)
        else:
            if self._selected == {col}:
                self._selected.clear()
            else:
                self._selected = {col}
        self.update()
        event.accept()

    def mouseMoveEvent(self, event: Any) -> None:
        """Show a tooltip with the position under the cursor."""
        col = self._column_at(event.position().x())
        if col >= 0:
            self.setToolTip(f"Position {col + 1}")
        else:
            self.setToolTip("")
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: Any) -> None:
        """Clear the tooltip when the mouse leaves the widget."""
        self.setToolTip("")
        super().leaveEvent(event)
