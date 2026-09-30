"""
Shared Qt widgets and helpers for the PriMut GUI.

All widgets are ``PySide6`` (Qt 6) based. Every widget that conveys status
information pairs colour with a text label, badge, or border/pattern cue, so no
information is ever carried by colour alone (see the specification §5A.3).
Background work runs in a ``QThread`` and posts results back to the GUI thread
via Qt signals, so the main thread never blocks and is always safe.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QRectF, QSize, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

if TYPE_CHECKING:
    from primut.gui.theme import ColorPalette


def svg_icon_pixmap(svg: str, size: int, color: str) -> QPixmap:
    """
    Render an SVG (with a single-colour placeholder) into a ``QPixmap``.

    The ``{c}`` placeholder in the SVG is replaced with the requested colour so
    the icon matches the current palette. This gives reliable, crisp icons that
    don't depend on the system font having a particular glyph.

    :param svg: the SVG source (may contain ``{c}`` for the fill/stroke colour).
    :param size: the rendered square size in pixels.
    :param color: the hex colour to use for the icon strokes/fills.
    :return: the rendered pixmap (transparent background).
    """
    source = svg.replace("{c}", color)
    renderer = QSvgRenderer(source.encode("utf-8"))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter, QRectF(0, 0, size, size))
    painter.end()
    return pixmap


#: A simple "home" glyph (house outline) as SVG.
_HOME_SVG: str = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
    'stroke="{c}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M3 10.5 12 3l9 7.5"/>'
    '<path d="M5 9.5V20h14V9.5"/>'
    '<path d="M9.5 20v-6h5v6"/></svg>'
)

#: A simple "close" glyph (X) as SVG.
_CLOSE_SVG: str = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
    'stroke="{c}" stroke-width="2.4" stroke-linecap="round">'
    '<path d="M6 6l12 12M18 6L6 18"/></svg>'
)


class Worker(QThread):
    """
    A background thread that runs a callable and reports the outcome via signals.

    The callable is executed directly in this thread's ``run`` method (no
    ``moveToThread``), which avoids the cross-thread object-affinity issues that
    crash PySide6 when a moved ``QObject`` interacts with GUI widgets. Signals are
    emitted from the worker thread and delivered to the GUI thread (queued), so the
    callbacks are always safe to call Qt from.

    :signal started: emitted before the callable runs.
    :signal finished(object): emitted with the callable's return value on success.
    :signal failed(object): emitted with the exception on failure.
    """

    started = Signal()
    finished = Signal(object)
    failed = Signal(object)

    def __init__(self, func: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        """
        Create a worker thread.

        :param func: the callable to run in the worker thread.
        :param args: positional arguments for ``func``.
        :param kwargs: keyword arguments for ``func``.
        """
        super().__init__()
        self._func = func
        self._args = args
        self._kwargs = kwargs

    def run(self) -> None:
        """Run the callable (invoked by the ``QThread``)."""
        self.started.emit()
        try:
            result = self._func(*self._args, **self._kwargs)
        except Exception as error:
            self.failed.emit(error)
        else:
            self.finished.emit(result)


def run_in_background(
    parent: Any,
    func: Callable[..., Any],
    on_done: Callable[[Any], None],
    on_error: Callable[[Exception], None],
    *args: Any,
    **kwargs: Any,
) -> tuple[Worker, QThread]:
    """
    Run ``func`` in a background ``QThread``.

    Results are dispatched back to the GUI thread through Qt signals, so the
    callbacks are always safe to call Qt from. The thread is started
    immediately; the caller should keep the returned worker alive (e.g. store it)
    until completion, otherwise the thread is garbage-collected mid-run.

    :param parent: the parent widget (unused; kept for API symmetry).
    :param func: the callable to run in the worker thread.
    :param on_done: callback receiving the result.
    :param on_error: callback receiving the exception.
    :param args: positional arguments for ``func``.
    :param kwargs: keyword arguments for ``func``.
    :return: the ``(worker, thread)`` pair (here ``worker is thread``; kept alive
        by the caller until completion).
    """
    del parent
    worker = Worker(func, *args, **kwargs)
    worker.finished.connect(on_done)
    worker.failed.connect(on_error)
    worker.start()
    return worker, worker


class ScrollableFrame(QScrollArea):
    """A scroll area with a single child widget that expands to fit."""

    def __init__(self, parent: Any = None) -> None:
        """
        Create the scroll area.

        :param parent: the parent widget.
        """
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self._inner = QFrame()
        # Breathable, resolution-scaled padding so page content isn't flush to
        # the edges.
        from primut.gui.theme import scale_factor

        s = scale_factor()
        pad = round(24 * s)
        self._inner_layout = QVBoxLayout(self._inner)
        self._inner_layout.setContentsMargins(pad, pad, pad, pad)
        self._inner_layout.setSpacing(round(14 * s))
        self.setWidget(self._inner)

    def layout(self) -> QVBoxLayout:
        """Return the inner vertical layout to add widgets to."""
        return self._inner_layout


class WrappingLabel(QLabel):
    """
    A word-wrapping label whose reported height tracks its allocated width.

    A plain ``QLabel`` with ``setWordWrap(True)`` reports its size hint at the
    *minimum* width, so inside a layout it can be allocated a height that is too
    small for the text at the wider width it actually receives — the text then
    gets clipped (almost fully cut away on small screens). This subclass
    recomputes its height hint from the *current* width (via
    ``sizeHintForWidth``) so the layout always gives it enough vertical space
    to show the whole wrapped text.

    ``sizeHint`` is overridden to delegate to the base class for the *width*
    and recompute the *height* from the font metrics at the current width.
    """

    def sizeHint(self) -> QSize:
        """
        Return the size hint computed for the current width.

        :return: a ``QSize`` tall enough for the wrapped text at the current width.
        """
        from PySide6.QtCore import Qt

        base = super().sizeHint()
        text = self.text()
        if not text or not self.width() or self.width() < 40:
            return base
        # Measure the wrapped text height at the current width using the
        # label's font metrics (accounts for word wrap and line spacing).
        flags = Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextExpandTabs
        rect = self.fontMetrics().boundingRect(0, 0, self.width(), 10_000, flags, text)
        if rect.height() > 0:
            return QSize(base.width(), rect.height())
        return base


class PlaceholderTextEdit(QPlainTextEdit):
    """A plain-text edit that shows placeholder text when empty."""

    def __init__(self, placeholder: str = "", parent: Any = None) -> None:
        """
        Create the text edit.

        :param placeholder: the placeholder text shown when empty.
        :param parent: the parent widget.
        """
        super().__init__(parent)
        self._placeholder = placeholder
        self.setPlaceholderText(placeholder)

    def get_content(self) -> str:
        """Return the text content (empty string for placeholder)."""
        return self.toPlainText().strip()

    def set_content(self, text: str) -> None:
        """
        Set the text content.

        :param text: the text to set.
        """
        self.setPlainText(text)


class StatusBadge(QLabel):
    """
    A badge for modified ("MOD"), repair ("REPAIR"), or plasmid ("PLASMID") rows.

    Uses border style + text label, not colour alone.
    """

    def __init__(self, palette: ColorPalette, parent: Any = None) -> None:
        """
        Create the badge.

        :param palette: the active colour palette.
        :param parent: the parent widget.
        """
        super().__init__(parent)
        self._palette = palette
        self.set_kind("")

    def set_kind(self, kind: str) -> None:
        """
        Set the badge kind.

        :param kind: one of ``modified``, ``repair``, ``plasmid``, or ``""`` for none.
        """
        if kind == "modified":
            self.setText("MOD")
            self.setStyleSheet(
                f"QLabel {{ background: {self._palette.modified}; color: {self._palette.fg}; "
                f"border-radius: 4px; padding: 1px 6px; border: 1px solid {self._palette.modified}; }}"
            )
        elif kind == "repair":
            self.setText("REPAIR")
            self.setStyleSheet(
                f"QLabel {{ background: {self._palette.repair}; color: {self._palette.fg}; "
                f"border-radius: 4px; padding: 1px 6px; border: 1px dashed {self._palette.repair}; }}"
            )
        elif kind == "plasmid":
            self.setText("PLASMID")
            self.setStyleSheet(
                f"QLabel {{ background: {self._palette.accent}; color: {self._palette.bg}; "
                f"border-radius: 4px; padding: 1px 6px; border: 1px solid {self._palette.accent}; }}"
            )
        else:
            self.setText("")
            self.setStyleSheet("QLabel { background: transparent; }")


class SvgImageWidget(QWidget):
    """
    A clickable widget that renders an SVG document as an embedded image.

    Uses Qt's native SVG support (``QtSvg``/``QSvgRenderer``) to rasterise the
    SVG into a ``QPixmap``. A ``clicked`` signal is emitted when the user
    presses a mouse button over the image, which lets the selection page use
    the strategy diagrams as module selectors. A ``hovered`` visual cue
    (border highlight) signals that the image is interactive.
    """

    clicked = Signal()

    def __init__(self, svg: str = "", width: int = 460, height: int = 250, parent: Any = None) -> None:
        """
        Create the SVG image widget.

        The widget renders the SVG to fit its *current* size and re-renders when
        resized, so it can shrink on small screens without forcing the parent
        layout wider than the viewport.

        :param svg: the initial SVG document (may be empty).
        :param width: the preferred display width in pixels.
        :param height: the preferred display height in pixels.
        :param parent: the parent widget.
        """
        super().__init__(parent)
        self._svg = svg
        self._aspect = width / height if height else 1.0
        self._pixmap = QPixmap()
        self._hover = False
        # Preferred size, but allowed to shrink (min 160px) and grow up to the
        # preferred size, so the diagram row never overflows a narrow viewport.
        # (resize, not setFixedSize, so the min/max constraints stay effective.)
        self.setMinimumSize(160, round(160 / self._aspect))
        self.setMaximumSize(width, height)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.resize(width, height)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._label = QLabel(self)
        self._label.setGeometry(0, 0, width, height)
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setStyleSheet("background: transparent;")
        if svg:
            self._render(width, height)

    def set_svg(self, svg: str) -> None:
        """
        Set the SVG document and re-render it to the current size.

        :param svg: the complete SVG document as a string.
        """
        self._svg = svg
        self._render(self.width(), self.height())

    def _render(self, width: int, height: int) -> None:
        """Rasterise the current SVG into a pixmap at the given size."""
        if not self._svg or width <= 0 or height <= 0:
            return
        renderer = QSvgRenderer(self._svg.encode("utf-8"))
        pixmap = QPixmap(width, height)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter, QRectF(0, 0, width, height))
        painter.end()
        self._pixmap = pixmap
        self._label.setPixmap(pixmap)
        self._label.setGeometry(0, 0, width, height)
        self.update()

    def resizeEvent(self, event: Any) -> None:
        """Re-render the SVG to the new size and reposition the inner label."""
        self._render(self.width(), self.height())
        super().resizeEvent(event)

    def mousePressEvent(self, event: Any) -> None:
        """Emit ``clicked`` on a left-button mouse press."""
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        # Forward only genuine Qt mouse events to the base implementation.
        from PySide6.QtGui import QMouseEvent

        if isinstance(event, QMouseEvent):
            super().mousePressEvent(event)

    def enterEvent(self, event: Any) -> None:
        """Enter hover state."""
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:
        """Leave hover state."""
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event: Any) -> None:
        """Paint a hover-highlight border when the mouse is over the image."""
        from PySide6.QtGui import QPen

        painter = QPainter(self)
        if self._hover:
            pen = QPen()
            pen.setWidth(2)
            pen.setColor(QColor(255, 255, 255, 90))
            painter.setPen(pen)
            painter.drawRect(1, 1, self.width() - 2, self.height() - 2)
        super().paintEvent(event)


class SequenceView(QWidget):
    """
    A sequence strip: coloured, clickable boxes for each amino acid / base.

    The widget renders a protein or nucleotide sequence as a row (wrapped into
    multiple rows) of small coloured boxes. Each box:

    - is coloured by the residue using the configurable per-residue colour
      scheme (see :mod:`primut.gui.residue_colors`);
    - shows the residue's one-letter code, so no information relies on colour
      alone (colourblind-safe by construction);
    - is numbered every tenth residue (the number is drawn above the box);
    - shows a tooltip with the residue's full name and 1-based position on hover;
    - opens a drop-down menu of all residues on click; choosing one emits
      :attr:`mutation_selected` with the mutation string ``"A123B"``.

    The widget is non-interactive until a sequence is set via
    :meth:`set_sequence`.
    """

    #: Emitted with the mutation string (e.g. ``"A123B"``) when the user picks a
    #: new residue from the drop-down menu.
    mutation_selected = Signal(str)

    #: Height reserved above each row for the tenth-position numbers.
    _NUMBER_BAND = 16

    def __init__(self, parent: QWidget | None = None) -> None:
        """
        Create an empty sequence view.

        :param parent: the parent widget.
        """
        super().__init__(parent)
        self._sequence: str = ""
        self._is_protein: bool = True
        self._scheme: str = "classic"
        self._box_width: int = 26
        self._box_height: int = 26
        self._gap: int = 2
        self._set_cursor(False)

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------

    def set_scheme(self, scheme: str) -> None:
        """
        Set the per-residue colour scheme.

        :param scheme: the scheme name (a :class:`ResidueColorScheme` value).
        """
        if scheme != self._scheme:
            self._scheme = scheme
            self.update()

    def set_sequence(self, sequence: str, is_protein: bool) -> None:
        """
        Load a sequence for display.

        :param sequence: the one-letter sequence (protein or nucleotide).
        :param is_protein: whether the sequence is a protein.
        """
        self._sequence = sequence.upper()
        self._is_protein = is_protein
        self._set_cursor(bool(sequence))
        self.update()

    def sequence(self) -> str:
        """Return the currently displayed sequence."""
        return self._sequence

    def _set_cursor(self, enabled: bool) -> None:
        """Set the cursor (pointing hand when a sequence is loaded)."""
        from PySide6.QtCore import Qt as _Qt

        self.setCursor(_Qt.CursorShape.PointingHandCursor if enabled else _Qt.CursorShape.ArrowCursor)

    # ------------------------------------------------------------------
    # Geometry
    # ------------------------------------------------------------------

    def _per_row(self) -> int:
        """Number of boxes that fit in one row at the current width."""
        from primut.gui.theme import scale_factor

        s = scale_factor()
        box_w = round(self._box_width * s)
        box_h = round(self._box_height * s)
        gap = round(self._gap * s)
        available = max(1, self.width() - gap)
        per_row = max(1, available // (box_w + gap))
        self._box_width, self._box_height, self._gap = box_w, box_h, gap
        return per_row

    def _rows(self) -> int:
        """Number of rows needed for the current sequence."""
        if not self._sequence:
            return 1
        per_row = self._per_row()
        return max(1, (len(self._sequence) + per_row - 1) // per_row)

    def sizeHint(self) -> QSize:
        """Report a height that fits all rows (and a reasonable width)."""
        from primut.gui.theme import scale_factor

        s = scale_factor()
        row_h = round(self._box_height * s) + self._NUMBER_BAND + round(self._gap * s)
        height = self._rows() * row_h + round(self._gap * s)
        return QSize(round(400 * s), max(1, height))

    def _box_rect(self, index: int) -> tuple[int, int, int, int]:
        """
        Return the ``(x, y, w, h)`` rectangle of the box at ``index``.

        :param index: the 0-based residue index.
        """
        per_row = self._per_row()
        row = index // per_row
        col = index % per_row
        x = col * (self._box_width + self._gap)
        y = row * (self._box_height + self._NUMBER_BAND + self._gap) + self._NUMBER_BAND
        return x, y, self._box_width, self._box_height

    def _index_at(self, pos_x: float, pos_y: float) -> int:
        """
        Return the 0-based index of the box under a widget-local position.

        :param pos_x: the x coordinate in widget-local pixels.
        :param pos_y: the y coordinate in widget-local pixels.
        :return: the index, or ``-1`` if no box is under the position.
        """
        pos_x, pos_y = int(pos_x), int(pos_y)
        per_row = self._per_row()
        row_h = self._box_height + self._NUMBER_BAND + self._gap
        row = (pos_y - self._NUMBER_BAND) // row_h if pos_y >= self._NUMBER_BAND else -1
        if row < 0 or row >= self._rows():
            return -1
        y0 = row * row_h + self._NUMBER_BAND
        if pos_y < y0 or pos_y >= y0 + self._box_height:
            return -1
        col = pos_x // (self._box_width + self._gap)
        if col < 0 or col >= per_row:
            return -1
        index = row * per_row + col
        return index if index < len(self._sequence) else -1

    # ------------------------------------------------------------------
    # Painting
    # ------------------------------------------------------------------

    def paintEvent(self, event: Any) -> None:
        """Paint the sequence boxes, tenth-position numbers, and the one-letter codes."""
        from PySide6.QtGui import QFont, QPen

        from primut.gui.residue_colors import (
            ResidueColorScheme,
            get_residue_color,
            residue_text_color,
        )

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        if not self._sequence:
            painter.setPen(QColor(150, 150, 150))
            font = QFont()
            font.setPointSize(max(9, round(10 * 1.0)))
            painter.setFont(font)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No sequence loaded")
            return

        try:
            scheme = ResidueColorScheme(self._scheme)
        except ValueError:
            scheme = ResidueColorScheme.CLASSIC

        for index, residue in enumerate(self._sequence):
            x, y, w, h = self._box_rect(index)
            if x > self.width():
                break
            bg = QColor(get_residue_color(residue, self._is_protein, scheme))
            text = QColor(residue_text_color(residue, self._is_protein, scheme))
            # Box fill + border
            painter.setPen(QPen(bg.darker(130), 1))
            painter.setBrush(bg)
            painter.drawRect(x, y, w, h)
            # One-letter code, centred in the box
            label_font = QFont()
            label_font.setPointSize(max(8, round(9 * (self._box_width / 26.0))))
            label_font.setBold(True)
            painter.setFont(label_font)
            painter.setPen(QColor(text))
            painter.drawText(x, y, w, h, Qt.AlignmentFlag.AlignCenter, residue)
            # Tenth-position number above the box (every 10 residues, 1-based)
            if (index + 1) % 10 == 0:
                num_font = QFont()
                num_font.setPointSize(max(7, round(8 * (self._box_width / 26.0))))
                painter.setFont(num_font)
                painter.setPen(QColor(120, 120, 120))
                painter.drawText(
                    x,
                    y - self._NUMBER_BAND,
                    w,
                    self._NUMBER_BAND,
                    Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom,
                    str(index + 1),
                )

    # ------------------------------------------------------------------
    # Interaction
    # ------------------------------------------------------------------

    def mouseMoveEvent(self, event: Any) -> None:
        """Update the hover tooltip to show the residue name and position."""
        index = self._index_at(event.position().x(), event.position().y())
        if index >= 0:
            from primut.gui.residue_colors import residue_name

            residue = self._sequence[index]
            name = residue_name(residue, self._is_protein)
            self.setToolTip(f"{name} ({residue}) — position {index + 1}")
        else:
            self.setToolTip("")
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: Any) -> None:
        """Clear the tooltip when the mouse leaves the widget."""
        self.setToolTip("")
        super().leaveEvent(event)

    def mousePressEvent(self, event: Any) -> None:
        """Open the mutation drop-down menu for the clicked box."""
        if event.button() == Qt.MouseButton.LeftButton and self._sequence:
            index = self._index_at(event.position().x(), event.position().y())
            if index >= 0:
                self._show_mutation_menu(index)
                event.accept()
                return
        super().mousePressEvent(event)

    def _show_mutation_menu(self, index: int) -> None:
        """
        Show the drop-down menu of all residues for the box at ``index``.

        :param index: the 0-based residue index.
        """
        from primut.gui.residue_colors import (
            BASE_RESIDUES,
            PROTEIN_RESIDUES,
            residue_name,
        )

        original = self._sequence[index]
        position = index + 1
        residues = PROTEIN_RESIDUES if self._is_protein else BASE_RESIDUES
        menu = QMenu(self)
        menu.setTitle(f"Change residue {original} at position {position}")
        for residue in residues:
            if residue == original:
                continue
            label = f"{residue} — {residue_name(residue, self._is_protein)}"
            menu.addAction(label).triggered.connect(
                lambda _checked=False, r=residue, p=position, o=original: self._select_mutation(o, p, r)
            )
        from PySide6.QtGui import QCursor

        menu.exec(QCursor.pos())

    def _select_mutation(self, original: str, position: int, new: str) -> None:
        """
        Emit the mutation string for a chosen new residue.

        :param original: the original one-letter code.
        :param position: the 1-based position.
        :param new: the new one-letter code.
        """
        self.mutation_selected.emit(f"{original}{position}{new}")


class _HelpTextBrowser(QTextBrowser):
    """A ``QTextBrowser`` that reports :class:`QUrl` clicks instead of navigating."""

    #: Emitted with the clicked URL.
    link_clicked = Signal(QUrl)

    def __init__(self, parent: QWidget | None = None) -> None:
        """
        Create the browser.

        :param parent: the parent widget.
        """
        super().__init__(parent)
        self.setOpenExternalLinks(False)
        self.setOpenLinks(False)
        # Connect the *real* Qt signal. (Overriding ``anchorClicked`` with a
        # Python method would be shadowed by the C++ signal, so clicks would
        # emit a signal that nothing is connected to.)
        self.anchorClicked.connect(self.link_clicked.emit)


class HelpPanel(QWidget):
    """
    A resizable, self-contained help side panel.

    Shows HTML help for a module in a :class:`QTextBrowser`, with a navigation
    header (back button + title + close button). Cross-module links
    (``primut://PageName``) are intercepted and used to navigate *within* the
    panel, with a back button to return to the previous topic. The panel is made
    resizable by its host placing it in a :class:`QSplitter`.
    """

    #: Emitted with a page class name when the panel navigates to a module.
    navigate_requested = Signal(str)

    #: Emitted when the user closes the panel.
    close_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        """
        Create an empty help panel.

        :param parent: the parent widget.
        """
        super().__init__(parent)
        self.setAccessibleName("HelpPanel")
        self._current_page: str = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Header row: Home button + title on the left, Close button on the right.
        # Both use SVG icons (rendered to pixmaps) so they don't depend on the
        # system font having a particular glyph.
        header = QWidget()
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(8, 8, 8, 8)
        header_layout.setSpacing(6)
        self._home_button = self._make_icon_button(_HOME_SVG, "Home", "Show the main help overview")
        self._home_button.clicked.connect(self._on_home)
        header_layout.addWidget(self._home_button)
        self._title_label = QLabel("Help")
        self._title_label.setStyleSheet("font-weight: bold;")
        header_layout.addWidget(self._title_label)
        header_layout.addStretch(1)
        self._close_button = self._make_icon_button(_CLOSE_SVG, "Close", "Close the help panel")
        self._close_button.clicked.connect(self.close_requested.emit)
        header_layout.addWidget(self._close_button)
        layout.addWidget(header)

        # The HTML content.
        self._browser = _HelpTextBrowser()
        self._browser.link_clicked.connect(self._on_link)
        self._apply_link_colors()
        layout.addWidget(self._browser, 1)

    def _apply_link_colors(self) -> None:
        """
        Give the browser link colours that contrast with the current scheme.

        The application palette does not set the ``Link`` role, so Qt would fall
        back to its default dark blue, which is hard to read on dark schemes.
        Call this again whenever the colour scheme changes.
        """
        from PySide6.QtGui import QColor, QPalette

        dark_bg = self.palette().color(QPalette.ColorRole.Window).lightnessF() < 0.5
        link = QColor("#7dd3fc") if dark_bg else QColor("#1d4ed8")
        visited = QColor("#c4b5fd") if dark_bg else QColor("#6d28d9")
        pal = self._browser.palette()
        pal.setColor(QPalette.ColorRole.Link, link)
        pal.setColor(QPalette.ColorRole.LinkVisited, visited)
        self._browser.setPalette(pal)

    def _make_icon_button(self, svg: str, text: str, tip: str) -> QPushButton:
        """
        Create a small icon button from an SVG glyph.

        :param svg: the SVG source (with a ``{c}`` colour placeholder).
        :param text: the button's text (for accessibility).
        :param tip: the tooltip.
        :return: the configured button.
        """
        # Use the window foreground colour for the icon so it matches the theme.
        from PySide6.QtGui import QPalette

        color = self.palette().color(QPalette.ColorRole.WindowText).name()
        button = QPushButton(text)
        button.setFixedWidth(28)
        button.setFixedHeight(24)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setToolTip(tip)
        pixmap = svg_icon_pixmap(svg, 18, color)
        button.setIcon(pixmap)
        button.setIconSize(pixmap.size())
        button.setStyleSheet("QPushButton { border: none; background: transparent; }")
        return button

    def _on_home(self) -> None:
        """Return to the main help overview (the Home page)."""
        self._go_to("SelectionPage")

    def _on_link(self, url: QUrl) -> None:
        """
        Handle a link click: navigate within the panel for internal links.

        :param url: the clicked URL.
        """
        from primut.gui.help_content import LINK_SCHEME, PAGE_HELP

        if url.scheme() == LINK_SCHEME:
            # Strip the scheme from the full URL string (QUrl.host() would
            # lower-case the authority); match the page name case-insensitively.
            wanted = url.toString().removeprefix(f"{LINK_SCHEME}://").strip("/").lower()
            for page in PAGE_HELP:
                if page.lower() == wanted:
                    self._go_to(page)
                    return

    def _go_to(self, page_name: str) -> None:
        """
        Show the help for a module.

        :param page_name: the page class name to show help for.
        """
        from primut.gui.help_content import PAGE_HELP_TITLE, help_for_page

        self._current_page = page_name
        self._title_label.setText(PAGE_HELP_TITLE.get(page_name, "Help"))
        self._browser.setHtml(help_for_page(page_name))
        self._browser.home()
        self.navigate_requested.emit(page_name)

    def set_help(self, page_name: str, html: str, title: str = "Help") -> None:
        """
        Set the panel's content and title without emitting a navigation.

        :param page_name: the page the help is for (for the title).
        :param html: the HTML help content.
        :param title: the header title to show.
        """
        self._current_page = page_name
        self._title_label.setText(title)
        self._browser.setHtml(html)
        self._browser.home()

    def go_to(self, page_name: str) -> None:
        """
        Public navigation entry point (e.g. when the main page changes).

        :param page_name: the page class name to show help for.
        """
        from primut.gui.help_content import PAGE_HELP

        if page_name in PAGE_HELP:
            self._go_to(page_name)

    def current_page(self) -> str:
        """Return the page the panel is currently showing help for."""
        return self._current_page

    def show_close_button(self, visible: bool) -> None:
        """
        Show or hide the close button.

        :param visible: whether the close button is shown.
        """
        self._close_button.setVisible(visible)


def _webengine_available() -> bool:
    """
    Return whether a full HTML (Chromium) view is usable in this environment.

    :class:`QWebEngineView` renders the self-contained protocol HTML with all of
    its CSS, which is the desired in-window preview. It is unavailable (and
    unreliable for its GPU process) on Qt's ``offscreen`` platform — used by the
    headless test-suite — so in that case we fall back to :class:`QTextBrowser`.

    :return: ``True`` when a ``QWebEngineView`` should be created.
    """
    try:
        from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: F401
    except Exception:
        return False
    from PySide6.QtGui import QGuiApplication

    if QGuiApplication.instance() is not None and QGuiApplication.platformName() == "offscreen":
        return False
    return True


class ProtocolHtmlView(QWidget):
    """
    An embedded, in-window viewer for the rendered protocol HTML.

    Prefers a full Chromium-based :class:`QWebEngineView` (so the document renders
    exactly as it does in a browser, with its self-contained CSS). When WebEngine
    is unavailable — most notably on the headless ``offscreen`` platform — it
    falls back to a :class:`QTextBrowser`, which renders the document's content
    (headings, tables, text) using Qt's rich-text engine. Callers are agnostic to
    which backend is in use; both are accessed through :meth:`set_html`.

    :signal html_ready: emitted once the backend has finished loading the HTML.
    """

    html_ready = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        """
        Create the viewer and its backing HTML widget.

        :param parent: the parent widget.
        """
        super().__init__(parent)
        self.setAccessibleName("ProtocolHtmlView")
        self._backend: QWidget
        self._is_webengine: bool
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        if _webengine_available():
            from PySide6.QtWebEngineWidgets import QWebEngineView

            web_view = QWebEngineView()
            web_view.page().setBackgroundColor(QColor("#ffffff"))
            web_view.loadFinished.connect(self._on_load_finished)
            self._backend = web_view
            self._is_webengine = True
        else:
            text_view = QTextBrowser()
            text_view.setOpenExternalLinks(False)
            text_view.setStyleSheet("background: #ffffff;")
            self._backend = text_view
            self._is_webengine = False
        layout.addWidget(self._backend)

    def _on_load_finished(self, _ok: bool) -> None:
        """Emit :attr:`html_ready` when the WebEngine page has loaded."""
        self.html_ready.emit()

    def set_html(self, html: str) -> None:
        """
        Display the given HTML document.

        :param html: the (self-contained) HTML document to render.
        """
        if self._is_webengine:
            self._backend.setHtml(html)  # type: ignore[attr-defined]
        else:
            self._backend.setHtml(html)  # type: ignore[attr-defined]
            self.html_ready.emit()

    @property
    def backend(self) -> str:
        """Return the active backend name: ``"webengine"`` or ``"textbrowser"``."""
        return "webengine" if self._is_webengine else "textbrowser"

    def to_text(self) -> str:
        """
        Return the plain text currently displayed (useful for tests).

        :return: the backend's plain-text representation.
        """
        if self._is_webengine:
            return ""
        return self._backend.toPlainText()  # type: ignore[attr-defined]
