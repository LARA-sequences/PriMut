"""Protocol Results page: display the planned mutagenesis protocol (Qt)."""

from __future__ import annotations

import webbrowser
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QPushButton, QStackedWidget, QWidget

from primut.gui.widgets import PlaceholderTextEdit, ProtocolHtmlView, ScrollableFrame, svg_icon_pixmap

if TYPE_CHECKING:
    from primut.gui.app import MutagenesisApp
    from primut.protocol_model import Protocol


#: A document-with-folded-corner glyph (a "PDF file" icon) as single-colour SVG.
_PDF_SVG: str = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
    'stroke="{c}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/>'
    '<path d="M13 2v7h7"/>'
    "</svg>"
)


class ProtocolPage(ScrollableFrame):
    """
    Display the step-by-step protocol from the last run.

    Shows the protocol in two complementary views: a plain-text summary and the
    fully-rendered, self-contained HTML document (the primary multi-purpose
    output). The HTML view is the one populated after a workflow run so the user
    sees the exact deliverable in the window, and it is what a recalled workflow
    re-displays.
    """

    def __init__(self, parent: QWidget, app: MutagenesisApp) -> None:
        """
        Create the protocol page.

        :param parent: the parent container (unused; kept for API symmetry).
        :param app: the main application.
        """
        super().__init__(parent)
        del parent
        self._app = app
        self._protocol: Protocol | None = None
        self._html: str = ""
        layout = self.layout()
        palette = app.active_palette

        heading = QLabel("Protocol Results")
        heading.setProperty("role", "heading")
        heading.setStyleSheet(f"color: {palette.fg};")
        layout.addWidget(heading, alignment=Qt.AlignmentFlag.AlignLeft)

        controls = QWidget()
        ctrl = QHBoxLayout(controls)
        ctrl.setContentsMargins(0, 0, 0, 0)
        load = QPushButton("Load from JSON")
        load.clicked.connect(self._load_json)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self._refresh)
        open_html = QPushButton("Open HTML in browser")
        open_html.clicked.connect(self._open_html)
        pdf_pixmap = svg_icon_pixmap(_PDF_SVG, 18, palette.fg)
        export_pdf = QPushButton("Export to PDF")
        export_pdf.setIcon(QIcon(pdf_pixmap))
        export_pdf.setIconSize(pdf_pixmap.size())
        export_pdf.setToolTip("Export the current protocol to a PDF file")
        export_pdf.clicked.connect(self._export_pdf)
        ctrl.addWidget(load)
        ctrl.addWidget(refresh)
        ctrl.addWidget(open_html)
        ctrl.addWidget(export_pdf)
        ctrl.addStretch(1)
        layout.addWidget(controls)

        # View switcher: HTML (primary, the rendered deliverable) or text.
        switcher = QWidget()
        switch_layout = QHBoxLayout(switcher)
        switch_layout.setContentsMargins(0, 4, 0, 0)
        switch_layout.setSpacing(4)
        self._html_button = QPushButton("HTML view")
        self._html_button.setCheckable(True)
        self._html_button.setChecked(True)
        self._html_button.clicked.connect(lambda _checked: self._switch_view(html=True))
        self._text_button = QPushButton("Text view")
        self._text_button.setCheckable(True)
        self._text_button.clicked.connect(lambda _checked: self._switch_view(html=False))
        switch_layout.addWidget(self._html_button)
        switch_layout.addWidget(self._text_button)
        switch_layout.addStretch(1)
        layout.addWidget(switcher)

        # Content: a stack so the HTML view and the text view share the space.
        self._content = QStackedWidget()
        self._display = PlaceholderTextEdit(
            placeholder="Run the workflow on the New Project page to generate a protocol."
        )
        self._html_view = ProtocolHtmlView()
        self._content.addWidget(self._display)  # index 0 = text
        self._content.addWidget(self._html_view)  # index 1 = html
        layout.addWidget(self._content, 1)

        self._display.hide()
        self._refresh()

    def show_protocol_html(self, html: str, protocol: Protocol | None = None) -> None:
        """
        Display a rendered protocol HTML document in the window.

        Switches to the HTML view and loads the document. Called after a workflow
        run and when a saved workflow is recalled.

        :param html: the self-contained protocol HTML.
        :param protocol: the underlying protocol (kept for the text view), optional.
        """
        self._html = html
        if protocol is not None:
            self._protocol = protocol
        self._switch_view(html=True)
        self._html_view.set_html(html)
        if self._protocol is not None:
            self._render()

    def _switch_view(self, html: bool) -> None:
        """
        Switch between the HTML view and the text view.

        :param html: show the HTML view when ``True``, otherwise the text view.
        """
        self._html_button.setChecked(html)
        self._text_button.setChecked(not html)
        self._content.setCurrentIndex(1 if html else 0)
        # A newly shown widget must re-lay-out; give it a geometry pass.
        widget = self._html_view if html else self._display
        widget.show()
        widget.updateGeometry()

    def _load_json(self) -> None:
        """Load a protocol from a JSON file."""
        import json

        from primut.protocol_html import render_html
        from primut.protocol_model import from_dict

        path, _ = QFileDialog.getOpenFileName(self, "Load Protocol", "", "JSON (*.json)")
        if path:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            self._protocol = from_dict(data)
            self._html = render_html(self._protocol)
            self.show_protocol_html(self._html, self._protocol)

    def _open_html(self) -> None:
        """Open the last exported HTML protocol in the default browser."""
        from primut.protocol import HTML_FILENAME

        out_dir = Path(self._app._output_dir() or ".")
        # HTML is written as ``YYYYMMDD_<prefix>_mutagenesis_protocol.html``; open
        # the most recent such file (the base name is a stable suffix).
        candidates = sorted(
            (p for p in out_dir.glob(f"*{HTML_FILENAME}") if p.is_file()), key=lambda p: p.name, reverse=True
        )
        if candidates:
            webbrowser.open(f"file://{candidates[0]}")

    def _export_pdf(self) -> None:
        """
        Export the current protocol to a PDF file in the output directory.

        Renders the in-window protocol with the pure-stdlib PDF writer and
        writes it to ``YYYYMMDD_<prefix>_mutagenesis_protocol.pdf`` in the current
        output directory, then reports the path in the status bar.
        """
        if self._protocol is None:
            self._app.status("No protocol to export — run the workflow on the New Project page first.")
            return
        from primut.io.output_naming import prefixed_filename
        from primut.protocol import PDF_FILENAME
        from primut.protocol_pdf import render_pdf

        out_dir = Path(self._app._output_dir() or ".")
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            pdf_path = out_dir / prefixed_filename(PDF_FILENAME, self._protocol.variant_prefix)
            pdf_path.write_bytes(render_pdf(self._protocol))
        except OSError as exc:
            self._app.status(f"PDF export failed: {exc}")
            return
        self._app.status(f"PDF exported to {pdf_path}")

    def _refresh(self) -> None:
        """Render the current protocol (or a placeholder)."""
        if self._protocol is None:
            self._display.set_content("Run the workflow on the New Project page to generate a protocol.")
            return
        self._render()

    def _render(self) -> None:
        """Render the protocol as text."""
        protocol = self._protocol
        if protocol is None:
            return
        lines: list[str] = [protocol.title, "=" * len(protocol.title), ""]
        if protocol.existing_variants:
            lines.append("Pre-existing variants:")
            for ev in protocol.existing_variants:
                lines.append(f"  {ev.existing_label}  →  {ev.target_mutations}")
            lines.append("")
        for rnd in sorted(protocol.rounds, key=lambda r: r.round_number):
            lines.append(f"Round {rnd.round_number} ({len(rnd.steps)} step(s))")
            for step in rnd.steps:
                lines.append(f"  {step.new_variant}  ←  {step.parent_variant}  +  {', '.join(step.mutations_added)}")
            lines.append("")
        if protocol.final_variants:
            lines.append("Final variants:")
            for variant in sorted(protocol.final_variants, key=lambda v: v.label):
                lines.append(f"  {variant.label}  →  {variant.mutations_str()}")
        self._display.set_content("\n".join(lines))
