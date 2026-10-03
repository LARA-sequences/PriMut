"""Tests for the zoomable circular PlasmidMapWidget (position↔pixel + interaction)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication

from primut.core.plasmid_map import Plasmid
from primut.gui.plasmid_map_widget import PlasmidMapWidget


@pytest.fixture
def qapp() -> QApplication:
    """Create (or reuse) a single offscreen QApplication for the tests."""
    app = QApplication.instance() or QApplication([])
    return app


def _plasmid() -> Plasmid:
    """A 100 bp circular plasmid with one feature."""
    return Plasmid(name="TEST", sequence="A" * 100, is_circular=True, features=[])


def test_position_roundtrip(qapp) -> None:
    """position→point→position returns the original position."""
    w = PlasmidMapWidget()
    w.set_plasmid(_plasmid())
    w.resize(300, 300)
    qapp.processEvents()
    cx, cy, base = w._centre_and_radius()
    for pos in (0, 25, 50, 75, 99):
        point = w._position_to_point(pos, cx, cy, base)
        back = w._point_to_position(point.x(), point.y(), cx, cy, base)
        assert abs(back - pos) <= 1, f"pos {pos} -> {point} -> {back}"


def test_position_zero_is_at_top(qapp) -> None:
    """Position 0 is at the top of the circle (12 o'clock)."""
    w = PlasmidMapWidget()
    w.set_plasmid(_plasmid())
    w.resize(300, 300)
    qapp.processEvents()
    cx, cy, base = w._centre_and_radius()
    point = w._position_to_point(0, cx, cy, base)
    assert point.x() == cx
    assert point.y() < cy  # above centre (top)


def test_position_25_is_at_right(qapp) -> None:
    """Position length/4 (a quarter) is at the right (3 o'clock)."""
    w = PlasmidMapWidget()
    w.set_plasmid(_plasmid())
    w.resize(300, 300)
    qapp.processEvents()
    cx, cy, base = w._centre_and_radius()
    point = w._position_to_point(25, cx, cy, base)
    assert point.x() > cx  # right of centre
    assert point.y() == cy


def test_click_emits_selected_position(qapp) -> None:
    """A click on the backbone emits position_selected with the clicked position."""
    w = PlasmidMapWidget()
    w.set_plasmid(_plasmid())
    w.resize(300, 300)
    qapp.processEvents()
    cx, cy, base = w._centre_and_radius()
    received: list[int] = []
    w.position_selected.connect(lambda p: received.append(p))
    # Click at the right of the circle (position 25).
    point = w._position_to_point(25, cx, cy, base)
    event = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        QPointF(point.x(), point.y()),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    w.mousePressEvent(event)
    qapp.processEvents()
    assert received == [25]
    assert w.insertion_position() == 25


def test_zoom_stays_within_bounds(qapp) -> None:
    """Shift+wheel zoom keeps the factor within [min, max]."""
    w = PlasmidMapWidget()
    w.set_plasmid(_plasmid())
    w.resize(300, 300)
    qapp.processEvents()
    from PySide6.QtCore import QPoint
    from PySide6.QtCore import Qt as _Qt

    def _shift_wheel(angle_y: int) -> QWheelEvent:
        return QWheelEvent(
            QPointF(150, 150),
            QPointF(150, 150),
            QPoint(0, 0),
            QPoint(0, angle_y),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.ShiftModifier,
            _Qt.ScrollPhase.NoScrollPhase,
            False,
        )

    # Zoom in a lot (Shift+wheel).
    for _ in range(40):
        w.wheelEvent(_shift_wheel(-120))
    assert w.zoom_factor() <= w._MAX_ZOOM + 1e-6
    # Zoom out a lot (Shift+wheel).
    for _ in range(80):
        w.wheelEvent(_shift_wheel(120))
    assert w.zoom_factor() >= w._MIN_ZOOM - 1e-6


def test_no_plasmid_is_non_interactive(qapp) -> None:
    """Without a plasmid, the widget does not emit on click and shows a hint."""
    w = PlasmidMapWidget()
    w.resize(300, 300)
    qapp.processEvents()
    received: list[int] = []
    w.position_selected.connect(lambda p: received.append(p))
    event = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        QPointF(150, 150),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    w.mousePressEvent(event)
    assert received == []
    assert w.insertion_position() is None


def test_show_bases_toggle(qapp) -> None:
    """set_show_bases toggles the flag and triggers a repaint."""
    w = PlasmidMapWidget()
    w.set_plasmid(_plasmid())
    assert w.show_bases() is False
    w.set_show_bases(True)
    assert w.show_bases() is True
    w.set_show_bases(False)
    assert w.show_bases() is False


def test_bases_render_when_zoomed(qapp) -> None:
    """With bases enabled, a zoomed-in render shows base/number text pixels."""
    w = PlasmidMapWidget()
    w.set_plasmid(_plasmid())
    w.set_show_bases(True)
    w.resize(400, 400)
    # Zoom in so per-base arc is wide enough to draw the letters.
    w._zoom = 4.0
    qapp.processEvents()
    img = w.grab().toImage()
    # The base letters / numbers are drawn in muted grey tones; count non-background
    # pixels to confirm text was painted (a plain backbone would have far fewer).
    non_bg = 0
    for x in range(0, img.width(), 2):
        for y in range(0, img.height(), 2):
            c = img.pixelColor(x, y)
            # Background is the window colour; text is a distinct grey.
            if not (c.red() > 230 and c.green() > 230 and c.blue() > 230) and not (
                c.red() < 30 and c.green() < 30 and c.blue() < 30
            ):
                non_bg += 1
    assert non_bg > 50, f"expected base/number text pixels, found {non_bg}"


# Classic base palette (ResidueColorScheme.CLASSIC) — the DNA ring's colours.
_BASE_COLORS = {"A": (0x2E, 0xCC, 0x71), "C": (0x34, 0x98, 0xDB), "G": (0xF1, 0xC4, 0x0F), "T": (0xE7, 0x4C, 0x3C)}


def _ring_color_pixels(img, colors: dict[str, tuple[int, int, int]], tol: int = 40) -> int:
    """Count pixels close to any of the given ring colours (antialiasing tolerant)."""
    n = 0
    for x in range(0, img.width(), 2):
        for y in range(0, img.height(), 2):
            c = img.pixelColor(x, y)
            for r, g, b in colors.values():
                if abs(c.red() - r) <= tol and abs(c.green() - g) <= tol and abs(c.blue() - b) <= tol:
                    n += 1
                    break
    return n


def test_dna_ring_visible_on_large_plasmid(qapp) -> None:
    """A realistic 5 kb plasmid still shows DNA letters on the circle (decimated)."""
    from primut.core.plasmid_map import Plasmid as _P

    # A 5000 bp plasmid: per-base arc is tiny, so the DNA ring is decimated to a
    # legible subset — but it is always drawn, in the base-palette colours.
    w = PlasmidMapWidget()
    w.set_plasmid(_P(name="BIG", sequence="ACGT" * 1250, is_circular=True))
    w.set_show_bases(True)
    w.resize(600, 600)
    qapp.processEvents()
    img = w.grab().toImage()
    assert _ring_color_pixels(img, _BASE_COLORS) > 40, "DNA ring should be visible on a large plasmid"


def test_dna_ring_visible_when_zoomed_out(qapp) -> None:
    """Even zoomed out, the DNA ring is drawn (decimated), never empty."""
    w = PlasmidMapWidget()
    w.set_plasmid(_plasmid())
    w.set_show_bases(True)
    w.resize(600, 600)
    w._zoom = 0.6
    qapp.processEvents()
    img = w.grab().toImage()
    assert _ring_color_pixels(img, _BASE_COLORS) > 10, "DNA ring should still be drawn when zoomed out"


def test_gene_protein_ring_state(qapp) -> None:
    """set_gene_protein stores the protein; set_plasmid clears it."""
    w = PlasmidMapWidget()
    w.set_plasmid(_plasmid())
    assert w.gene_protein() == ""
    w.set_gene_protein("MKTLP")
    assert w.gene_protein() == "MKTLP"
    # set_plasmid resets the protein ring.
    w.set_plasmid(_plasmid())
    assert w.gene_protein() == ""


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    """Convert a ``#rrggbb`` string to an ``(r, g, b)`` tuple."""
    return (int(hex_color[1:3], 16), int(hex_color[3:5], 16), int(hex_color[5:7], 16))


def test_gene_protein_ring_is_drawn(qapp) -> None:
    """The protein ring is painted with the alignment-scheme colour for its residues."""
    from primut.gui.alignment_colors import AlignmentColorScheme, get_alignment_color

    w = PlasmidMapWidget()
    w.set_plasmid(_plasmid())
    w.set_alignment_scheme(AlignmentColorScheme.RESIDUE)
    w.set_gene_protein("M" * 40)  # all methionine → a single, distinctive colour
    w.set_show_bases(True)
    w.resize(500, 500)
    qapp.processEvents()
    img = w.grab().toImage()
    expected = _hex_to_rgb(get_alignment_color("M", AlignmentColorScheme.RESIDUE, is_protein=True))
    match = _ring_color_pixels(img, {"M": expected}, tol=30)
    assert match > 30, f"expected methionine-coloured protein-ring pixels, found {match}"


def test_ring_layout_order(qapp) -> None:
    """The rings are ordered outer=gene, middle=DNA, inner=protein at any zoom."""
    w = PlasmidMapWidget()
    w.set_plasmid(_plasmid())
    w.resize(500, 500)
    qapp.processEvents()
    _cx, _cy, radius = w._centre_and_radius()
    for zoom in (0.6, 1.0, 2.0, 4.0, 6.0):
        w._zoom = zoom
        gene_r, dna_r, protein_r = w._ring_radii(radius)
        assert gene_r > dna_r > protein_r, f"ring order wrong at zoom {zoom}"


def test_zoom_keeps_rings_in_view(qapp) -> None:
    """Zoom magnifies the arc band but never pushes the outer ring off-screen."""
    w = PlasmidMapWidget()
    w.set_plasmid(_plasmid())
    w.resize(500, 500)
    qapp.processEvents()
    _cx, _cy, radius = w._centre_and_radius()
    for zoom in (w._MIN_ZOOM, 1.0, w._MAX_ZOOM):
        w._zoom = zoom
        gene_r, _dna_r, protein_r = w._ring_radii(radius)
        assert gene_r <= radius + 1e-6, f"outer ring leaves the view at zoom {zoom}"
        assert protein_r > 0, f"inner ring collapses at zoom {zoom}"


def test_dna_ring_uses_base_palette(qapp) -> None:
    """The DNA ring colours come from the nucleotide (base) palette, not the protein one."""
    from primut.gui.alignment_colors import AlignmentColorScheme, get_alignment_color

    w = PlasmidMapWidget()
    # A DNA sequence made only of cytosines → the whole DNA ring is the C base colour.
    w.set_plasmid(Plasmid(name="C", sequence="C" * 100, is_circular=True, features=[]))
    w.set_alignment_scheme(AlignmentColorScheme.RESIDUE)
    w.set_show_bases(True)
    w.resize(500, 500)
    qapp.processEvents()
    img = w.grab().toImage()
    expected = _hex_to_rgb(get_alignment_color("C", AlignmentColorScheme.RESIDUE, is_protein=False))
    assert _ring_color_pixels(img, {"C": expected}, tol=30) > 30, "DNA ring should use the base palette"


def test_alignment_scheme_get_set(qapp) -> None:
    """The alignment scheme is stored, and the rings recolor to match it."""
    from primut.gui.alignment_colors import AlignmentColorScheme, get_alignment_color

    w = PlasmidMapWidget()
    assert w.alignment_scheme() is AlignmentColorScheme.RESIDUE  # default
    # Monochrome uses grey base colours, clearly distinct from the classic palette.
    w.set_alignment_scheme(AlignmentColorScheme.MONOCHROME)
    assert w.alignment_scheme() is AlignmentColorScheme.MONOCHROME
    w.set_plasmid(Plasmid(name="C", sequence="C" * 100, is_circular=True, features=[]))
    w.set_show_bases(True)
    w.resize(500, 500)
    qapp.processEvents()
    img = w.grab().toImage()
    expected = _hex_to_rgb(get_alignment_color("C", AlignmentColorScheme.MONOCHROME, is_protein=False))
    assert _ring_color_pixels(img, {"C": expected}, tol=25) > 30, "ring should recolor to the new scheme"


def test_inserted_gene_arc_set_and_clear(qapp) -> None:
    """set_inserted_gene stores the arc bounds; clear_inserted_gene removes them."""
    w = PlasmidMapWidget()
    w.set_plasmid(_plasmid())
    assert w.inserted_gene() is None
    w.set_inserted_gene(20, 55, "#4CAF50", "myGene")
    assert w.inserted_gene() == (20, 55, "#4CAF50", "myGene")
    w.clear_inserted_gene()
    assert w.inserted_gene() is None
    # set_plasmid also clears the arc.
    w.set_inserted_gene(0, 10, "#4CAF50", "g")
    w.set_plasmid(_plasmid())
    assert w.inserted_gene() is None


def test_inserted_gene_arc_is_drawn(qapp) -> None:
    """The inserted-gene arc is painted in its colour (result mode)."""
    w = PlasmidMapWidget()
    w.set_plasmid(_plasmid())
    w.set_inserted_gene(20, 55, "#4CAF50", "myGene")
    w.resize(400, 400)
    qapp.processEvents()
    img = w.grab().toImage()
    green = 0
    for x in range(0, img.width(), 2):
        for y in range(0, img.height(), 2):
            c = img.pixelColor(x, y)
            if abs(c.red() - 0x4C) < 50 and abs(c.green() - 0xAF) < 50 and abs(c.blue() - 0x50) < 50:
                green += 1
    assert green > 50, f"expected green arc pixels, found {green}"


def test_selected_base_marker_drawn(qapp) -> None:
    """The insertion marker (accent colour) is painted when a position is set."""
    w = PlasmidMapWidget()
    w.set_plasmid(_plasmid())
    w.set_show_bases(True)
    w.set_insertion_position(10)
    w.resize(400, 400)
    qapp.processEvents()
    img = w.grab().toImage()
    accent = 0
    for x in range(0, img.width(), 2):
        for y in range(0, img.height(), 2):
            c = img.pixelColor(x, y)
            if abs(c.red() - 0x3B) < 40 and abs(c.green() - 0x82) < 40 and abs(c.blue() - 0xF6) < 40:
                accent += 1
    assert accent > 20, f"expected accent marker pixels, found {accent}"


def _wheel(qapp, w, angle_y: int, shift: bool = False) -> None:
    """Send a vertical wheel event to ``w`` (optionally with Shift held, to zoom)."""
    from PySide6.QtCore import QPoint

    modifier = Qt.KeyboardModifier.ShiftModifier if shift else Qt.KeyboardModifier.NoModifier
    ev = QWheelEvent(
        QPointF(150, 150),
        QPointF(150, 150),
        QPoint(0, 0),
        QPoint(0, angle_y),
        Qt.MouseButton.NoButton,
        modifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    w.wheelEvent(ev)
    qapp.processEvents()


def test_zoom_magnifies_sequence_window(qapp) -> None:
    """Zooming in past the overview magnifies the sequence window (fewer, bigger residues)."""
    w = PlasmidMapWidget()
    w.set_plasmid(_plasmid())  # 100 bp
    w.resize(400, 400)
    qapp.processEvents()
    overview = w._sequence_visible()
    assert overview == 100  # the whole plasmid is mapped in the overview
    overview_letter = w._letter_px()
    w._zoom = 4.0  # magnified
    magnified = w._sequence_visible()
    assert magnified < overview, "magnified view shows a smaller, readable window of residues"
    assert w._letter_px() > overview_letter, "letters grow as the map is magnified"


def test_wheel_rotates_and_shift_wheel_zooms(qapp) -> None:
    """Plain wheel rotates the plasmid; Shift+wheel zooms the periphery in/out."""
    w = PlasmidMapWidget()
    w.set_plasmid(_plasmid())
    w.resize(300, 300)
    qapp.processEvents()
    # Plain wheel: rotates clockwise (zoom stays put), even at the overview.
    r0 = w.rotation()
    _wheel(qapp, w, 120)
    assert abs(w.rotation() - (r0 + PlasmidMapWidget._ROTATE_STEP) % 360.0) < 1e-6
    assert w.zoom_factor() == 1.0
    # Plain wheel down: rotates counter-clockwise.
    r1 = w.rotation()
    _wheel(qapp, w, -120)
    assert abs(w.rotation() - (r1 - PlasmidMapWidget._ROTATE_STEP) % 360.0) < 1e-6
    # Shift+wheel up (positive angle delta): zooms in.
    z0 = w.zoom_factor()
    _wheel(qapp, w, 120, shift=True)
    assert w.zoom_factor() > z0
    assert w.rotation() == r0  # rotation unchanged by the zoom
    # Shift+wheel down (negative angle delta): zooms out (back toward the overview).
    z1 = w.zoom_factor()
    _wheel(qapp, w, -120, shift=True)
    assert w.zoom_factor() < z1


def test_ctrl_keys_zoom(qapp) -> None:
    """Ctrl+plus zooms in and Ctrl+minus zooms out (keyboard shortcuts)."""
    from PySide6.QtGui import QKeyEvent

    w = PlasmidMapWidget()
    w.set_plasmid(_plasmid())
    w.resize(300, 300)
    qapp.processEvents()

    def _key(key: int) -> QKeyEvent:
        return QKeyEvent(
            QEvent.Type.KeyPress,
            key,
            Qt.KeyboardModifier.ControlModifier,
            "",
            False,
            False,
        )

    z0 = w.zoom_factor()
    w.keyPressEvent(_key(Qt.Key.Key_Plus))
    assert w.zoom_factor() > z0, "Ctrl+plus should zoom in"
    z1 = w.zoom_factor()
    w.keyPressEvent(_key(Qt.Key.Key_Minus))
    assert w.zoom_factor() < z1, "Ctrl+minus should zoom out"


def test_rotation_shifts_the_visible_window(qapp) -> None:
    """Rotating the map shifts which residues sit in the visible window."""
    w = PlasmidMapWidget()
    w.set_plasmid(_plasmid())  # 100 bp
    w.resize(400, 400)
    qapp.processEvents()
    w._zoom = PlasmidMapWidget._MAX_ZOOM  # magnified so the window is shorter than the plasmid
    ws0 = w._window_start(100)
    w.set_rotation(90.0)
    ws1 = w._window_start(100)
    assert abs(ws1 - ws0) > 1.0, "rotation should shift the visible window"
    # A fixed position's angle moves with the rotation.
    a0 = w._position_to_angle(5, 100, w._sequence_visible())
    w.set_rotation(180.0)
    a1 = w._position_to_angle(5, 100, w._sequence_visible())
    assert abs(a1 - a0) > 0.5


def test_double_click_resets_view(qapp) -> None:
    """Double-click resets the zoom and rotation back to the overview."""
    w = PlasmidMapWidget()
    w.set_plasmid(_plasmid())
    w.resize(300, 300)
    qapp.processEvents()
    w._zoom = 3.0
    w._rotation = 120.0
    w._rotating = True
    ev = QMouseEvent(
        QEvent.Type.MouseButtonDblClick,
        QPointF(150, 150),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    w.mouseDoubleClickEvent(ev)
    qapp.processEvents()
    assert w.zoom_factor() == 1.0
    assert w.rotation() == 0.0
    assert not w.is_rotating()
    assert w._sequence_visible() == 100  # back to the full-plasmid overview


def test_paint_trapeze_bases_and_codon_alignment(qapp) -> None:
    """The map paints (trapeze bases + codon-aligned protein) at various zoom levels."""
    from primut.core.plasmid_map import PlasmidFeature

    # A plasmid with a CDS whose protein can be shown codon-aligned with the DNA.
    cds = "ATG" + "GAA" * 8 + "TAA"  # 30 bp → 8 codons (M + 8×E + stop → 9 residues)
    backbone = "ACGT" * 30
    seq = backbone[:20] + cds + backbone[20 + 30 :]
    feature = PlasmidFeature(name="gfp", start=20, end=50, feature_type="CDS", strand=1, location="21..50")
    plasmid = Plasmid(name="PG", sequence=seq, is_circular=True, features=[feature])
    w = PlasmidMapWidget()
    w.set_plasmid(plasmid)
    w.set_show_bases(True)
    w.set_selected_gene(20, 50, "#4CAF50", "gfp")
    w.set_gene_protein("MEEEEEEEE")  # 9 residues (M + 8×E)
    w.resize(400, 400)
    qapp.processEvents()
    # Paint at the overview and fully zoomed in (the trapeze + codon paths must not crash).
    pixmap_overview = w.grab()
    assert pixmap_overview is not None
    assert not pixmap_overview.isNull()
    w._zoom = PlasmidMapWidget._MAX_ZOOM
    w._rotating = True
    qapp.processEvents()
    pixmap_zoomed = w.grab()
    assert pixmap_zoomed is not None
    assert not pixmap_zoomed.isNull()
