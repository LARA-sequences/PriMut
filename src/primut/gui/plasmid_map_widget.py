"""
Zoomable circular plasmid map for selecting a gene-insertion position.

A :class:`PlasmidMapWidget` renders a parsed :class:`~primut.core.plasmid_map.Plasmid`
as a circular map of three concentric rings:

- **Outer arc** — the annotated gene features (genes, CDS, promoters, …) as
  coloured arcs with their name labels.
- **Middle arc** — the plasmid DNA sequence as one-letter nucleotide codes.
- **Inner arc** — the translated protein sequence of the highlighted gene as
  one-letter amino-acid codes.

The DNA and protein letters are coloured with the alignment colour scheme (the
same one used by the variant-alignment view and chosen in Settings), so the map
and the alignment read with a consistent colour language.

The widget is interactive:

- **Scroll wheel** zooms the map in/out. Zoom magnifies the *ring band* (the
  arcs spread radially and their letters grow), so the arcs always stay in view
  — the view never collapses into the centre of the circle.
- **Click** on (or near) the rings sets the insertion position at that angle
  and emits :attr:`position_selected` with the 0-based sequence position.

There is no maintained off-the-shelf *interactive* plasmid-map widget in Python;
the parsing is delegated to the well-tested Biopython (see
:mod:`primut.core.plasmid_map`), and this widget provides the zoom + click
interaction on top of it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QMouseEvent, QPainter, QPaintEvent, QPen, QWheelEvent
from PySide6.QtWidgets import QWidget

from primut.gui.alignment_colors import (
    AlignmentColorScheme,
    alignment_text_color,
    get_alignment_color,
)

if TYPE_CHECKING:
    from primut.core.plasmid_map import Plasmid


#: Per-feature-type colours for the map arcs.
_FEATURE_COLORS = {
    "CDS": "#4CAF50",
    "gene": "#4CAF50",
    "promoter": "#FFC107",
    "replication_origin": "#2196F3",
    "mRNA": "#9C27B0",
    "mature": "#9C27B0",
    "primer_bind": "#FF9800",
    "polyA_signal": "#F44336",
    "regulatory": "#607D8B",
}
_DEFAULT_FEATURE_COLOR = "#8A6FBF"


class PlasmidMapWidget(QWidget):
    """A zoomable circular plasmid map with click-to-select insertion position."""

    #: Emitted with the 0-based sequence position when the user clicks the map.
    position_selected = Signal(int)

    #: Zoom bounds (the map radius is multiplied by a factor in this range).
    _MIN_ZOOM = 0.6
    _MAX_ZOOM = 6.0
    _ZOOM_STEP = 1.2

    def __init__(self, parent: QWidget | None = None) -> None:
        """
        Create an empty plasmid map.

        :param parent: the parent widget.
        """
        super().__init__(parent)
        self._plasmid: Plasmid | None = None
        self._zoom: float = 1.0
        self._insertion: int | None = None
        self._show_bases: bool = False  # draw the DNA (nucleotide) ring letters
        # Result mode: the inserted gene, as (start, end, colour, label) 0-based bounds.
        self._inserted_gene: tuple[int, int, str, str] | None = None
        # A gene already on the plasmid that the user has selected / "Find gene" located.
        self._selected_gene: tuple[int, int, str, str] | None = None
        # The protein to render on the inner ring (the highlighted gene's protein).
        self._gene_protein: str = ""
        # The alignment colour scheme used for the DNA + protein one-letter rings.
        self._alignment_scheme: AlignmentColorScheme = AlignmentColorScheme.RESIDUE
        self._set_cursor(False)
        self.setMinimumSize(220, 220)

    # ------------------------------------------------------------------
    # State
    # ------------------------------------------------------------------

    def set_plasmid(self, plasmid: Plasmid | None) -> None:
        """
        Load a plasmid to render.

        :param plasmid: the parsed plasmid, or ``None`` to clear.
        """
        self._plasmid = plasmid
        self._insertion = None
        self._zoom = 1.0
        self._inserted_gene = None
        self._selected_gene = None
        self._gene_protein = ""
        self._set_cursor(plasmid is not None and plasmid.length > 0)
        self.update()

    def set_insertion_position(self, position: int | None) -> None:
        """
        Set (or clear) the highlighted insertion position without emitting.

        :param position: the 0-based position, or ``None`` to clear.
        """
        self._insertion = position
        self.update()

    def insertion_position(self) -> int | None:
        """Return the current insertion position (0-based) or ``None``."""
        return self._insertion

    def plasmid(self) -> Plasmid | None:
        """Return the currently loaded plasmid, if any."""
        return self._plasmid

    def zoom_factor(self) -> float:
        """Return the current zoom factor."""
        return self._zoom

    def show_bases(self) -> bool:
        """Return whether the nucleotide letters + every-10th numbers are drawn."""
        return self._show_bases

    def set_show_bases(self, enabled: bool) -> None:
        """
        Enable/disable drawing the nucleotide letters and every-10th base numbers.

        :param enabled: whether to draw the bases around the circle.
        """
        if self._show_bases != enabled:
            self._show_bases = enabled
            self.update()

    def set_inserted_gene(self, start: int, end: int, color: str, label: str) -> None:
        """
        Mark the inserted gene (result mode) as a coloured arc with a label.

        :param start: the 0-based start of the inserted gene on the construct.
        :param end: the 0-based (exclusive) end of the inserted gene.
        :param color: the arc colour (a hex string).
        :param label: the gene label drawn next to the arc.
        """
        self._inserted_gene = (start, end, color, label)
        self.update()

    def clear_inserted_gene(self) -> None:
        """Clear the inserted-gene arc (exit result mode)."""
        if self._inserted_gene is not None:
            self._inserted_gene = None
            self.update()

    def inserted_gene(self) -> tuple[int, int, str, str] | None:
        """Return the inserted-gene arc bounds (start, end, color, label) or ``None``."""
        return self._inserted_gene

    def set_selected_gene(self, start: int, end: int, color: str, label: str) -> None:
        """
        Mark the selected gene (a gene already on the plasmid) as a highlighted arc.

        Distinct from :meth:`set_inserted_gene` (which marks a gene spliced *into*
        the plasmid): this highlights a gene feature that is part of the plasmid,
        e.g. the gene of interest the user has selected or that "Find gene" located.

        :param start: the 0-based start of the gene on the plasmid.
        :param end: the 0-based (exclusive) end of the gene.
        :param color: the arc colour (a hex string).
        :param label: the gene label drawn next to the arc.
        """
        self._selected_gene = (start, end, color, label)
        self.update()

    def clear_selected_gene(self) -> None:
        """Clear the selected-gene highlight arc."""
        if self._selected_gene is not None:
            self._selected_gene = None
            self.update()

    def selected_gene(self) -> tuple[int, int, str, str] | None:
        """Return the selected-gene arc bounds (start, end, color, label) or ``None``."""
        return self._selected_gene

    def set_gene_protein(self, protein: str) -> None:
        """
        Set the protein to render on the inner ring (the highlighted gene's protein).

        :param protein: the one-letter protein sequence (empty to hide the ring).
        """
        if self._gene_protein != protein:
            self._gene_protein = protein or ""
            self.update()

    def gene_protein(self) -> str:
        """Return the protein currently set for the inner ring (may be empty)."""
        return self._gene_protein

    def alignment_scheme(self) -> AlignmentColorScheme:
        """Return the alignment colour scheme used for the DNA/protein rings."""
        return self._alignment_scheme

    def set_alignment_scheme(self, scheme: AlignmentColorScheme) -> None:
        """
        Set the alignment colour scheme used to colour the DNA and protein rings.

        :param scheme: the alignment colour scheme (see
            :mod:`primut.gui.alignment_colors`).
        """
        if self._alignment_scheme is not scheme:
            self._alignment_scheme = scheme
            self.update()

    def _set_cursor(self, enabled: bool) -> None:
        """Pointing-hand cursor when a map is loaded and clickable."""
        self.setCursor(Qt.CursorShape.PointingHandCursor if enabled else Qt.CursorShape.ArrowCursor)

    # ------------------------------------------------------------------
    # Geometry helpers
    # ------------------------------------------------------------------

    def _centre_and_radius(self) -> tuple[float, float, float]:
        """
        Return ``(cx, cy, base_radius)`` for the current widget size.

        ``base_radius`` is the *fit* radius (always inside the widget); it is the
        reference for the ring band, independent of zoom.
        """
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        base_radius = min(self.width(), self.height()) / 2.0 - 8.0
        return cx, cy, max(1.0, base_radius)

    def _zoom01(self) -> float:
        """Return the zoom factor normalised to ``0..1`` (saturating)."""
        span = self._MAX_ZOOM - self._MIN_ZOOM
        if span <= 0:
            return 0.0
        t = (self._zoom - self._MIN_ZOOM) / span
        return min(1.0, max(0.0, t))

    def _ring_radii(self, radius: float) -> tuple[float, float, float]:
        """
        Return the ``(gene_r, dna_r, protein_r)`` ring radii for a reference radius.

        Zoom magnifies the *ring band* (the annular region the arcs live in) rather
        than the whole circle: as the zoom grows the outer (gene) ring moves outward
        and the inner (protein) ring moves inward, so the arcs spread to fill more
        of the view and always remain on screen. The centre never "zooms in".

        :param radius: the reference (fit) radius.
        :return: the outer (gene), middle (DNA), and inner (protein) ring radii.
        """
        t = self._zoom01()
        band_top = radius * (0.84 + 0.10 * t)  # outer edge: 0.84R .. 0.94R
        band_bottom = radius * (0.46 - 0.14 * t)  # inner edge: 0.46R .. 0.32R
        span = max(1.0, band_top - band_bottom)
        gene_r = band_top - span * 0.15
        dna_r = band_top - span * 0.50
        protein_r = band_top - span * 0.85
        return gene_r, dna_r, protein_r

    def _position_to_point(self, position: int, cx: float, cy: float, radius: float) -> QPointF:
        """
        Map a 0-based sequence position to a point on the circle.

        Position 0 is at the top (12 o'clock) and increases clockwise.

        :param position: the 0-based sequence position.
        :param cx: circle centre x.
        :param cy: circle centre y.
        :param radius: the (zoomed) circle radius.
        :return: the point on the circle.
        """
        length = self._plasmid.length if self._plasmid else 1
        if length <= 0:
            return QPointF(cx, cy)
        angle = (position % length) / length * 2.0 * 3.141592653589793
        # Clockwise from the top.
        x = cx + radius * _sin(angle)
        y = cy - radius * _cos(angle)
        return QPointF(x, y)

    def _point_to_position(self, px: float, py: float, cx: float, cy: float, radius: float) -> int:
        """
        Map a pixel to a 0-based sequence position (clockwise from the top).

        :param px: the x coordinate.
        :param py: the y coordinate.
        :param cx: circle centre x.
        :param cy: circle centre y.
        :param radius: the (zoomed) circle radius (used only for context).
        :return: the 0-based sequence position.
        """
        import math

        length = self._plasmid.length if self._plasmid else 1
        if length <= 0:
            return 0
        angle = math.atan2(px - cx, -(py - cy))  # clockwise from the top
        if angle < 0:
            angle += 2.0 * math.pi
        return round(angle / (2.0 * math.pi) * length) % length

    def _click_in_ring_band(self, px: float, py: float, cx: float, cy: float, radius: float) -> bool:
        """
        Return whether a click falls within the (zoomed) ring band.

        The clickable region spans the arcs, from just inside the inner (protein)
        ring to a little outside the outer (gene) ring, so the target is forgiving
        at any zoom level.

        :param px: the x coordinate.
        :param py: the y coordinate.
        :param cx: circle centre x.
        :param cy: circle centre y.
        :param radius: the reference (fit) radius.
        :return: whether the click is inside the band.
        """
        import math

        gene_r, _dna_r, protein_r = self._ring_radii(radius)
        distance = math.hypot(px - cx, py - cy)
        return (protein_r * 0.5) <= distance <= (gene_r * 1.35)

    # ------------------------------------------------------------------
    # Interaction
    # ------------------------------------------------------------------

    def wheelEvent(self, event: QWheelEvent) -> None:
        """Zoom the map in/out with the scroll wheel."""
        if self._plasmid is None:
            return
        steps = event.angleDelta().y()
        if steps > 0:
            self._zoom = min(self._MAX_ZOOM, self._zoom * self._ZOOM_STEP)
        elif steps < 0:
            self._zoom = max(self._MIN_ZOOM, self._zoom / self._ZOOM_STEP)
        self.update()
        event.accept()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Set the insertion position where the user clicks the ring band."""
        if self._plasmid is None or event.button() != Qt.MouseButton.LeftButton:
            return
        cx, cy, radius = self._centre_and_radius()
        px, py = event.position().x(), event.position().y()
        if not self._click_in_ring_band(px, py, cx, cy, radius):
            return
        position = self._point_to_position(px, py, cx, cy, radius)
        self._insertion = position
        self.update()
        self.position_selected.emit(position)

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------

    def paintEvent(self, event: QPaintEvent) -> None:
        """Render the circular plasmid map (backbone, features, insertion marker)."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bg = self.palette().color(self.palette().ColorRole.Window)
        painter.fillRect(self.rect(), bg)
        if self._plasmid is None or self._plasmid.length == 0:
            self._paint_empty(painter)
            painter.end()
            return

        cx, cy, radius = self._centre_and_radius()
        gene_r, dna_r, protein_r = self._ring_radii(radius)
        self._paint_backbone(painter, cx, cy, gene_r)
        # Outer arc: the annotated gene features.
        self._paint_features(painter, cx, cy, gene_r)
        if self._selected_gene is not None:
            self._paint_selected_gene(painter, cx, cy, gene_r)
        if self._inserted_gene is not None:
            self._paint_inserted_gene(painter, cx, cy, gene_r)
        # Middle arc: the DNA sequence (one-letter codes).
        if self._show_bases:
            self._paint_sequence_ring(painter, cx, cy, dna_r, self._plasmid.sequence, is_protein=False)
        # Inner arc: the translated protein sequence (one-letter codes).
        if self._gene_protein:
            self._paint_sequence_ring(painter, cx, cy, protein_r, self._gene_protein, is_protein=True)
        self._paint_origin_tick(painter, cx, cy, gene_r)
        if self._insertion is not None:
            self._paint_insertion_marker(painter, cx, cy, gene_r)
        self._paint_title(painter, cx, cy)
        painter.end()

    def _paint_empty(self, painter: QPainter) -> None:
        """Paint a hint when no plasmid is loaded."""
        from primut.gui.theme import scale_factor

        s = scale_factor()
        font = QFont()
        font.setPointSize(max(8, round(9 * s)))
        painter.setFont(font)
        painter.setPen(QColor(self.palette().color(self.palette().ColorRole.WindowText).name()).darker(160))
        message = "Upload a plasmid map to choose the insertion point."
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, message)

    def _paint_backbone(self, painter: QPainter, cx: float, cy: float, radius: float) -> None:
        """Draw the backbone circle."""
        pen = QPen(QColor("#B0BEC5"), max(2.0, radius * 0.02))
        painter.setPen(pen)
        painter.setBrush(QColor(45, 55, 72, 40))
        painter.drawEllipse(QPointF(cx, cy), radius, radius)

    def _paint_features(self, painter: QPainter, cx: float, cy: float, radius: float) -> None:
        """Draw the annotated gene features as arcs on the outer ring, with labels."""
        if self._plasmid is None:
            return
        feature_radius = radius  # the outer (gene) ring
        for feature in self._plasmid.features:
            color = _FEATURE_COLORS.get(feature.feature_type, _DEFAULT_FEATURE_COLOR)
            pen = QPen(QColor(color), max(4.0, radius * 0.05))
            painter.setPen(pen)
            start_angle = -_position_to_angle_deg(feature.start, self._plasmid.length)
            end_angle = -_position_to_angle_deg(feature.end, self._plasmid.length)
            span = end_angle - start_angle
            if span < 0:
                span += 360
            # QPainter arc angles are in 1/16 degree, counter-clockwise from 3 o'clock.
            painter.drawArc(
                int(cx - feature_radius),
                int(cy - feature_radius),
                int(2 * feature_radius),
                int(2 * feature_radius),
                int(start_angle * 16),
                int(-span * 16),
            )
            # Label at the arc midpoint (only if the arc is wide enough).
            if span >= 8 and self._zoom >= 0.8:
                mid_angle = _position_to_angle_deg((feature.start + feature.end) / 2, self._plasmid.length)
                label_point = _angle_to_point(cx, cy, feature_radius * 1.14, mid_angle)
                from primut.gui.theme import scale_factor

                font = QFont()
                font.setPointSize(max(7, round(8 * scale_factor())))
                painter.setFont(font)
                painter.setPen(QColor(color))
                painter.drawText(
                    int(label_point.x() - 40),
                    int(label_point.y() - 6),
                    80,
                    16,
                    Qt.AlignmentFlag.AlignCenter,
                    feature.name,
                )

    def _paint_sequence_ring(
        self, painter: QPainter, cx: float, cy: float, radius: float, sequence: str, *, is_protein: bool
    ) -> None:
        """
        Draw a one-letter sequence ring (DNA or protein) at a given radius.

        Each residue is coloured with the alignment colour scheme
        (:meth:`set_alignment_scheme`) — the nucleotide palette for ``is_protein=False``
        and the amino-acid palette for ``is_protein=True`` — so the ring uses the same
        colour language as the variant-alignment view. Letters are decimated (one per
        ``step`` residues) when the ring is dense so they stay legible and never
        overlap; the ring always shows a legible subset of the sequence. Position 0 is
        at the top and the ring runs clockwise.

        :param painter: the target painter.
        :param cx: circle centre x.
        :param cy: circle centre y.
        :param radius: the ring radius.
        :param sequence: the one-letter sequence to render.
        :param is_protein: whether the sequence is a protein (amino-acid palette) or
            a nucleotide sequence (base palette).
        """
        from primut.gui.theme import scale_factor

        length = len(sequence)
        if length == 0 or radius <= 0:
            return
        s = scale_factor()
        # Letters grow a little with zoom (the band widens), bounded for legibility.
        letter_px = max(6, round((7 + 4 * self._zoom01()) * s))
        per_res_px = 2.0 * 3.141592653589793 * radius / length
        # Minimum pixels between two drawn letters so they never overlap.
        min_spacing_px = max(8.0, letter_px + 2.0)
        step = max(1, int(min_spacing_px / per_res_px)) if per_res_px > 0 else length
        box = max(letter_px + 2, min(int(per_res_px * step), int(min_spacing_px + 2)))
        font = QFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        font.setPixelSize(letter_px)
        if is_protein:
            font.setBold(True)
        painter.setFont(font)
        scheme = self._alignment_scheme
        for idx in range(0, length, step):
            residue = sequence[idx]
            bg = get_alignment_color(residue, scheme, is_protein=is_protein)
            fg = alignment_text_color(residue, scheme, is_protein=is_protein)
            point = self._position_to_point(idx, cx, cy, radius)
            x = int(point.x() - box / 2)
            y = int(point.y() - box / 2)
            # A small coloured cell (the residue's alignment colour) with the one-letter
            # code on top — the same colour language as the variant-alignment view.
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(bg))
            painter.drawRoundedRect(x, y, box, box, 2.0, 2.0)
            painter.setPen(QColor(fg))
            painter.drawText(x, y, box, box, Qt.AlignmentFlag.AlignCenter, residue)

    def _paint_inserted_gene(self, painter: QPainter, cx: float, cy: float, radius: float) -> None:
        """Draw the inserted gene as a coloured arc with a label (result mode)."""
        if self._plasmid is None or self._inserted_gene is None:
            return
        start, end, color, label = self._inserted_gene
        length = self._plasmid.length
        if length == 0 or end <= start:
            return
        gene_radius = radius  # on the outer (gene) ring
        start_angle = -_position_to_angle_deg(start, length)
        end_angle = -_position_to_angle_deg(end, length)
        span = end_angle - start_angle
        if span < 0:
            span += 360
        pen = QPen(QColor(color), max(6.0, radius * 0.07))
        painter.setPen(pen)
        painter.drawArc(
            int(cx - gene_radius),
            int(cy - gene_radius),
            int(2 * gene_radius),
            int(2 * gene_radius),
            int(start_angle * 16),
            int(-span * 16),
        )
        # Label at the arc midpoint.
        mid_angle = _position_to_angle_deg((start + end) / 2, length)
        label_point = _angle_to_point(cx, cy, gene_radius * 1.22, mid_angle)
        from primut.gui.theme import scale_factor

        font = QFont()
        font.setPointSize(max(8, round(9 * scale_factor())))
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(color))
        painter.drawText(
            int(label_point.x() - 50), int(label_point.y() - 8), 100, 16, Qt.AlignmentFlag.AlignCenter, label
        )

    def _paint_selected_gene(self, painter: QPainter, cx: float, cy: float, radius: float) -> None:
        """Draw the selected gene (a feature already on the plasmid) as a bold arc."""
        if self._plasmid is None or self._selected_gene is None:
            return
        start, end, color, label = self._selected_gene
        length = self._plasmid.length
        if length == 0 or end <= start:
            return
        # A thick, saturated arc on the outer (gene) ring so it stands out.
        gene_radius = radius
        start_angle = -_position_to_angle_deg(start, length)
        end_angle = -_position_to_angle_deg(end, length)
        span = end_angle - start_angle
        if span < 0:
            span += 360
        # A thick, saturated arc + a dashed outline so it reads as "selected".
        painter.setPen(QPen(QColor(color), max(8.0, radius * 0.09)))
        painter.drawArc(
            int(cx - gene_radius),
            int(cy - gene_radius),
            int(2 * gene_radius),
            int(2 * gene_radius),
            int(start_angle * 16),
            int(-span * 16),
        )
        mid_angle = _position_to_angle_deg((start + end) / 2, length)
        label_point = _angle_to_point(cx, cy, gene_radius * 1.24, mid_angle)
        from primut.gui.theme import scale_factor

        font = QFont()
        font.setPointSize(max(8, round(9 * scale_factor())))
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(color))
        text = f"◉ {label}"
        painter.drawText(
            int(label_point.x() - 50), int(label_point.y() - 8), 100, 16, Qt.AlignmentFlag.AlignCenter, text
        )

    def _paint_origin_tick(self, painter: QPainter, cx: float, cy: float, radius: float) -> None:
        """Draw a tick at position 0 (the top) so the origin is visible."""
        pen = QPen(QColor("#ECEFF1"), 1.5)
        painter.setPen(pen)
        top = self._position_to_point(0, cx, cy, radius)
        painter.drawLine(QPointF(cx, cy - radius - 6), top)

    def _paint_insertion_marker(self, painter: QPainter, cx: float, cy: float, radius: float) -> None:
        """Draw a marker (line + dot) at the insertion position with the selected base."""
        if self._plasmid is None or self._insertion is None:
            return
        accent = QColor("#3B82F6")
        base = self._plasmid.residue(self._insertion)
        point = self._position_to_point(self._insertion, cx, cy, radius)
        pen = QPen(accent, 2.5)
        painter.setPen(pen)
        painter.drawLine(QPointF(cx, cy), point)
        painter.setBrush(accent)
        painter.drawEllipse(point, 4, 4)
        # A prominent label showing the selected base and its (1-based) position.
        label_point = _angle_to_point(
            cx, cy, radius * 1.24, _position_to_angle_deg(self._insertion, self._plasmid.length)
        )
        from primut.gui.theme import scale_factor

        font = QFont()
        font.setPointSize(max(9, round(10 * scale_factor())))
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(accent)
        text = f"{base}  ({self._insertion + 1})"
        painter.drawText(
            int(label_point.x() - 40),
            int(label_point.y() - 10),
            80,
            18,
            Qt.AlignmentFlag.AlignCenter,
            text,
        )

    def _paint_title(self, painter: QPainter, cx: float, cy: float) -> None:
        """Draw the plasmid name and length in the centre."""
        if self._plasmid is None:
            return
        from primut.gui.theme import scale_factor

        s = scale_factor()
        title_font = QFont()
        title_font.setPointSize(max(9, round(10 * s)))
        title_font.setBold(True)
        painter.setFont(title_font)
        painter.setPen(QColor(self.palette().color(self.palette().ColorRole.WindowText).name()))
        painter.drawText(int(cx - 90), int(cy - 10), 180, 20, Qt.AlignmentFlag.AlignCenter, self._plasmid.name[:24])
        sub_font = QFont()
        sub_font.setPointSize(max(7, round(8 * s)))
        painter.setFont(sub_font)
        painter.setPen(QColor(self.palette().color(self.palette().ColorRole.WindowText).name()).darker(150))
        topology = "circular" if self._plasmid.is_circular else "linear"
        painter.drawText(
            int(cx - 90), int(cy + 8), 180, 16, Qt.AlignmentFlag.AlignCenter, f"{self._plasmid.length} bp · {topology}"
        )


def _sin(angle: float) -> float:
    """Return sin of ``angle`` (radians)."""
    import math

    return math.sin(angle)


def _cos(angle: float) -> float:
    """Return cos of ``angle`` (radians)."""
    import math

    return math.cos(angle)


def _position_to_angle_deg(position: float, length: int) -> float:
    """
    Return the clockwise-from-top angle (degrees) of a 0-based position.

    :param position: the 0-based (possibly fractional) position.
    :param length: the sequence length.
    :return: the angle in degrees (0..360), clockwise from the top.
    """
    if length <= 0:
        return 0.0
    return (position % length) / length * 360.0


def _angle_to_point(cx: float, cy: float, radius: float, angle_deg: float) -> QPointF:
    """
    Return the point at ``angle_deg`` (clockwise from the top) on a circle.

    :param cx: circle centre x.
    :param cy: circle centre y.
    :param radius: the circle radius.
    :param angle_deg: the angle in degrees, clockwise from the top.
    :return: the point.
    """
    import math

    rad = math.radians(angle_deg)
    x = cx + radius * math.sin(rad)
    y = cy - radius * math.cos(rad)
    return QPointF(x, y)
