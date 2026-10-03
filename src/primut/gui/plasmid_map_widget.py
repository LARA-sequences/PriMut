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

- **Scroll wheel** rotates the plasmid — clockwise (scroll up) or counter-
  clockwise (scroll down) — so you can spin the map around to read the sequence.
- **Shift + scroll wheel** (or **Ctrl +** / **Ctrl -**) zooms the *periphery* of
  the circle in/out: the ring band spreads radially, the DNA and protein letters
  grow, and once zoomed in enough a contiguous, readable window of the sequence
  fills the circle.
- **Click** on (or near) the rings sets the insertion position at that angle
  and emits :attr:`position_selected` with the 0-based sequence position.
- **Double-click** resets the view (zoom back to the overview, rotation to zero).

The DNA bases are drawn as small **trapezoids** oriented along the circle (their
long edge follows the ring's tangent), and each protein amino-acid letter is placed
directly **under the three codon bases** that encode it, so the protein ring reads
in frame with the DNA ring.

There is no maintained off-the-shelf *interactive* plasmid-map widget in Python;
the parsing is delegated to the well-tested Biopython (see
:mod:`primut.core.plasmid_map`), and this widget provides the zoom, rotation and
click interaction on top of it.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPolygonF,
    QWheelEvent,
)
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
    #: Degrees the plasmid rotates per wheel tick once the sequence is readable.
    _ROTATE_STEP = 12.0
    #: The DNA/protein letters are legible once they reach this many pixels.
    _READABLE_LETTER_PX = 14

    def __init__(self, parent: QWidget | None = None) -> None:
        """
        Create an empty plasmid map.

        :param parent: the parent widget.
        """
        super().__init__(parent)
        self._plasmid: Plasmid | None = None
        self._zoom: float = 1.0
        # Clockwise-from-top rotation of the map (degrees); 0 = no rotation.
        self._rotation: float = 0.0
        # True once fully zoomed in (sequence readable); the wheel then rotates.
        self._rotating: bool = False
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
        # Focus on click/scroll so the Ctrl + / Ctrl - zoom shortcuts reach the widget.
        self.setFocusPolicy(Qt.FocusPolicy.WheelFocus)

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
        self._rotation = 0.0
        self._rotating = False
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

    def rotation(self) -> float:
        """Return the current map rotation in degrees (clockwise from the top)."""
        return self._rotation

    def set_rotation(self, degrees: float) -> None:
        """
        Set the map rotation in degrees (clockwise from the top).

        :param degrees: the rotation in degrees (any value; wrapped to ``0..360``).
        """
        self._rotation = degrees % 360.0
        self.update()

    def is_rotating(self) -> bool:
        """Return whether the map is in rotation mode (fully zoomed in, sequence readable)."""
        return self._rotating

    def reset_view(self) -> None:
        """Reset the view to the overview (zoom back to 1, rotation to zero)."""
        self._zoom = 1.0
        self._rotation = 0.0
        self._rotating = False
        self.update()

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

    # -- Window / rotation geometry -------------------------------------
    #
    # The map can be *magnified* (zoomed in past the overview) and *rotated*. In the
    # overview the whole plasmid is mapped around the circle; once magnified, a
    # contiguous window of the sequence is stretched to fill the circle so the
    # DNA/protein letters are legible. ``rotation`` shifts which window is shown.

    def _magnified(self) -> bool:
        """Whether the map is magnified (zoomed in past the overview)."""
        return self._zoom > 1.0

    def _letter_px(self) -> int:
        """The one-letter ring font size in pixels (grows with zoom for readability)."""
        from primut.gui.theme import scale_factor

        s = scale_factor()
        return max(7, round((8.0 + 8.0 * self._zoom01()) * s))

    def _visible_count(self, radius: float, length: int) -> int:
        """
        Number of residues shown around a ring of the given radius.

        In the overview (zoom <= 1) the whole sequence is mapped (the painting
        decimates dense sequences); once magnified, a contiguous, readable window is
        shown so the letters stay legible.

        :param radius: the ring radius.
        :param length: the sequence length.
        :return: the number of visible residues (1..length, or 0 if empty).
        """
        if length <= 0 or radius <= 0:
            return 0
        if not self._magnified():
            return length
        circumference = 2.0 * math.pi * radius
        min_spacing = float(self._letter_px() + 2)
        return max(1, min(length, int(circumference / min_spacing)))

    def _sequence_visible(self) -> int:
        """Number of plasmid residues in the visible window (sized by the DNA ring)."""
        length = self._plasmid.length if self._plasmid else 1
        if length <= 0:
            return 0
        _cx, _cy, radius = self._centre_and_radius()
        _gene_r, dna_r, _protein_r = self._ring_radii(radius)
        return self._visible_count(dna_r, length)

    def _window_start(self, length: int) -> float:
        """The (fractional) residue at the top (12 o'clock) of the visible window."""
        if length <= 0:
            return 0.0
        return (self._rotation / 360.0 * length) % length

    def _in_window(self, position: float, length: int, visible: int, window_start: float) -> bool:
        """Whether a plasmid position lies within the visible window."""
        if length <= 0 or visible <= 0:
            return False
        return (position - window_start) % length < visible

    def _position_to_angle(self, position: float, length: int, visible: int) -> float:
        """
        Clockwise-from-top angle (radians) of a position under the current window.

        In the overview (visible == length) this is the standard full-circle mapping
        with the rotation offset; when magnified it stretches the visible window to
        fill the circle.

        :param position: the 0-based (possibly fractional) position.
        :param length: the sequence length.
        :param visible: the number of visible residues in the window.
        :return: the angle in radians, clockwise from the top.
        """
        if length <= 0 or visible <= 0:
            return 0.0
        rel = (position - self._window_start(length)) % length
        return rel / visible * 2.0 * math.pi

    def _position_to_point(self, position: int, cx: float, cy: float, radius: float) -> QPointF:
        """
        Map a 0-based sequence position to a point on the circle.

        Position 0 is at the top (12 o'clock) and increases clockwise. When the map is
        rotated or magnified, the position is mapped under the current window.

        :param position: the 0-based sequence position.
        :param cx: circle centre x.
        :param cy: circle centre y.
        :param radius: the circle radius.
        :return: the point on the circle.
        """
        length = self._plasmid.length if self._plasmid else 1
        if length <= 0:
            return QPointF(cx, cy)
        visible = self._sequence_visible()
        if visible <= 0:
            return QPointF(cx, cy)
        angle = self._position_to_angle(position, length, visible)
        x = cx + radius * math.sin(angle)
        y = cy - radius * math.cos(angle)
        return QPointF(x, y)

    def _point_to_position(self, px: float, py: float, cx: float, cy: float, radius: float) -> int:
        """
        Map a pixel to a 0-based sequence position (clockwise from the top).

        :param px: the x coordinate.
        :param py: the y coordinate.
        :param cx: circle centre x.
        :param cy: circle centre y.
        :param radius: the circle radius (unused except for context).
        :return: the 0-based sequence position.
        """
        length = self._plasmid.length if self._plasmid else 1
        if length <= 0:
            return 0
        angle = math.atan2(px - cx, -(py - cy))  # clockwise from the top
        if angle < 0:
            angle += 2.0 * math.pi
        visible = self._sequence_visible()
        if visible <= 0:
            return 0
        window_start = self._window_start(length)
        position = (window_start + angle / (2.0 * math.pi) * visible) % length
        return round(position) % length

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

    def _step_zoom(self, factor: float) -> None:
        """Zoom the periphery by ``factor``, clamped to the zoom bounds."""
        self._zoom = min(self._MAX_ZOOM, max(self._MIN_ZOOM, self._zoom * factor))
        self._rotating = self._zoom >= self._MAX_ZOOM
        self.update()

    def _step_rotation(self, degrees: float) -> None:
        """Rotate the plasmid by ``degrees`` (clockwise positive)."""
        self._rotation = (self._rotation + degrees) % 360.0
        self.update()

    def wheelEvent(self, event: QWheelEvent) -> None:
        """
        Rotate the plasmid with the scroll wheel; zoom the periphery with Shift+wheel.

        Scrolling the wheel (no modifier) rotates the plasmid clockwise (scroll up) or
        counter-clockwise (scroll down). Holding **Shift** while scrolling zooms the
        periphery in (scroll up) or out (scroll down). Double-click resets the view.
        """
        if self._plasmid is None:
            return
        steps = event.angleDelta().y()
        if steps == 0:
            return
        direction = 1.0 if steps > 0 else -1.0
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self._step_zoom(self._ZOOM_STEP if direction > 0 else 1.0 / self._ZOOM_STEP)
        else:
            self._step_rotation(direction * self._ROTATE_STEP)
        event.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """
        Zoom the periphery with the Ctrl+plus / Ctrl+minus keyboard shortcuts.

        ``Ctrl +`` (or ``Ctrl =``) zooms in; ``Ctrl -`` (or ``Ctrl _``) zooms out.
        Other keys are passed on to the base class.
        """
        if self._plasmid is not None and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if event.key() in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
                self._step_zoom(self._ZOOM_STEP)
                event.accept()
                return
            if event.key() in (Qt.Key.Key_Minus, Qt.Key.Key_Underscore):
                self._step_zoom(1.0 / self._ZOOM_STEP)
                event.accept()
                return
        super().keyPressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        """Double-click resets the view (zoom to the overview, rotation to zero)."""
        if self._plasmid is None:
            return
        self.reset_view()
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
        # Inner arc: the translated protein sequence (one-letter codes). Each amino acid
        # is placed under its three codon bases (the highlighted gene's start in the DNA).
        if self._gene_protein:
            gene_start = self._selected_gene[0] if self._selected_gene is not None else 0
            self._paint_sequence_ring(
                painter,
                cx,
                cy,
                protein_r,
                self._gene_protein,
                is_protein=True,
                dna=self._plasmid.sequence,
                gene_start=gene_start,
            )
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

    def _paint_arc_span(
        self,
        painter: QPainter,
        cx: float,
        cy: float,
        radius: float,
        start: int,
        end: int,
        color: str,
        width: float,
        label: str = "",
        label_radius: float = 1.14,
        bold: bool = False,
    ) -> None:
        """
        Draw a plasmid position range ``[start, end)`` as an arc, clipped to the window.

        The range is sampled into small segments and only the segments inside the
        current (rotated, magnified) window are drawn, so feature arcs stay aligned
        with the sequence ring and features outside the window are hidden.

        :param painter: the target painter.
        :param cx: circle centre x.
        :param cy: circle centre y.
        :param radius: the ring radius to draw on.
        :param start: the 0-based start of the range.
        :param end: the 0-based (exclusive) end of the range.
        :param color: the arc colour (a hex string).
        :param width: the arc pen width in pixels.
        :param label: an optional label drawn at the arc midpoint.
        :param label_radius: the label radius as a multiple of ``radius``.
        :param bold: whether to draw the label in bold.
        """
        length = self._plasmid.length if self._plasmid else 0
        if length <= 0:
            return
        visible = self._sequence_visible()
        if visible <= 0:
            return
        window_start = self._window_start(length)
        span_len = (end - start) % length
        if span_len <= 0:
            span_len = length
        n = max(16, min(240, int(span_len / 2)))
        painter.setPen(QPen(QColor(color), width))
        prev: QPointF | None = None
        for i in range(n + 1):
            pos = (start + span_len * i / n) % length
            if not self._in_window(pos, length, visible, window_start):
                prev = None
                continue
            angle = self._position_to_angle(pos, length, visible)
            point = QPointF(cx + radius * math.sin(angle), cy - radius * math.cos(angle))
            if prev is not None:
                painter.drawLine(prev, point)
            prev = point
        if label and span_len >= 8 and self._zoom >= 0.8:
            mid = (start + span_len / 2) % length
            if self._in_window(mid, length, visible, window_start):
                mid_angle = self._position_to_angle(mid, length, visible)
                from primut.gui.theme import scale_factor

                font = QFont()
                font.setPointSize(max(7, round(8 * scale_factor())))
                if bold:
                    font.setBold(True)
                painter.setFont(font)
                painter.setPen(QColor(color))
                lx = cx + radius * label_radius * math.sin(mid_angle)
                ly = cy - radius * label_radius * math.cos(mid_angle)
                painter.drawText(int(lx - 50), int(ly - 8), 100, 16, Qt.AlignmentFlag.AlignCenter, label)

    def _paint_features(self, painter: QPainter, cx: float, cy: float, radius: float) -> None:
        """Draw the annotated gene features as arcs on the outer ring, with labels."""
        if self._plasmid is None:
            return
        feature_radius = radius  # the outer (gene) ring
        for feature in self._plasmid.features:
            color = _FEATURE_COLORS.get(feature.feature_type, _DEFAULT_FEATURE_COLOR)
            self._paint_arc_span(
                painter,
                cx,
                cy,
                feature_radius,
                feature.start,
                feature.end,
                color,
                max(4.0, radius * 0.05),
                label=feature.name,
                label_radius=1.14,
            )

    def _paint_sequence_ring(
        self,
        painter: QPainter,
        cx: float,
        cy: float,
        radius: float,
        sequence: str,
        *,
        is_protein: bool,
        dna: str | None = None,
        gene_start: int = 0,
    ) -> None:
        """
        Draw a one-letter sequence ring (DNA or protein) at a given radius.

        Each residue is drawn as a small **trapezoid** oriented along the circle (its
        long edge follows the ring's tangent, so the letters read around the ring) and
        coloured with the alignment colour scheme (:meth:`set_alignment_scheme`) — the
        nucleotide palette for ``is_protein=False`` and the amino-acid palette for
        ``is_protein=True`` — so the ring uses the same colour language as the
        variant-alignment view. Letters are decimated (one per ``step`` residues) when
        the ring is dense so they stay legible and never overlap. Position 0 is at the
        top and the ring runs clockwise.

        For the protein ring (``is_protein=True``) with ``dna`` and ``gene_start``
        given, each amino-acid letter is placed **under the three codon bases** that
        encode it: amino-acid ``i`` sits at the DNA position ``gene_start + 3*i + 1.5``
        (the centre of its codon), so the protein ring reads in frame with the DNA ring.

        :param painter: the target painter.
        :param cx: circle centre x.
        :param cy: circle centre y.
        :param radius: the ring radius.
        :param sequence: the one-letter sequence to render.
        :param is_protein: whether the sequence is a protein (amino-acid palette) or
            a nucleotide sequence (base palette).
        :param dna: the full plasmid DNA (only used for protein codon alignment).
        :param gene_start: the 0-based DNA start of the highlighted gene (protein only).
        """
        length = len(sequence)
        if length == 0 or radius <= 0:
            return
        # Letters grow with zoom (the band widens) until the sequence is legible.
        letter_px = self._letter_px()
        # The visible window: in the overview the whole sequence (decimated if dense);
        # once magnified, a contiguous, readable window stretched to fill the circle.
        visible = self._visible_count(radius, length)
        if visible <= 0:
            return
        window_start = int(self._window_start(length)) % length
        per_res_px = 2.0 * math.pi * radius / visible
        # Minimum pixels between two drawn letters so they never overlap.
        min_spacing_px = max(8.0, letter_px + 2.0)
        step = max(1, int(min_spacing_px / per_res_px)) if per_res_px > 0 else visible
        # Trapezoid dimensions: a radial height that fits the letter, and a tangent
        # width that fits the letter and never overlaps its neighbours.
        height = max(letter_px + 4, 10)
        width = max(letter_px + 4, min(int(per_res_px * step) - 2, int(min_spacing_px + 2)))
        dtheta = (width / 2.0) / radius
        r_out = radius + height / 2.0
        r_in = radius - height / 2.0
        font = QFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        font.setPixelSize(letter_px)
        if is_protein:
            font.setBold(True)
        painter.setFont(font)
        scheme = self._alignment_scheme
        plasmid_len = self._plasmid.length if self._plasmid else 0
        codon_align = is_protein and dna is not None and plasmid_len > 0
        # Draw the window's residues (window_start .. +visible), decimated by `step` so
        # they never overlap; slot i sits at angle i/visible around the circle.
        for i in range(0, visible, step):
            residue = sequence[(window_start + i) % length]
            bg = get_alignment_color(residue, scheme, is_protein=is_protein)
            fg = alignment_text_color(residue, scheme, is_protein=is_protein)
            if codon_align:
                # Amino-acid i is encoded by DNA bases [gene_start+3i, +3i+1, +3i+2];
                # centre the letter under the codon (position gene_start + 3i + 1.5).
                dna_pos = (gene_start + 3 * i + 1.5) % plasmid_len
                angle = self._position_to_angle(dna_pos, plasmid_len, self._sequence_visible())
            else:
                angle = i / visible * 2.0 * math.pi
            centre = QPointF(cx + radius * math.sin(angle), cy - radius * math.cos(angle))
            a_l = angle - dtheta
            a_r = angle + dtheta
            poly = QPolygonF(
                [
                    QPointF(cx + r_out * math.sin(a_l), cy - r_out * math.cos(a_l)),
                    QPointF(cx + r_out * math.sin(a_r), cy - r_out * math.cos(a_r)),
                    QPointF(cx + r_in * math.sin(a_r), cy - r_in * math.cos(a_r)),
                    QPointF(cx + r_in * math.sin(a_l), cy - r_in * math.cos(a_l)),
                ]
            )
            # A small coloured trapezoid (the residue's alignment colour) with the
            # one-letter code on top — the same colour language as the alignment view.
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(bg))
            painter.drawPolygon(poly)
            painter.setPen(QColor(fg))
            painter.drawText(
                QRectF(centre.x() - width / 2, centre.y() - height / 2, width, height),
                Qt.AlignmentFlag.AlignCenter,
                residue,
            )

    def _paint_inserted_gene(self, painter: QPainter, cx: float, cy: float, radius: float) -> None:
        """Draw the inserted gene as a coloured arc with a label (result mode)."""
        if self._plasmid is None or self._inserted_gene is None:
            return
        start, end, color, label = self._inserted_gene
        length = self._plasmid.length
        if length == 0 or end <= start:
            return
        # On the outer (gene) ring, clipped to the (rotated, magnified) window.
        self._paint_arc_span(
            painter, cx, cy, radius, start, end, color, max(6.0, radius * 0.07), label=label, label_radius=1.22
        )

    def _paint_selected_gene(self, painter: QPainter, cx: float, cy: float, radius: float) -> None:
        """Draw the selected gene (a feature already on the plasmid) as a bold arc."""
        if self._plasmid is None or self._selected_gene is None:
            return
        start, end, color, label = self._selected_gene
        length = self._plasmid.length
        if length == 0 or end <= start:
            return
        # A thick, saturated arc on the outer (gene) ring, clipped to the window.
        self._paint_arc_span(
            painter, cx, cy, radius, start, end, color, max(8.0, radius * 0.09), label=f"◉ {label}", label_radius=1.24
        )

    def _paint_origin_tick(self, painter: QPainter, cx: float, cy: float, radius: float) -> None:
        """Draw a tick at position 0 so the origin is visible (only when in the window)."""
        if self._plasmid is None:
            return
        length = self._plasmid.length
        visible = self._sequence_visible()
        if visible <= 0 or not self._in_window(0, length, visible, self._window_start(length)):
            return
        pen = QPen(QColor("#ECEFF1"), 1.5)
        painter.setPen(pen)
        top = self._position_to_point(0, cx, cy, radius)
        painter.drawLine(QPointF(cx, cy - radius - 6), top)

    def _paint_insertion_marker(self, painter: QPainter, cx: float, cy: float, radius: float) -> None:
        """Draw a marker (line + dot) at the insertion position with the selected base."""
        if self._plasmid is None or self._insertion is None:
            return
        length = self._plasmid.length
        visible = self._sequence_visible()
        if visible <= 0 or not self._in_window(self._insertion, length, visible, self._window_start(length)):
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
        angle = self._position_to_angle(self._insertion, length, visible)
        label_point = QPointF(cx + radius * 1.24 * math.sin(angle), cy - radius * 1.24 * math.cos(angle))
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
