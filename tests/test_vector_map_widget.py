"""Tests for the zoomable circular VectorMapWidget (position↔pixel + interaction)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication

from primut.core.vector_map import Plasmid
from primut.gui.vector_map_widget import VectorMapWidget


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
    w = VectorMapWidget()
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
    w = VectorMapWidget()
    w.set_plasmid(_plasmid())
    w.resize(300, 300)
    qapp.processEvents()
    cx, cy, base = w._centre_and_radius()
    point = w._position_to_point(0, cx, cy, base)
    assert point.x() == cx
    assert point.y() < cy  # above centre (top)


def test_position_25_is_at_right(qapp) -> None:
    """Position length/4 (a quarter) is at the right (3 o'clock)."""
    w = VectorMapWidget()
    w.set_plasmid(_plasmid())
    w.resize(300, 300)
    qapp.processEvents()
    cx, cy, base = w._centre_and_radius()
    point = w._position_to_point(25, cx, cy, base)
    assert point.x() > cx  # right of centre
    assert point.y() == cy


def test_click_emits_selected_position(qapp) -> None:
    """A click on the backbone emits position_selected with the clicked position."""
    w = VectorMapWidget()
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
    w = VectorMapWidget()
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
    w = VectorMapWidget()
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
