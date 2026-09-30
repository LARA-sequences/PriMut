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
    """Wheel zoom keeps the factor within [min, max]."""
    w = PlasmidMapWidget()
    w.set_plasmid(_plasmid())
    w.resize(300, 300)
    qapp.processEvents()
    from PySide6.QtCore import QPoint
    from PySide6.QtCore import Qt as _Qt

    def _wheel(angle_y: int) -> QWheelEvent:
        return QWheelEvent(
            QPointF(150, 150),
            QPointF(150, 150),
            QPoint(0, 0),
            QPoint(0, angle_y),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            _Qt.ScrollPhase.NoScrollPhase,
            False,
        )

    # Zoom in a lot (positive angle delta).
    for _ in range(40):
        w.wheelEvent(_wheel(-120))
    assert w.zoom_factor() <= w._MAX_ZOOM + 1e-6
    # Zoom out a lot (negative angle delta).
    for _ in range(80):
        w.wheelEvent(_wheel(120))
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
