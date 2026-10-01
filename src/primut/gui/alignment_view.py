"""
High-performance sequence-alignment widget for the Variant Databank page.

The alignment is a grid of variant rows × sequence-position columns. Every cell
shows a one-letter residue coloured by a configurable scheme (see
:mod:`primut.gui.alignment_colors`).

Performance (inspired by PyMol-style MSA viewers) and quality:

- The coloured grid is rendered **once** into a :class:`QPixmap` cache whenever
  the alignment, scheme, palette, or device-pixel ratio changes. The cache is
  rendered at the widget's **device-pixel-ratio** (``devicePixelRatioF()``), so
  :meth:`paintEvent` blits it 1:1 — crisp on high-DPI screens, never a scaled,
  pixelated image. Scrolling and redraws are a single GPU blit rather than tens
  of thousands of draw calls.
- Column **selection** is a lightweight overlay: the *unselected* columns are
  faded with a semi-transparent neutral wash drawn only over the contiguous
  runs that are not selected, and each selected column is ringed with an accent
  outline plus a header chip. Nothing is re-blitted from the cache, so the
  selected columns remain pixel-identical to the rendered grid.

A fixed-width (monospace) cell font keeps every residue in its own column. Each
cell is a small "card": a filled, rounded box with a 1px border in a darker
shade of its own colour and a bold, centred one-letter code — the same boxed,
defined look as the input-page sequence view. Subtle row banding, a ruler-style
position header band, and a label-column divider keep the grid legible at a
glance. The one-letter code is always drawn on the cell, so no information is
conveyed by colour alone.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget

if TYPE_CHECKING:
    from primut.gui.alignment_colors import AlignmentColorScheme
    from primut.gui.theme import ColorPalette


class AlignmentView(QWidget):
    """Render an aligned set of variant sequences as a coloured, selectable grid."""

    # Above this many cells, drop the (nicer) rounded corners for speed.
    _ROUNDED_CELL_LIMIT = 200_000

    # Red frame drawn around a mutation column (a position where the variants
    # differ from the common Variant base backbone). Distinct from the blue selection ring.
    _MUTATION_FRAME = "#ef4444"

    #: Emitted with a row's label when the user double-clicks that row's sequence.
    row_double_clicked = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        """
        Create an empty alignment view.

        :param parent: the parent widget.
        """
        super().__init__(parent)
        self._protein_rows: list[tuple[str, str]] = []  # (label, protein sequence)
        self._dna_rows: list[tuple[str, str]] = []  # (label, DNA sequence)
        self._mode: str = "protein"  # "protein" or "dna" (default protein)
        self._scheme: AlignmentColorScheme | None = None
        self._palette: ColorPalette | None = None
        self._selected: set[int] = set()  # selected column indices (0-based)
        self._distinct: list[int] = []  # distinct residue count per column
        self._grid_pixmap: QPixmap | None = None  # cached coloured grid
        self._col_width: int = 22
        self._row_height: int = 24
        self._label_width: int = 150
        self._header_height: int = 20
        self._set_geometry_sizes()
        # We repaint the entire rectangle (opaque background fill first), so let
        # Qt skip the off-screen composition for this widget.
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------

    def set_alignment(
        self,
        rows: list[tuple[str, str]],
        scheme: AlignmentColorScheme,
        palette: ColorPalette,
        *,
        dna_rows: list[tuple[str, str]] | None = None,
    ) -> None:
        """
        Load the aligned rows and invalidate the grid cache.

        :param rows: ``(label, sequence)`` pairs, one per aligned variant. These are
            the sequences shown in the **default (protein)** mode.
        :param scheme: the alignment colour scheme.
        :param palette: the active colour palette (background, foreground, …).
        :param dna_rows: optional parallel ``(label, DNA sequence)`` pairs for the
            DNA mode (same length/labels as ``rows``). If ``None``, the DNA toggle
            is disabled and the tooltip omits the codon.
        """
        self._protein_rows = list(rows)
        self._dna_rows = list(dna_rows) if dna_rows is not None else []
        self._mode = "protein"
        self._scheme = scheme
        self._palette = palette
        self._selected.clear()
        self._distinct = self._compute_distinct()
        self._grid_pixmap = None
        self.updateGeometry()
        self.update()

    # ------------------------------------------------------------------
    # Protein / DNA mode
    # ------------------------------------------------------------------

    def mode(self) -> str:
        """Return the current display mode (``"protein"`` or ``"dna"``)."""
        return self._mode

    def dna_available(self) -> bool:
        """Return ``True`` if a DNA sequence set is available for the toggle."""
        return len(self._dna_rows) == len(self._protein_rows) and bool(self._protein_rows)

    def set_mode(self, mode: str) -> str:
        """
        Switch between the protein and DNA display and re-render.

        :param mode: ``"protein"`` or ``"dna"``.
        :return: the mode actually switched to (``"protein"`` if DNA is unavailable).
        """
        if mode == "dna" and not self.dna_available():
            return self._mode
        if mode == self._mode:
            return self._mode
        self._mode = mode
        self._selected.clear()
        self._distinct = self._compute_distinct()
        self._grid_pixmap = None
        self.updateGeometry()
        self.update()
        return self._mode

    def toggle_mode(self) -> str:
        """Flip between protein and DNA mode; return the new mode."""
        return self.set_mode("dna" if self._mode == "protein" else "protein")

    @property
    def _rows(self) -> list[tuple[str, str]]:
        """The sequences currently displayed (protein or DNA, per :attr:`_mode`)."""
        return self._dna_rows if self._mode == "dna" else self._protein_rows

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

    def _set_geometry_sizes(self) -> None:
        """Scale the base geometry to the current DPI factor."""
        from primut.gui.theme import scale_factor

        s = scale_factor()
        self._col_width = round(22 * s)
        self._row_height = round(24 * s)
        self._label_width = round(150 * s)
        self._header_height = round(20 * s)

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
        from primut.gui.theme import scale_factor

        s = scale_factor()
        return QSize(round(200 * s), round(120 * s))

    def _cell_rect(self, row: int, col: int) -> QRect:
        """Return the rectangle of the cell at ``(row, col)`` (2px gap)."""
        x = self._label_width + col * self._col_width
        y = self._header_height + row * self._row_height
        return QRect(x, y, max(1, self._col_width - 2), max(1, self._row_height - 2))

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

    def _row_at(self, pos_y: float) -> int:
        """
        Return the 0-based row index under a y coordinate, or ``-1``.

        :param pos_y: the y coordinate in widget-local pixels.
        """
        y = int(pos_y)
        if y < self._header_height:
            return -1
        row = (y - self._header_height) // self._row_height
        return row if 0 <= row < len(self._rows) else -1

    # ------------------------------------------------------------------
    # Grid rendering (cached, device-pixel-aware)
    # ------------------------------------------------------------------

    def _render_grid(self) -> None:
        """
        Render the coloured grid into the pixmap cache.

        The cache is drawn at the widget's device-pixel-ratio so the subsequent
        blit in :meth:`paintEvent` is a 1:1 copy (no scaling, no pixelation).
        """
        from primut.gui.alignment_colors import alignment_text_color, get_alignment_color
        from primut.gui.theme import scale_factor

        dpr = max(1.0, self.devicePixelRatioF() or 1.0)
        width = max(1, self._grid_width())
        height = max(1, self._grid_height())
        pixmap = QPixmap(QSize(max(1, round(width * dpr)), max(1, round(height * dpr))))
        pixmap.setDevicePixelRatio(dpr)
        bg = self._palette.bg if self._palette else "#1e293b"
        pixmap.fill(QColor(bg))

        painter = QPainter(pixmap)
        # The pixmap's device-pixel-ratio already maps logical coordinates to
        # device pixels (Qt scales the painter by ``dpr`` automatically), so we
        # draw everything in logical coordinates and do NOT apply an extra
        # ``painter.scale(dpr, dpr)`` — that would double-scale (dpr²), shifting
        # and clipping the grid on high-DPI screens.
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        s = scale_factor()
        cell_font = QFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        cell_font.setPixelSize(max(9, round(13 * s)))
        cell_font.setWeight(QFont.Weight.Bold)
        label_font = QFont()
        label_font.setPixelSize(max(8, round(11 * s)))
        label_font.setWeight(QFont.Weight.DemiBold)
        header_font = QFont()
        header_font.setPixelSize(max(7, round(9 * s)))
        header_font.setWeight(QFont.Weight.DemiBold)

        palette = self._palette
        band_color = QColor(palette.bg_secondary) if palette else QColor("#0f172a")
        border_color = QColor(palette.border) if palette else QColor("#334155")
        fg = QColor(palette.fg if palette else "#f1f5f9")
        fg_secondary = QColor(palette.fg_secondary if palette else "#94a3b8")

        total_rows = len(self._rows)
        total_cols = self.num_columns()

        # Header band: a subtle, slightly lighter strip that frames the position
        # numbers (like a ruler) and separates the header from the grid.
        header_band = QColor(palette.bg_secondary if palette else "#0f172a")
        header_band = header_band.lighter(112)
        painter.fillRect(QRect(0, 0, width, self._header_height), header_band)

        # Row bands (show through the 2px cell gaps and the label column) + labels.
        for row in range(total_rows):
            y = self._header_height + row * self._row_height
            if row % 2 == 1:
                painter.fillRect(QRect(0, y, width, self._row_height), band_color)
            painter.setFont(label_font)
            painter.setPen(fg)
            painter.drawText(
                QRect(8, y, self._label_width - 12, self._row_height),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                self._rows[row][0],
            )

        # Position header (a number every tenth column, 1-based).
        painter.setFont(header_font)
        for col in range(total_cols):
            if (col + 1) % 10 == 0:
                x = self._label_width + col * self._col_width
                painter.setPen(fg_secondary)
                painter.drawText(
                    QRect(x, 0, self._col_width, self._header_height - 2),
                    Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom,
                    str(col + 1),
                )
        # A baseline under the header and a vertical divider before the grid,
        # both in the muted border colour.
        painter.setPen(border_color)
        painter.drawLine(0, self._header_height, width, self._header_height)
        painter.drawLine(self._label_width, 0, self._label_width, height)

        # Cells: each is a small "card" — a filled, rounded (or plain, for very
        # large grids) box with a 1px border in a darker shade of its own colour
        # (the same boxed look as the input-page sequence view) and a bold,
        # centred one-letter code.
        use_rounded = (total_rows * total_cols) <= self._ROUNDED_CELL_LIMIT
        radius = max(2.0, 3.5 * s)
        border_pen_width = max(1.0, 1.0 * s)
        mutation_pen = QPen(QColor(self._MUTATION_FRAME), max(1.5, 1.5 * s))
        painter.setFont(cell_font)
        total = total_rows
        for row in range(total_rows):
            _label, seq = self._rows[row]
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
                fill = QColor(color)
                # A mutation column (variants disagree with the Variant base backbone) is
                # framed in red so the mutated positions are obvious at a glance.
                is_mutation = distinct > 1
                border = (
                    QPen(QColor(self._MUTATION_FRAME), border_pen_width)
                    if is_mutation
                    else QPen(fill.darker(130), border_pen_width)
                )
                if use_rounded:
                    painter.setPen(border)
                    painter.setBrush(fill)
                    painter.drawRoundedRect(QRectF(rect), radius, radius)
                else:
                    painter.setPen(border)
                    painter.setBrush(fill)
                    painter.drawRect(rect)
                # A bolder red frame around every cell of a mutation column.
                if is_mutation:
                    painter.setPen(mutation_pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    frame = rect.adjusted(-1, -1, 1, 1)
                    painter.drawRect(frame)
                painter.setPen(QColor(text))
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, residue)

        painter.end()
        self._grid_pixmap = pixmap

    # ------------------------------------------------------------------
    # Painting
    # ------------------------------------------------------------------

    def paintEvent(self, event: Any) -> None:
        """Fill the background, blit the DPR-aware cached grid, then the overlay."""
        painter = QPainter(self)
        palette = self._palette
        bg = palette.bg if palette else "#1e293b"
        painter.fillRect(self.rect(), QColor(bg))

        if not self._rows or self._scheme is None:
            from primut.gui.theme import scale_factor

            painter.setPen(QColor(150, 150, 150))
            font = QFont()
            font.setPixelSize(max(10, round(11 * scale_factor())))
            painter.setFont(font)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No variants to align")
            painter.end()
            return

        if self._grid_pixmap is None:
            self._render_grid()
        if self._grid_pixmap is not None:
            painter.drawPixmap(QPoint(0, 0), self._grid_pixmap)
            if self._selected:
                self._draw_selection(painter)
        painter.end()

    def _draw_selection(self, painter: QPainter) -> None:
        """Fade the unselected columns (as contiguous runs) and ring the selected ones."""
        from primut.gui.theme import scale_factor

        ncols = self.num_columns()
        nrows = len(self._rows)
        if not self._selected or ncols == 0 or nrows == 0:
            return
        palette = self._palette
        bg = palette.bg if palette else "#1e293b"
        accent = palette.accent if palette else "#3b82f6"
        top = self._header_height
        height = nrows * self._row_height

        # Fade: a semi-transparent neutral (hueless) wash, drawn only over the
        # unselected runs so the selected columns stay pixel-identical to the
        # rendered grid. Unselected cells keep their letter and shape but lose
        # most of their hue — visible, but clearly de-emphasised.
        fade = QColor(bg)
        fade.setAlpha(155)
        selected = sorted(c for c in self._selected if 0 <= c < ncols)
        cursor = 0
        for col in selected:
            if col > cursor:
                x = self._label_width + cursor * self._col_width
                painter.fillRect(QRect(x, top, (col - cursor) * self._col_width, height), fade)
            cursor = max(cursor, col + 1)
        if cursor < ncols:
            x = self._label_width + cursor * self._col_width
            painter.fillRect(QRect(x, top, (ncols - cursor) * self._col_width, height), fade)

        # Highlight: an accent ring around each selected column + a header chip
        # that carries the 1-based position number of that column.
        s = scale_factor()
        ring = QPen(QColor(accent), max(1.5, 1.5 * s))
        chip = QColor(accent)
        chip.setAlpha(210)
        ring_radius = max(2.0, 3.5 * s)
        chip_radius = max(2.0, 2.5 * s)
        chip_font = QFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        chip_font.setPixelSize(max(7, round(9 * s)))
        chip_font.setWeight(QFont.Weight.Bold)
        # A readable text colour for the number on the accent chip: white unless
        # the accent is already light, in which case dark.
        chip_text = QColor("#1e293b") if QColor(accent).lightness() > 150 else QColor("#ffffff")
        for col in selected:
            x = self._label_width + col * self._col_width
            painter.setPen(ring)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(x + 1, top + 1, self._col_width - 2, height - 2), ring_radius, ring_radius)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(chip)
            chip_rect = QRectF(x + 2, 2, self._col_width - 4, self._header_height - 5)
            painter.drawRoundedRect(chip_rect, chip_radius, chip_radius)
            # The position number on the chip, drawn only when it fits.
            number = str(col + 1)
            painter.setFont(chip_font)
            if QFontMetrics(chip_font).boundingRect(number).width() <= chip_rect.width() - 2:
                painter.setPen(chip_text)
                painter.drawText(
                    QRect(chip_rect.toRect()),
                    Qt.AlignmentFlag.AlignCenter,
                    number,
                )

    def deviceChangeEvent(self, event: Any) -> None:
        """Invalidate the cache when the device-pixel-ratio changes (HiDPI)."""
        self._grid_pixmap = None
        self.update()
        super().deviceChangeEvent(event)  # type: ignore[misc]  # real QWidget virtual, absent from PySide6 stubs

    # ------------------------------------------------------------------
    # Interaction
    # ------------------------------------------------------------------

    def mousePressEvent(self, event: Any) -> None:
        """
        Toggle column selection on click.

        A plain click adds the clicked column to the selection (all previously
        selected columns stay highlighted) and removes it if it was already
        selected. Shift selects a range; Ctrl/⌘ toggles a single column.
        """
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
        elif col in self._selected:
            # Plain or Ctrl/⌘ click on an already-selected column deselects it.
            self._selected.discard(col)
        else:
            # Plain or Ctrl/⌘ click adds the column; previously selected columns
            # remain highlighted.
            self._selected.add(col)
        self.update()
        event.accept()

    def mouseDoubleClickEvent(self, event: Any) -> None:
        """Emit the double-clicked row's label (e.g. to open a sequence full-screen)."""
        if event.button() != Qt.MouseButton.LeftButton or not self._rows:
            return super().mouseDoubleClickEvent(event)
        row = self._row_at(event.position().y())
        if row < 0 or row >= len(self._rows):
            return
        self.row_double_clicked.emit(self._rows[row][0])
        event.accept()

    def mouseMoveEvent(self, event: Any) -> None:
        """
        Show a tooltip for the residue under the cursor.

        In protein mode the tooltip shows the amino acid, its 1-based position, and
        the DNA codon that encodes it. In DNA mode it shows the nucleotide and its
        position.
        """
        col = self._column_at(event.position().x())
        row = self._row_at(event.position().y())
        if col < 0 or row < 0 or row >= len(self._rows):
            self.setToolTip("")
            return
        _label, seq = self._rows[row]
        if col >= len(seq):
            self.setToolTip("")
            return
        residue = seq[col]
        position = col + 1
        if self._mode == "protein" and row < len(self._dna_rows):
            dna = self._dna_rows[row][1]
            start = 3 * col
            codon = dna[start : start + 3] if start + 3 <= len(dna) else ""
            if codon:
                self.setToolTip(f"{residue}  (position {position})  ·  codon {codon}")
            else:
                self.setToolTip(f"{residue}  (position {position})")
        else:
            self.setToolTip(f"{residue}  (position {position})")
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: Any) -> None:
        """Clear the tooltip when the mouse leaves the widget."""
        self.setToolTip("")
        super().leaveEvent(event)
