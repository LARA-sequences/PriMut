"""Variant Databank page: browse projects, view variant alignments, manage variants."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from primut.gui.alignment_colors import AlignmentColorScheme
from primut.gui.alignment_view import AlignmentView
from primut.gui.widgets import ScrollableFrame, StatusBadge

if TYPE_CHECKING:
    from primut.gui.app import MutagenesisApp
    from primut.io.db import Variant


class DatabankPage(ScrollableFrame):
    """
    Browse the variant databank as projects and view each project's alignment.

    The page first lists all **projects** (the names entered on the New Project
    page). Selecting a project shows a high-performance **sequence alignment** of
    that project's variants, where clicking one or more columns de-emphasises the
    rest of the alignment (a **Clear selection** button restores the full view).
    A **← All projects** button returns to the project list.
    """

    def __init__(self, parent: QWidget, app: MutagenesisApp) -> None:
        """
        Create the databank page.

        :param parent: the parent container (unused; kept for API symmetry).
        :param app: the main application.
        """
        super().__init__(parent)
        del parent
        self._app = app
        self._rows: list[QWidget] = []
        self._project_rows: list[QWidget] = []
        self._selection: dict[str, bool] = {}
        self._current_project: str | None = None  # None => showing the project list
        # View state: which of the three views (variants / protein / dna) is active,
        # and the (label, display_text) rows backing the current view's list widget.
        self._view: str = "variants"  # "variants" | "protein" | "dna"
        self._view_rows: list[tuple[str, str]] = []  # (label, text shown in the row)
        self._view_sequences: dict[str, str] = {}  # label -> full sequence (for export)
        self._build()
        self._show_project_list()

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------

    def _build(self) -> None:
        """Build the databank widgets."""
        from primut.gui.theme import scale_factor

        layout = self.layout()
        palette = self._app.active_palette

        heading = QLabel("Variant Databank")
        heading.setProperty("role", "heading")
        heading.setStyleSheet(f"color: {palette.fg};")
        layout.addWidget(heading, alignment=Qt.AlignmentFlag.AlignLeft)

        # Navigation row: back-to-projects + project title + clear selection.
        nav = QWidget()
        nav_layout = QHBoxLayout(nav)
        nav_layout.setContentsMargins(0, 0, 0, 0)
        self._back_button = QPushButton("← All projects")
        self._back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._back_button.clicked.connect(self._show_project_list)
        self._project_title = QLabel("")
        self._project_title.setStyleSheet(f"color: {palette.fg}; font-weight: bold;")
        self._clear_button = QPushButton("Clear selection")
        self._clear_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear_button.clicked.connect(self._clear_selection)
        self._dna_toggle = QPushButton("DNA")
        self._dna_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self._dna_toggle.setCheckable(True)
        self._dna_toggle.setChecked(False)  # default: protein sequence
        self._dna_toggle.toggled.connect(self._on_dna_toggled)
        nav_layout.addWidget(self._back_button)
        nav_layout.addWidget(self._project_title, 1)
        nav_layout.addWidget(self._dna_toggle)
        nav_layout.addWidget(self._clear_button)
        layout.addWidget(nav)

        # View selector: Variants / Protein / DNA / Plasmid (mutually exclusive) + Export.
        view_row = QWidget()
        self._view_row_widget = view_row
        view_row_layout = QHBoxLayout(view_row)
        view_row_layout.setContentsMargins(0, 4, 0, 4)
        view_row_layout.setSpacing(6)
        view_row_layout.addWidget(QLabel("View:"))
        for text, key in (
            ("Variants", "variants"),
            ("Protein", "protein"),
            ("DNA", "dna"),
            ("Plasmid", "plasmid"),
        ):
            button = QPushButton(text)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setCheckable(True)
            button.setChecked(key == self._view)
            button.clicked.connect(lambda _c=False, k=key: self._set_view(k))
            setattr(self, f"_view_btn_{key}", button)
            view_row_layout.addWidget(button)
        self._export_button = QPushButton("Export")
        self._export_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._export_button.setToolTip(
            "Export the selected rows as CSV (Variants view) or FASTA (Protein / DNA / Plasmid view)."
        )
        self._export_button.clicked.connect(self._export_view)
        view_row_layout.addWidget(self._export_button)
        view_row_layout.addStretch(1)
        layout.addWidget(view_row)

        # The view body: a stack that shows either the selectable Variants list or
        # the sequence alignment (for the Protein / DNA / Plasmid views). Both live
        # in the same (2-D) scroll area, so long sequences scroll horizontally.
        self._view_stack = QStackedWidget()
        self._view_list = QListWidget()
        self._view_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self._view_list.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._view_list.setStyleSheet("font-family: monospace;")
        self._view_stack.addWidget(self._view_list)
        self._view_alignment = AlignmentView()
        self._view_alignment.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._view_stack.addWidget(self._view_alignment)
        view_scroll = QScrollArea()
        view_scroll.setWidget(self._view_stack)
        view_scroll.setWidgetResizable(True)
        view_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        view_scroll.setMinimumHeight(round(140 * scale_factor()))
        self._view_list_frame = view_scroll
        layout.addWidget(view_scroll, 1)

        # Project selection table (shown when no project is selected). It fills the
        # available space and is reactive to the window size: a full-width, full-height
        # table, like a project browser. When there are no projects yet, the table is
        # hidden and the empty-state hint fills the space, centred.
        self._list_frame = QFrame()
        self._list_layout = QVBoxLayout(self._list_frame)
        self._list_layout.setContentsMargins(8, 8, 8, 8)
        self._list_layout.setSpacing(8)
        self._list_hint = QLabel("")
        self._list_hint.setStyleSheet(f"color: {palette.fg_secondary};")
        self._list_hint.setWordWrap(True)
        self._list_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._list_hint.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._list_layout.addWidget(self._list_hint)
        self._project_table = QTableWidget(0, 5)
        self._project_table.setHorizontalHeaderLabels(["Project", "Variants", "Mutations", "Source", "Updated"])
        self._project_table.verticalHeader().setVisible(False)
        self._project_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._project_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._project_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._project_table.setShowGrid(False)
        self._project_table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._project_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        # Fill the width: keep the data columns compact and let the last one stretch.
        self._project_table.horizontalHeader().setStretchLastSection(False)
        self._project_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self._project_table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._project_table.itemDoubleClicked.connect(self._on_project_row_double_clicked)
        self._project_table.itemClicked.connect(self._on_project_row_clicked)
        self._list_layout.addWidget(self._project_table, 1)
        layout.addWidget(self._list_frame, 1)

        # Project detail: alignment + variant management (shown when selected).
        self._detail_frame = QFrame()
        detail_layout = QVBoxLayout(self._detail_frame)
        detail_layout.setContentsMargins(0, 0, 0, 0)

        # Alignment view inside its own (2-D) scroll area.
        self._alignment = AlignmentView()
        self._alignment.row_double_clicked.connect(self._on_row_double_clicked)
        self._alignment_scroll = QScrollArea()
        self._alignment_scroll.setWidget(self._alignment)
        # widgetResizable=False so the alignment keeps its full-grid sizeHint and the
        # scroll area provides 2-D scrolling when the sequence is wider/taller than
        # the view (True would force the grid to the viewport and clip it).
        self._alignment_scroll.setWidgetResizable(False)
        from primut.gui.theme import scale_factor

        self._alignment_scroll.setMinimumHeight(round(100 * scale_factor()))
        detail_layout.addWidget(self._alignment_scroll, 1)

        # Variant management for the selected project.
        search = QWidget()
        search_layout = QHBoxLayout(search)
        search_layout.setContentsMargins(0, 0, 0, 0)
        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("Search label…")
        self._search_edit.returnPressed.connect(self._refresh_variants)
        search_button = QPushButton("Search")
        search_button.clicked.connect(self._refresh_variants)
        self._count_combo = QComboBox()
        self._count_combo.addItems(["all", "1", "2", "3+"])
        self._count_combo.currentIndexChanged.connect(self._refresh_variants)
        search_layout.addWidget(self._search_edit, 1)
        search_layout.addWidget(search_button)
        search_layout.addWidget(self._count_combo)
        detail_layout.addWidget(search)

        actions = QWidget()
        actions_layout = QHBoxLayout(actions)
        actions_layout.setContentsMargins(0, 0, 0, 0)
        for text, command in [
            ("Select All", self._select_all),
            ("Deselect All", self._deselect_all),
            ("Delete Selection", self._delete_selection),
            ("Undo Delete", self._undo_delete),
            ("Print Labels", self._print_labels),
            ("Add Variants", self._add_variants),
            ("Edit Variants", self._edit_variants),
            ("Correct mutations", self._correct_mutations),
        ]:
            button = QPushButton(text)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(command)
            actions_layout.addWidget(button)
        actions_layout.addStretch(1)
        detail_layout.addWidget(actions)

        self._variant_list_frame = QFrame()
        self._variant_list_layout = QVBoxLayout(self._variant_list_frame)
        self._variant_list_layout.setContentsMargins(0, 0, 0, 0)
        self._variant_list_layout.setSpacing(2)
        self._variant_list_frame.setMinimumHeight(round(80 * scale_factor()))
        detail_layout.addWidget(self._variant_list_frame, 1)

        layout.addWidget(self._detail_frame, 2)

    # ------------------------------------------------------------------
    # Views
    # ------------------------------------------------------------------

    def _show_project_list(self) -> None:
        """Show the list of projects (the default view)."""
        self._current_project = None
        self._list_frame.show()
        self._detail_frame.hide()
        self._back_button.hide()
        self._clear_button.hide()
        self._view_row_widget.hide()
        self._view_list_frame.hide()
        self._project_title.setText("Projects")
        self._refresh_projects()

    def _show_project(self, project: str) -> None:
        """Show the alignment + variant management for a project."""
        self._current_project = project
        self._list_frame.hide()
        self._detail_frame.show()
        self._back_button.show()
        self._clear_button.show()
        from primut.io import databank_io

        count = len(databank_io.variants_for_project(self._app.engine, project))
        display = project if project else "(unassigned)"
        self._project_title.setText(f"{display}  ·  {count} variant(s)")
        protein_rows, dna_rows = self._build_alignment(project)
        self._alignment.set_alignment(
            protein_rows,
            self._current_alignment_scheme(),
            self._app.active_palette,
            dna_rows=dna_rows,
        )
        self._fit_alignment(self._alignment)
        # Reset the toggle to the default (protein) and reflect DNA availability.
        self._dna_toggle.setChecked(False)
        self._dna_toggle.setEnabled(self._alignment.dna_available())
        self._dna_toggle.setText("DNA")
        self._view_row_widget.show()
        self._view_list_frame.show()
        self._refresh_view()
        self._refresh_variants()

    def _on_dna_toggled(self, checked: bool) -> None:
        """
        Switch the alignment between the protein and DNA sequence.

        :param checked: ``True`` for DNA, ``False`` for protein.
        """
        if checked:
            self._alignment.set_mode("dna")
            self._dna_toggle.setText("Protein")
        else:
            self._alignment.set_mode("protein")
            self._dna_toggle.setText("DNA")
        # The DNA grid is 3x the protein width, so re-fit the scroll area.
        self._fit_alignment(self._alignment)

    def _fit_alignment(self, view: AlignmentView) -> None:
        """
        Resize an alignment to its full grid so its scroll area can scroll both ways.

        A ``QScrollArea`` with ``widgetResizable=False`` sizes the widget to its
        sizeHint only once; when the alignment's data or mode changes the grid (and
        hence the sizeHint) changes, so the widget must be re-sized explicitly or it
        keeps its stale (often empty-grid) size and the scrollbars never appear.

        :param view: the alignment to re-fit to its grid.
        :return: None.
        """
        view.resize(view.sizeHint())

    # ------------------------------------------------------------------
    # Selectable views: variants / protein / dna + export
    # ------------------------------------------------------------------

    def _set_view(self, key: str) -> None:
        """
        Switch the active selectable view.

        :param key: one of ``"variants"``, ``"protein"``, ``"dna"``, ``"plasmid"``.
        :return: None.
        """
        if key not in ("variants", "protein", "dna", "plasmid"):
            return
        self._view = key
        for k in ("variants", "protein", "dna", "plasmid"):
            getattr(self, f"_view_btn_{k}").setChecked(k == key)
        self._refresh_view()

    def _plasmid_rows(self) -> list[tuple[str, str]]:
        """
        Build ``(construct_name, full_dna)`` rows for the Plasmid view.

        Each saved plasmid construct (role = plasmid) is the full construct DNA
        (plasmid backbone with the gene inserted), so the view shows the whole
        plasmid including the gene.

        :return: the plasmid rows, or ``[]`` when no construct is saved.
        """
        from primut.io import variant_base_io

        return [(seq.name, seq.dna or "") for seq in variant_base_io.list_plasmid_constructs(self._app.engine)]

    def _view_data(self) -> list[tuple[str, str]]:
        """
        Build the ``(label, display_text)`` rows for the active view.

        - Variants: each row is the variant label + its comma-separated mutations.
        - Protein / DNA: each row is the label + the variant's full sequence.
        - Plasmid: each row is the construct name + the full construct DNA.

        :return: the rows for the active view.
        """
        if self._current_project is None:
            return []
        if self._view == "plasmid":
            return [(name, f"{name}: {dna}") for name, dna in self._plasmid_rows() if dna]
        variants = self._project_variants()
        if self._view == "variants":
            return [(v.label, f"{v.label}, {v.mutations or '(none)'}") for v in variants]
        protein_rows, dna_rows = self._build_alignment(self._current_project)
        rows = protein_rows if self._view == "protein" else dna_rows
        # Preserve the (search-filtered) order of _project_variants.
        order = [v.label for v in variants]
        by_label = dict(rows)
        return [(label, f"{label}: {by_label.get(label, '')}") for label in order if by_label.get(label)]

    def _refresh_view(self) -> None:
        """
        Rebuild the active view.

        The Variants view is a selectable list (shift-click multi-select); the
        Protein / DNA / Plasmid views are rendered in the sequence alignment
        widget (which supports column selection, now labelled with the position
        number of each selected column).
        """
        rows = self._view_data()
        self._view_rows = rows
        self._view_sequences = {}
        # The Variants list fills the view area (widgetResizable=True); the Protein /
        # DNA / Plasmid alignment keeps its full-grid size so the scroll area can
        # scroll both directions (widgetResizable=False).
        self._view_list_frame.setWidgetResizable(self._view == "variants")
        if self._current_project is None:
            self._view_list.clear()
            self._export_button.setEnabled(False)
            self._view_stack.setCurrentWidget(self._view_list)
            return
        # The full sequence per label (for export) — the display text is "label: seq".
        for label, display in rows:
            seq = display.split(": ", 1)[1] if ": " in display else ""
            self._view_sequences[label] = seq
        if self._view == "variants":
            self._view_stack.setCurrentWidget(self._view_list)
            self._view_list.blockSignals(True)
            self._view_list.clear()
            for label, display in rows:
                item = QListWidgetItem(display)
                item.setData(Qt.ItemDataRole.UserRole, label)
                self._view_list.addItem(item)
            self._view_list.blockSignals(False)
        else:
            # Protein / DNA / Plasmid: render the raw (label, sequence) rows in the
            # alignment widget (the display rows carry a "label: " prefix for the
            # list, which the alignment does not want).
            self._view_stack.setCurrentWidget(self._view_alignment)
            raw_rows = [(label, self._view_sequences.get(label, "")) for label, _ in rows]
            self._view_alignment.set_alignment(
                raw_rows,
                self._current_alignment_scheme(),
                self._app.active_palette,
            )
            # With widgetResizable=False the scroll area uses the stack's current size,
            # so re-size the stack to its (now grid-wide) sizeHint to enable scrolling.
            self._view_stack.resize(self._view_stack.sizeHint())
        self._export_button.setEnabled(bool(rows))

    def _selected_view_labels(self) -> list[str]:
        """Return the labels of the currently selected rows (in list order)."""
        labels: list[str] = []
        for item in self._view_list.selectedItems():
            label = item.data(Qt.ItemDataRole.UserRole)
            if label is not None:
                labels.append(label)
        return labels

    def _export_view(self) -> None:
        """
        Export the selected rows according to the active view.

        - Variants → CSV (columns: name, mutations)
        - Protein  → FASTA (the full protein sequences)
        - DNA      → FASTA (the full DNA sequences)

        With no rows selected, all rows of the current view are exported.
        """
        if self._current_project is None:
            return
        import csv
        from pathlib import Path

        from primut.io.fasta import write_fasta

        selected = self._selected_view_labels()
        if not selected:
            selected = [label for label, _ in self._view_rows]
        if not selected:
            self._status_message("Nothing to export (no variants in the current view).")
            return

        if self._view == "variants":
            default = f"{self._current_project or 'variants'}_variants.csv"
            path, _ = QFileDialog.getSaveFileName(self, "Export Variants CSV", default, "CSV (*.csv)")
            if not path:
                return
            # Mutations come from the variant rows (label, "label, mutations").
            display_by_label = dict(self._view_rows)
            with Path(path).open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(["name", "mutations"])
                for label in selected:
                    text = display_by_label.get(label, label)
                    mutations = text.split(", ", 1)[1] if ", " in text else ""
                    writer.writerow([label, mutations])
            self._status_message(f"Exported {len(selected)} variant(s) to {Path(path).name}.")
            return

        # Protein / DNA → FASTA.
        default = f"{self._current_project or 'variants'}_{self._view}.fasta"
        path, _ = QFileDialog.getSaveFileName(
            self, f"Export {self._view.title()} FASTA", default, "FASTA (*.fasta *.fa)"
        )
        if not path:
            return
        records = [(label, self._view_sequences.get(label, "")) for label in selected]
        write_fasta(records, path)
        self._status_message(f"Exported {len(selected)} {self._view} sequence(s) to {Path(path).name}.")

    def _status_message(self, message: str) -> None:
        """Show a transient status message in the app status bar."""
        self._app.status(message)

    def _current_alignment_scheme(self) -> AlignmentColorScheme:
        """Return the configured alignment colour scheme."""
        from primut.gui.alignment_colors import parse_alignment_scheme

        return parse_alignment_scheme(str(self._app.config_manager.get_config().alignment_color_scheme))

    def apply_alignment_scheme(self, scheme: AlignmentColorScheme) -> None:
        """
        Apply a new alignment colour scheme to the visible alignment.

        :param scheme: the alignment colour scheme to apply.
        """
        if self._current_project is not None:
            self._alignment.set_scheme(scheme)

    def _build_alignment_rows(self, project: str) -> list[tuple[str, str]]:
        """
        Build the aligned ``(label, protein)`` rows for a project's variants.

        :param project: the project name (empty string for unassigned variants).
        :return: the protein rows for the alignment view.
        """
        protein_rows, _dna_rows = self._build_alignment(project)
        return protein_rows

    def _build_alignment(self, project: str) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
        """
        Build the aligned protein **and** DNA rows for a project's variants.

        The DNA rows carry each variant's full gene (the Variant base template with its
        mutations applied), so the alignment can toggle between the protein
        translation and the nucleotide sequence.

        :param project: the project name (empty string for unassigned variants).
        :return: ``(protein_rows, dna_rows)``, each a list of ``(label, sequence)``.
        """
        from primut.core.mutation import apply_mutations, parse_mutation
        from primut.core.variant_sequence import apply_mutations_to_protein, variant_base_protein
        from primut.io import databank_io

        variants = databank_io.variants_for_project(self._app.engine, project)
        if not variants:
            return [], []
        variant_base_dna = next((v.dna for v in variants if v.dna), "")
        if not variant_base_dna:
            return [(v.label, "") for v in variants], [(v.label, "") for v in variants]
        table = int(self._app.config_manager.get_config().translation_table)
        variant_base = variant_base_protein(variant_base_dna, table=table)
        protein_rows = [(v.label, apply_mutations_to_protein(variant_base, v.mutations or "")) for v in variants]
        # Each variant's full gene: the Variant base template with its codons changed.
        dna_rows: list[tuple[str, str]] = []
        for v in variants:
            try:
                parsed = [parse_mutation(m) for m in (v.mutations or "").split(",") if m.strip()]
                dna = apply_mutations(variant_base_dna, parsed)
            except ValueError:
                dna = variant_base_dna
            dna_rows.append((v.label, dna))
        return protein_rows, dna_rows

    # ------------------------------------------------------------------
    # Project list
    # ------------------------------------------------------------------

    def _refresh_projects(self) -> None:
        """Rebuild the project-selection table from the databank."""
        from primut.io import databank_io

        self._project_rows = []
        summaries = databank_io.project_summaries(self._app.engine)
        self._project_table.setRowCount(len(summaries))
        for row, summary in enumerate(summaries):
            name = str(summary["name"]) or "(unassigned)"
            values = [
                name,
                str(summary["variants"]),
                str(summary["mutations"]),
                str(summary["source"]) or "—",
                self._format_updated(summary["updated"]),
            ]
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, summary["name"])  # the real project key
                if col == 0:
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                self._project_table.setItem(row, col, item)
        if summaries:
            self._list_hint.setText("")
            self._list_hint.setVisible(False)
            self._project_table.setVisible(True)
        else:
            self._list_hint.setText("No projects yet. Run a workflow on the New Project page to create one.")
            self._list_hint.setVisible(True)
            self._project_table.setVisible(False)
        self.update()

    def _format_updated(self, updated: object) -> str:
        """Render a project's last-updated timestamp as a short date string."""
        from datetime import datetime

        if not isinstance(updated, datetime):
            return "—"
        return updated.strftime("%Y-%m-%d %H:%M")

    def _on_project_row_clicked(self, item: QTableWidgetItem) -> None:
        """Open the project when its row is clicked (single click)."""
        self._open_project_from_row(item)

    def _on_project_row_double_clicked(self, item: QTableWidgetItem) -> None:
        """Open the project when its row is double-clicked."""
        self._open_project_from_row(item)

    def _open_project_from_row(self, item: QTableWidgetItem) -> None:
        """Open the project stored in the row's UserRole data."""
        project = item.data(Qt.ItemDataRole.UserRole)
        if project is not None:
            self._show_project(str(project))

    # ------------------------------------------------------------------
    # Variant management (for the selected project)
    # ------------------------------------------------------------------

    def _project_variants(self) -> list[Variant]:
        """Return the (search-filtered) variants of the current project."""
        from primut.io import databank_io

        if self._current_project is None:
            return []
        query = self._search_edit.text().strip()
        variants = databank_io.variants_for_project(self._app.engine, self._current_project)
        if query:
            variants = [v for v in variants if query.lower() in v.label.lower()]
        count_text = self._count_combo.currentText()
        if count_text != "all":
            wanted = None if count_text == "3+" else int(count_text)
            filtered = []
            for v in variants:
                n = len([m for m in (v.mutations or "").split(",") if m.strip()])
                if wanted is None:
                    if n >= 3:
                        filtered.append(v)
                elif n == wanted:
                    filtered.append(v)
            variants = filtered
        return variants

    def _refresh_variants(self) -> None:
        """Rebuild the variant list for the current project."""
        for row in self._rows:
            row.setParent(None)
        self._rows = []
        self._selection = {}
        variants = self._project_variants()
        for variant in variants:
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(4, 2, 4, 2)
            check = QCheckBox()
            check.toggled.connect(lambda _c, v=variant.label: self._toggle(v, _c))
            label_widget = QLabel(variant.label)
            label_widget.setStyleSheet(f"color: {self._app.active_palette.fg};")
            mut_label = QLabel(variant.mutations or "(none)")
            mut_label.setStyleSheet(f"color: {self._app.active_palette.fg_secondary};")
            badge = StatusBadge(self._app.active_palette)
            if self._app.is_variant_repair(variant.label):
                badge.set_kind("repair")
            elif self._app.is_variant_modified(variant.label):
                badge.set_kind("modified")
            row_layout.addWidget(check)
            row_layout.addWidget(label_widget, 1)
            row_layout.addWidget(mut_label)
            row_layout.addWidget(badge)
            self._variant_list_layout.addWidget(row)
            self._rows.append(row)
        self._add_plasmid_construct_rows()
        self.update()

    def _add_plasmid_construct_rows(self) -> None:
        """
        Append the project's plasmid constructs (DNA sequence table, role=plasmid).

        Each plasmid construct (a plasmid with a gene inserted) is shown as a row
        with a "plasmid" badge. Double-clicking it opens the full-screen plasmid
        map showing the plasmid with the gene marked.

        :return: None.
        """
        from primut.io import variant_base_io

        constructs = variant_base_io.list_plasmid_constructs(self._app.engine)
        if not constructs:
            return
        palette = self._app.active_palette
        heading = QLabel("Plasmid constructs")
        heading.setStyleSheet(f"color: {palette.fg}; font-weight: bold;")
        self._variant_list_layout.addWidget(heading)
        for construct in constructs:
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(4, 2, 4, 2)
            label_widget = QLabel(construct.name)
            label_widget.setStyleSheet(f"color: {palette.accent}; font-weight: bold;")
            label_widget.setToolTip("Double-click to open the full-screen plasmid map")
            desc = QLabel(construct.description or f"plasmid · {len(construct.dna or '')} bp")
            desc.setStyleSheet(f"color: {palette.fg_secondary};")
            badge = StatusBadge(palette)
            badge.set_kind("plasmid")
            row_layout.addWidget(label_widget, 1)
            row_layout.addWidget(desc)
            row_layout.addWidget(badge)
            self._variant_list_layout.addWidget(row)

    def _on_row_double_clicked(self, label: str) -> None:
        """
        Open the full-screen plasmid map for a double-clicked plasmid construct.

        :param label: the row label that was double-clicked.
        :return: None.
        """
        from primut.gui.pages.plasmid_page import PlasmidPage
        from primut.io import variant_base_io

        construct = variant_base_io.get_variant_base_sequence(self._app.engine, label)
        from primut.io.db import ROLE_PLASMID

        if construct is not None and construct.role == ROLE_PLASMID:
            page = self._app._page("PlasmidPage")
            if isinstance(page, PlasmidPage) and page.open_construct(label):
                self._app.show_frame("PlasmidPage")
                return
        # Not a plasmid construct — ignore (the alignment double-click is a no-op
        # for plain variants).

    def _clear_selection(self) -> None:
        """Clear the alignment column selection (full coloured view)."""
        self._alignment.clear_selection()

    def _toggle(self, label: str, checked: bool) -> None:
        """Update the selection state for a variant."""
        self._selection[label] = checked

    def _selected_labels(self) -> list[str]:
        """Return the currently selected variant labels."""
        return [label for label, selected in self._selection.items() if selected]

    def _select_all(self) -> None:
        """Select all listed variants."""
        for variant in self._project_variants():
            self._selection[variant.label] = True
        self._refresh_variants()

    def _deselect_all(self) -> None:
        """Deselect all listed variants."""
        self._selection = {}
        self._refresh_variants()

    def _delete_selection(self) -> None:
        """Delete the selected variants (with an undo snapshot)."""
        labels = self._selected_labels()
        if not labels:
            return
        from primut.io import databank_io

        self._app.undo_stack.append(databank_io.load_databank(self._app.engine))
        databank_io.delete_variants(self._app.engine, labels)
        self._refresh_variants()
        if self._current_project is not None:
            self._show_project(self._current_project)  # refresh alignment + count

    def _undo_delete(self) -> None:
        """Restore the last deleted databank snapshot."""
        if self._app.undo_stack:
            from primut.io import databank_io

            state = self._app.undo_stack.pop()
            databank_io.apply_undo(self._app.engine)
            for label, mutations in state.items():
                if not databank_io.get_variant(self._app.engine, label):
                    databank_io.add_variant(self._app.engine, label, mutations)
            if self._current_project is not None:
                self._show_project(self._current_project)

    def _print_labels(self) -> None:
        """Generate a Herma 10900 barcode-label PDF for the selection."""
        from primut.labels import LabelPrintingSystem

        labels = self._selected_labels()
        if not labels:
            return
        LabelPrintingSystem().generate_labels_pdf(labels, 1, 1, "labels.pdf")

    def _add_variants(self) -> None:
        """Open the add-variants dialog."""
        from primut.gui.dialogs import AddVariantsDialog

        AddVariantsDialog(self, self._app, self._refresh_variants)

    def _edit_variants(self) -> None:
        """Open the variant editor dialog for the first selected variant."""
        labels = self._selected_labels()
        if not labels:
            return
        from primut.gui.dialogs import VariantEditorDialog

        VariantEditorDialog(self, self._app, labels[0], self._refresh_variants)

    def _correct_mutations(self) -> None:
        """
        Open the correction workflow for the first selected variant.

        The dialog records the mutations sequencing actually obtained and designs
        a new pathway that starts from the obtained product and adds only the
        missing mutations.
        """
        labels = self._selected_labels()
        if not labels:
            return
        from primut.gui.dialogs import CorrectionDialog

        CorrectionDialog(self, self._app, labels[0], self._refresh_variants)
