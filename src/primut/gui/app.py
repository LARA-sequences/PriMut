"""
Main PriMut application window (PySide6 / Qt 6).

A ``QMainWindow`` with a left navigation sidebar, a ``QStackedWidget`` page
container, and a bottom status bar. A SQLModel-backed databank is shared across
pages. Colour schemes are applied at runtime via ``QPalette`` + QSS and
persisted in the config. Background work runs on ``QThread``s and reports
through Qt signals, so the main thread never blocks.
"""

from __future__ import annotations

import importlib
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)
from sqlalchemy.engine import Engine

from primut.core.config import ConfigManager
from primut.gui.help_content import help_for_page
from primut.gui.theme import (
    ColorScheme,
    apply_palette,
    get_palette,
    scheme_display_name,
)
from primut.gui.widgets import HelpPanel
from primut.io import databank_io
from primut.io.db import get_engine


class MutagenesisApp(QMainWindow):
    """The main PriMut application window."""

    #: (display name, page class name) for the sidebar navigation.
    NAVIGATION: tuple[tuple[str, str], ...] = (
        ("New Project", "InputPage"),
        ("Variant Databank", "DatabankPage"),
        ("Variant base Protein", "VariantBaseProteinPage"),
        ("Protocol Results", "ProtocolPage"),
        ("Primer", "PrimerPage"),
        ("Mutagenesis Review", "MutationFailurePage"),
        ("Plasmid", "PlasmidPage"),
        ("Settings", "SettingsPage"),
    )

    def __init__(self) -> None:
        """Create and build the application window."""
        super().__init__()
        self.setWindowTitle("PriMut — Site-Directed Mutagenesis Planner")
        self.resize(1280, 780)
        # A lower floor so the window fits smaller screens; the layout stays
        # reactive (wrapping text, scaled fonts) down to this size.
        self.setMinimumSize(820, 560)

        self.config_manager = ConfigManager()
        self.engine: Engine = get_engine()
        self.output_dir: str = "."
        self.undo_stack: list[Any] = []
        self.modified_variants: set[str] = set()
        self.repair_variants: set[str] = set()
        # Background worker/thread pairs kept alive until their thread finishes.
        self._active_workers: list[Any] = []

        config = self.config_manager.get_config()
        scheme_name = config.color_scheme or ColorScheme.DARK.value
        self.color_scheme: ColorScheme = ColorScheme(scheme_name)
        self.active_palette = get_palette(self.color_scheme)
        apply_palette(self, self.color_scheme)

        self._build_layout()
        self._show_initial_page()

    def _build_layout(self) -> None:
        """Build the sidebar, page container, and status bar."""
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Resolution scale factor for fixed pixel dimensions.
        from primut.gui.theme import base_font_size, scale_factor

        self._ui_scale = scale_factor()
        self._base_font = base_font_size()

        # body is a horizontal arrangement: [sidebar | page stack]. The stack
        # takes all remaining width so the content fills the window (no void
        # to the right of the content).
        body = QWidget()
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        # Sidebar (narrow, so the content area is wide for the diagrams).
        # Width scales with the resolution.
        self._sidebar = QFrame()
        self._sidebar.setFixedWidth(round(190 * self._ui_scale))
        self._sidebar.setObjectName("Sidebar")
        self._sidebar.setStyleSheet(f"QFrame#Sidebar {{ background: {self.active_palette.bg_secondary}; }}")
        side_pad = round(14 * self._ui_scale)
        side_layout = QVBoxLayout(self._sidebar)
        side_layout.setContentsMargins(side_pad, round(20 * self._ui_scale), side_pad, round(20 * self._ui_scale))
        side_layout.setSpacing(round(4 * self._ui_scale))

        title_font = round(self._base_font * 1.6)
        title = QLabel("PriMut")
        title.setStyleSheet(f"color: {self.active_palette.fg}; font-size: {title_font}px; font-weight: bold;")
        subtitle_font = max(10, round(self._base_font * 0.8))
        subtitle = QLabel("SDM Planner")
        subtitle.setStyleSheet(f"color: {self.active_palette.fg_secondary}; font-size: {subtitle_font}px;")
        side_layout.addWidget(title)
        side_layout.addWidget(subtitle)
        side_layout.addSpacing(round(16 * self._ui_scale))

        self._nav_buttons: dict[str, QPushButton] = {}
        for label, page_name in self.NAVIGATION:
            button = QPushButton(label)
            button.setProperty("role", "nav")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, name=page_name: self.show_frame(name))
            side_layout.addWidget(button)
            self._nav_buttons[page_name] = button
        side_layout.addStretch(1)

        # Page container
        self._stack = QStackedWidget()
        for _label, page_name in self.NAVIGATION:
            self._stack.addWidget(self._instantiate_page(page_name))

        body_layout.addWidget(self._sidebar, 0)

        # Right side: a top header (with the "?" button in the top-right corner,
        # visible on every page) above a resizable [page stack | help panel]
        # splitter. The splitter lets the user drag the handle to resize the
        # help panel; collapsing it to zero width hides the panel.
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        self._header_bar, self._help_button = self._build_header()
        right_layout.addWidget(self._header_bar)

        self._help_panel = HelpPanel()
        self._help_panel.navigate_requested.connect(self._on_help_navigate)
        self._help_panel.close_requested.connect(self._collapse_help)
        self._help_expanded = False  # start collapsed; the "?" button opens it
        self._help_panel.setVisible(False)

        self._content_splitter = QSplitter(Qt.Orientation.Horizontal)
        self._content_splitter.setChildrenCollapsible(False)
        self._content_splitter.setHandleWidth(round(4 * self._ui_scale))
        self._content_splitter.addWidget(self._stack)
        self._content_splitter.addWidget(self._help_panel)
        self._content_splitter.setSizes([round(1000 * self._ui_scale), 0])
        right_layout.addWidget(self._content_splitter, 1)

        body_layout.addWidget(right, 1)
        root.addWidget(body, 1)

        # Status bar
        self._status_bar = QStatusBar()
        self._status_bar.setStyleSheet(
            f"QStatusBar {{ background: {self.active_palette.bg_secondary}; color: {self.active_palette.fg}; }}"
        )
        self.setStatusBar(self._status_bar)

    def _build_header(self) -> tuple[QWidget, QPushButton]:
        """
        Build the top header bar with a page title and a "?" help button.

        The help button sits in the top-right corner and is visible on every
        page (the header is shared across the whole page stack).

        :return: the ``(header_bar, help_button)`` pair.
        """
        bar = QFrame()
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(
            round(16 * self._ui_scale), round(8 * self._ui_scale), round(8 * self._ui_scale), round(8 * self._ui_scale)
        )
        bar_layout.setSpacing(round(8 * self._ui_scale))

        self._page_title_label = QLabel("PriMut")
        self._page_title_label.setStyleSheet(
            f"color: {self.active_palette.fg}; font-size: {round(self._base_font * 1.2)}px; font-weight: bold;"
        )
        bar_layout.addWidget(self._page_title_label)
        bar_layout.addStretch(1)

        help_button = QPushButton("?")
        help_button.setFixedSize(round(30 * self._ui_scale), round(26 * self._ui_scale))
        help_button.setCursor(Qt.CursorShape.PointingHandCursor)
        help_button.setToolTip("Open the help panel for this page")
        # White text on the accent background gives reliable contrast on every
        # scheme (the accent is a saturated hue, so white is always legible).
        radius = round(13 * self._ui_scale)
        help_button.setStyleSheet(
            f"QPushButton {{ background: {self.active_palette.accent}; "
            f"color: #ffffff; font-weight: bold; border: none; "
            f"border-radius: {radius}px; font-size: 16px; }}"
        )
        help_button.clicked.connect(self._toggle_help)
        bar_layout.addWidget(help_button)
        return bar, help_button

    def _help_panel_expanded(self) -> bool:
        """Return whether the help panel is currently expanded."""
        return self._help_expanded

    def _toggle_help(self) -> None:
        """Expand or collapse the help panel."""
        if self._help_expanded:
            self._collapse_help()
        else:
            self._expand_help()

    def _expand_help(self) -> None:
        """Expand the help panel to a sensible width and fill in the current page."""
        sizes = self._content_splitter.sizes()
        total = sum(sizes) if sizes else round(1280 * self._ui_scale)
        help_width = round(min(total * 0.38, 520 * self._ui_scale))
        self._content_splitter.setSizes([max(total - help_width, 1), help_width])
        self._help_panel.setVisible(True)
        self._help_expanded = True
        self._update_help_for_current_page()

    def _collapse_help(self) -> None:
        """Collapse (hide) the help panel, giving its space back to the page stack."""
        self._help_panel.setVisible(False)
        self._help_expanded = False

    def _update_help_for_current_page(self) -> None:
        """Fill the help panel with the current page's help (without touching history)."""
        page_name = type(self._stack.currentWidget()).__name__
        display = self._nav_label(page_name)
        self._page_title_label.setText(display)
        # Only re-render if the panel isn't already showing this page (avoids a
        # redundant re-render when a panel link already navigated the panel).
        if self._help_panel.current_page() != page_name:
            self._help_panel.set_help(page_name, help_for_page(page_name), title=display)

    def _nav_label(self, page_class_name: str) -> str:
        """Return the display label for a page class name."""
        for label, name in self.NAVIGATION:
            if name == page_class_name:
                return label
        return page_class_name

    def _on_help_navigate(self, page_class_name: str) -> None:
        """
        Keep the main page in sync when the help panel navigates to a module.

        The panel already shows the module's help (it navigates internally);
        this just mirrors the change in the main page stack so the user can act
        on the module they are reading about.

        :param page_class_name: the module the panel navigated to.
        """
        if type(self._stack.currentWidget()).__name__ != page_class_name:
            self.show_frame(page_class_name)

    def show_frame(self, page_class_name: str) -> None:
        """
        Show the given page by its class name.

        :param page_class_name: the page class name (e.g. ``"InputPage"``).
        """
        self._stack.setCurrentIndex(self._page_index(page_class_name))
        for name, button in self._nav_buttons.items():
            button.setStyleSheet(self._nav_button_style(name == page_class_name))
        self._status_bar.showMessage(page_class_name)
        # Refresh the help panel for the newly shown page.
        if self._help_panel_expanded():
            self._update_help_for_current_page()

    def _show_initial_page(self) -> None:
        """
        Choose the page shown at startup.

        If the databank has no projects yet, go straight to the New Project page
        so the user can create the first one. If projects exist, open the most
        recently added project in the Variant Databank.

        :return: None.
        """
        from primut.gui.pages.databank_page import DatabankPage
        from primut.io import databank_io

        projects = [project for project, _count in databank_io.list_projects(self.engine) if project]
        if not projects:
            self.show_frame("InputPage")
            return
        latest = databank_io.latest_project(self.engine) or projects[-1]
        self.show_frame("DatabankPage")
        databank_page = self._page("DatabankPage")
        if isinstance(databank_page, DatabankPage):
            databank_page._show_project(latest)

    def status(self, message: str) -> None:
        """
        Show a transient status message in the status bar.

        :param message: the message to display.
        """
        self._status_bar.showMessage(message)

    def _page_index(self, page_class_name: str) -> int:
        """Return the stack index for a page class name."""
        for i in range(self._stack.count()):
            widget = self._stack.widget(i)
            if widget is not None and type(widget).__name__ == page_class_name:
                return i
        raise ValueError(f"unknown page: {page_class_name}")

    def _nav_button_style(self, selected: bool) -> str:
        """Return the stylesheet for a nav button."""
        bg = self.active_palette.accent if selected else "transparent"
        return (
            f"QPushButton[role='nav'] {{ background: {bg}; border: none; text-align: left; "
            f"padding: 8px; color: {self.active_palette.fg}; border-radius: 6px; }}"
        )

    def _instantiate_page(self, page_class_name: str) -> QWidget:
        """Import and instantiate a page class."""
        module = importlib.import_module("primut.gui.pages")
        page_class = getattr(module, page_class_name)
        return page_class(self, self)

    # ------------------------------------------------------------------
    # Databank access (shared SQLModel engine)
    # ------------------------------------------------------------------

    def get_databank(self) -> dict[str, str]:
        """Return the current databank as a label → mutations mapping."""
        return databank_io.load_databank(self.engine)

    def save_databank(self, databank: dict[str, str]) -> None:
        """
        Persist a databank mapping to the SQLModel database.

        :param databank: the label → mutations mapping to save.
        """
        databank_io.delete_variants(self.engine, list(self.get_databank()))
        for label, mutations in databank.items():
            databank_io.add_variant(self.engine, label, mutations)

    def recall_workflow(self, name: str) -> bool:
        """
        Recall a saved workflow: restore its inputs and re-show its protocol.

        The New Project page is populated from the stored inputs, and if the
        workflow has a rendered protocol the Protocol Results page shows it and
        becomes the active page.

        :param name: the saved workflow name.
        :return: ``True`` if the workflow was found and recalled, else ``False``.
        """
        from primut.gui.pages.input_page import InputPage
        from primut.gui.pages.protocol_page import ProtocolPage
        from primut.io import workflow_io

        workflow = workflow_io.load_workflow(self.engine, name)
        if workflow is None:
            return False
        payload = workflow_io.workflow_payload(workflow)

        input_page = self._page("InputPage")
        if isinstance(input_page, InputPage):
            input_page.load_workflow_inputs(payload)
            input_page._refresh_workflows()

        if payload["html"]:
            protocol_page = self._page("ProtocolPage")
            if isinstance(protocol_page, ProtocolPage):
                protocol_page.show_protocol_html(payload["html"], payload["protocol"])
                self.show_frame("ProtocolPage")
        return True

    # ------------------------------------------------------------------
    # Variant highlighting (border style + badge, not colour alone)
    # ------------------------------------------------------------------

    def mark_variants_modified(self, updated_ids: set[str], new_repair_ids: set[str]) -> None:
        """
        Record modified and repair variant ids for highlighting.

        :param updated_ids: the set of modified variant labels.
        :param new_repair_ids: the set of the repair variant labels.
        """
        self.modified_variants |= updated_ids
        self.repair_variants |= new_repair_ids

    def is_variant_modified(self, variant_id: str) -> bool:
        """
        Return whether a variant is modified.

        :param variant_id: the variant label.
        :return: whether the variant is in the modified set.
        """
        return variant_id in self.modified_variants

    def is_variant_repair(self, variant_id: str) -> bool:
        """
        Return whether a variant is a repair variant.

        :param variant_id: the variant label.
        :return: whether the variant is in the repair set.
        """
        return variant_id in self.repair_variants

    # ------------------------------------------------------------------
    # Colour scheme
    # ------------------------------------------------------------------

    def apply_color_scheme(self, scheme: ColorScheme) -> None:
        """
        Apply a colour scheme at runtime and persist it.

        :param scheme: the colour scheme to apply.
        """
        self.color_scheme = scheme
        self.active_palette = get_palette(scheme)
        apply_palette(self, scheme)
        # Re-style the sidebar + status bar with the new palette.
        self._sidebar.setStyleSheet(f"QFrame#Sidebar {{ background: {self.active_palette.bg_secondary}; }}")
        # Re-tint the help panel's links for the new scheme.
        if hasattr(self, "_help_panel"):
            self._help_panel._apply_link_colors()
        self._status_bar.setStyleSheet(
            f"QStatusBar {{ background: {self.active_palette.bg_secondary}; color: {self.active_palette.fg}; }}"
        )
        for name, button in self._nav_buttons.items():
            button.setStyleSheet(self._nav_button_style(name == self._current_page_name()))
        # Persist to the config.
        config = self.config_manager.get_config()
        config.color_scheme = scheme.value
        self.config_manager.save_config(config)

    def apply_alignment_scheme(self, value: str) -> None:
        """
        Apply the alignment colour scheme to the live views that use it.

        The scheme is persisted by the caller (the Settings page); this pushes it to
        the databank page's alignment view and the plasmid page's map rings.

        :param value: the alignment colour scheme value (see alignment_colors).
        """
        from primut.gui.alignment_colors import parse_alignment_scheme

        scheme = parse_alignment_scheme(value)
        for page_name in ("DatabankPage", "PlasmidPage"):
            page = self._page(page_name)
            setter = getattr(page, "apply_alignment_scheme", None)
            if callable(setter):
                setter(scheme)

    def _current_page_name(self) -> str:
        """Return the class name of the currently shown page."""
        widget = self._stack.currentWidget()
        return type(widget).__name__ if widget is not None else ""

    def _output_dir(self) -> str:
        """Return the current output directory."""
        return self.output_dir

    def _page(self, page_class_name: str) -> QWidget:
        """
        Return the page widget for a page class name.

        :param page_class_name: the page class name (e.g. ``"InputPage"``).
        :return: the page widget.
        :raises ValueError: if the page is not found.
        """
        index = self._page_index(page_class_name)
        widget = self._stack.widget(index)
        if widget is None:
            raise ValueError(f"page not found at index {index}: {page_class_name}")
        return widget

    def get_scheme_display_name(self) -> str:
        """Return the display name of the current scheme."""
        return scheme_display_name(self.color_scheme)

    # ------------------------------------------------------------------
    # Background task execution
    # ------------------------------------------------------------------

    def _run_in_background(self, func: Any, on_done: Any, on_error: Any, *args: Any, **kwargs: Any) -> None:
        """
        Run ``func`` in a background ``QThread``.

        :param func: the callable to run in the worker thread.
        :param on_done: callback receiving the result.
        :param on_error: callback receiving the exception.
        :param args: positional arguments for ``func``.
        :param kwargs: keyword arguments for ``func``.
        """
        from primut.gui.widgets import run_in_background

        self._status_bar.showMessage("Working…")
        self.update()
        worker, thread = run_in_background(self, func, on_done, on_error, *args, **kwargs)
        # Keep the worker + thread alive until the thread finishes; otherwise the
        # pair is garbage-collected while the thread is still running, which
        # crashes with "QThread: Destroyed while thread is still running".
        self._active_workers.append((worker, thread))
        thread.finished.connect(lambda: self._drop_finished(worker, thread))

    def _drop_finished(self, worker: Any, thread: Any) -> None:
        """
        Remove a finished worker/thread pair from the keep-alive list.

        :param worker: the worker object.
        :param thread: the thread object.
        """
        try:
            self._active_workers.remove((worker, thread))
        except ValueError:
            pass
        # Let Qt fully tear down the thread before the C++ object is released.
        thread.deleteLater()

    def _on_task_done(self, _result: Any) -> None:
        """Handle a successful background task."""
        self._status_bar.showMessage("Done")

    def _on_task_error(self, error: Exception) -> None:
        """Handle a failed background task."""
        self._status_bar.showMessage(f"Error: {error}")

    def closeEvent(self, event: Any) -> None:
        """
        Stop any in-flight background threads before the window is destroyed.

        Without this, closing the app while a fetch/workflow is still running
        destroys the ``QThread`` while it is running (crash). We quit each
        active thread and wait a bounded time for it to finish.

        :param event: the close event (accepted or ignored).
        """
        for _worker, thread in list(self._active_workers):
            if thread.isRunning():
                thread.quit()
                thread.wait(2000)
        self._active_workers.clear()
        event.accept()
