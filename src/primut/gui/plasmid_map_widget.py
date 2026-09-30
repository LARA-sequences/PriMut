"""
Zoomable circular plasmid map for selecting a gene-insertion position.

A :class:`PlasmidMapWidget` renders a parsed :class:`~primut.core.plasmid_map.Plasmid`
as a circular map: the backbone circle, the annotated features (genes, CDS,
promoters, …) as coloured arcs, and a marker at the current insertion position.

The widget is interactive:

- **Scroll wheel** zooms the map in/out (the circle scales about its centre, so a
  zoomed-in view shows a larger, more detailed arc region).
- **Click** on (or near) the backbone sets the insertion position at that angle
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
        self._show_bases: bool = False  # draw the nucleotide letters + every-10th numbers
        # Result mode: the inserted gene, as (start, end, colour, label) 0-based bounds.
        self._inserted_gene: tuple[int, int, str, str] | None = None
        # A gene already on the plasmid that the user has selected / "Find gene" located.
        self._selected_gene: tuple[int, int, str, str] | None = None
        # The protein to render on the inner ring (the highlighted gene's protein).
        self._gene_protein: str = ""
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

    def _set_cursor(self, enabled: bool) -> None:
        """Pointing-hand cursor when a map is loaded and clickable."""
        self.setCursor(Qt.CursorShape.PointingHandCursor if enabled else Qt.CursorShape.ArrowCursor)

    # ------------------------------------------------------------------
    # Geometry helpers
    # ------------------------------------------------------------------

    def _centre_and_radius(self) -> tuple[float, float, float]:
        """Return ``(cx, cy, base_radius)`` for the current widget size."""
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        base_radius = min(self.width(), self.height()) / 2.0 - 8.0
        return cx, cy, max(1.0, base_radius)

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

    def _click_near_backbone(self, px: float, py: float, cx: float, cy: float, radius: float) -> bool:
        """Return whether a click is close enough to the backbone to count."""
        import math

        distance = math.hypot(px - cx, py - cy)
        # Allow a generous band around the backbone (zoomed or not).
        tolerance = max(14.0, radius * 0.18)
        return abs(distance - radius) <= tolerance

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
        """Set the insertion position where the user clicks the backbone."""
        if self._plasmid is None or event.button() != Qt.MouseButton.LeftButton:
            return
        cx, cy, base_radius = self._centre_and_radius()
        radius = base_radius * self._zoom
        px, py = event.position().x(), event.position().y()
        if not self._click_near_backbone(px, py, cx, cy, radius):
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

        cx, cy, base_radius = self._centre_and_radius()
        radius = base_radius * self._zoom
        self._paint_backbone(painter, cx, cy, radius)
        self._paint_features(painter, cx, cy, radius)
        if self._selected_gene is not None:
            self._paint_selected_gene(painter, cx, cy, radius)
        if self._inserted_gene is not None:
            self._paint_inserted_gene(painter, cx, cy, radius)
        if self._show_bases:
            self._paint_bases(painter, cx, cy, radius)
        if self._gene_protein:
            self._paint_protein(painter, cx, cy, radius)
        self._paint_origin_tick(painter, cx, cy, radius)
        if self._insertion is not None:
            self._paint_insertion_marker(painter, cx, cy, radius)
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
        """Draw the annotated features as arcs with labels."""
        if self._plasmid is None:
            return
        feature_radius = radius * 0.82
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
                label_point = _angle_to_point(cx, cy, feature_radius * 1.18, mid_angle)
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

    def _paint_bases(self, painter: QPainter, cx: float, cy: float, radius: float) -> None:
        """
        Draw the nucleotide sequence (DNA) and base-position numbers around the circle.

        The DNA ring is *always* drawn: when the plasmid is large or zoomed out the
        letters are decimated (one per ``step`` bases) so they stay legible and never
        overlap, but the sequence is always visible on the circle. The every-10th
        position numbers are drawn just outside the backbone when there is room.
        """
        if self._plasmid is None or self._plasmid.length == 0:
            return
        from primut.gui.theme import scale_factor

        s = scale_factor()
        length = self._plasmid.length
        per_base_px = 2.0 * 3.141592653589793 * radius / length

        # Minimum pixels between two drawn letters so they never overlap.
        min_spacing_px = max(8.0, 6.0 * s)
        # Draw every base when they fit; otherwise decimate to a legible subset.
        step = max(1, int(min_spacing_px / per_base_px)) if per_base_px > 0 else length
        base_font = QFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        base_font.setPixelSize(max(6, round(7 * s)))
        painter.setFont(base_font)
        # When decimated, widen the letter box so adjacent drawn letters don't touch.
        box = max(8, min(int(per_base_px * step), int(min_spacing_px + 2)))

        # DNA ring: the plasmid sequence, always shown (decimated when dense).
        dna_radius = radius * 0.94
        for pos in range(0, length, step):
            base = self._plasmid.sequence[pos]
            point = self._position_to_point(pos, cx, cy, dna_radius)
            painter.setPen(QColor("#78909C"))
            painter.drawText(
                int(point.x() - box / 2), int(point.y() - box / 2), box, box, Qt.AlignmentFlag.AlignCenter, base
            )

        # Every-10th base number (1-based), just outside the backbone.
        per10_px = per_base_px * 10
        if per10_px >= 8.0:
            num_font = QFont()
            num_font.setPixelSize(max(6, round(7 * s)))
            num_font.setWeight(QFont.Weight.DemiBold)
            painter.setFont(num_font)
            for pos in range(0, length, 10):
                number = pos + 1  # 1-based
                point = self._position_to_point(pos, cx, cy, radius * 1.14)
                painter.setPen(QColor("#B0BEC5"))
                painter.drawText(
                    int(point.x() - 12), int(point.y() - 5), 24, 10, Qt.AlignmentFlag.AlignCenter, str(number)
                )

    def _paint_protein(self, painter: QPainter, cx: float, cy: float, radius: float) -> None:
        """
        Draw the highlighted gene's protein on an inner ring.

        The protein letters are drawn around a ring (radius*0.48), decimated when
        dense so they stay legible. Position 0 of the protein is at the top, and the
        ring runs clockwise — mirroring the DNA ring so the two read in the same
        direction.
        """
        from primut.gui.theme import scale_factor

        s = scale_factor()
        protein = self._gene_protein
        length = len(protein)
        if length == 0:
            return
        ring_radius = radius * 0.48
        per_res_px = 2.0 * 3.141592653589793 * ring_radius / length
        min_spacing_px = max(8.0, 6.0 * s)
        step = max(1, int(min_spacing_px / per_res_px)) if per_res_px > 0 else length
        box = max(8, min(int(per_res_px * step), int(min_spacing_px + 2)))
        prot_font = QFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        prot_font.setPixelSize(max(6, round(7 * s)))
        prot_font.setBold(True)
        painter.setFont(prot_font)
        for idx in range(0, length, step):
            residue = protein[idx]
            angle = idx / length * 2.0 * 3.141592653589793
            point = QPointF(
                cx + ring_radius * _sin(angle),
                cy - ring_radius * _cos(angle),
            )
            painter.setPen(QColor("#0D9488"))
            painter.drawText(
                int(point.x() - box / 2), int(point.y() - box / 2), box, box, Qt.AlignmentFlag.AlignCenter, residue
            )

    def _paint_inserted_gene(self, painter: QPainter, cx: float, cy: float, radius: float) -> None:
        """Draw the inserted gene as a coloured arc with a label (result mode)."""
        if self._plasmid is None or self._inserted_gene is None:
            return
        start, end, color, label = self._inserted_gene
        length = self._plasmid.length
        if length == 0 or end <= start:
            return
        gene_radius = radius * 0.70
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
        # Drawn just outside the feature arcs (radius*0.82) so it stands out.
        gene_radius = radius * 0.60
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
