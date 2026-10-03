"""New Project page: DNA sequence, mutations, and workflow parameters (Qt)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from primut.gui.plasmid_map_widget import PlasmidMapWidget
from primut.gui.widgets import PlaceholderTextEdit, ScrollableFrame, SequenceView

if TYPE_CHECKING:
    from primut.core.plasmid_map import Plasmid
    from primut.gui.app import MutagenesisApp
    from primut.gui.pages.primer_page import PrimerPage
    from primut.gui.pages.protocol_page import ProtocolPage


class InputPage(ScrollableFrame):
    """
    User input page.

    Collects the Variant base DNA sequence, the target mutations (one variant per line,
    comma-separated), and the workflow parameters, then runs the complete
    primer + protocol workflow.
    """

    #: A pasted sequence shorter than this is treated as manual editing, not a
    #: sequence rollover (which commits the previous variants and clears).
    _MIN_SEQUENCE_LEN = 20

    def __init__(self, parent: QWidget, app: MutagenesisApp) -> None:
        """
        Create the input page.

        :param parent: the parent container (unused; kept for API symmetry).
        :param app: the main application.
        """
        super().__init__(parent)
        del parent
        self._app = app
        self._status_label = QLabel("Ready.")
        self._status_label.setWordWrap(True)
        # State for the "commit previous variants when a new sequence arrives"
        # behaviour and the PDB/UniProt-driven default variant prefix.
        self._loading_depth = 0  # re-entrancy guard for programmatic box edits
        self._prefix_depth = 0  # re-entrancy guard for programmatic prefix edits
        self._last_dna = ""  # the Variant base sequence currently represented in the box
        self._current_sequence_name: str | None = None  # name of that sequence
        self._prefix_source: str | None = None  # "pdb" | "uniprot" | "uniparc" | None (manual)
        # Plasmid state for gene-insertion primer design.
        self._plasmid: Plasmid | None = None  # parsed plasmid (None until uploaded)
        self._insertion_position: int | None = None  # 0-based insertion point on the plasmid
        # Path III (Mutation extractor): the gene feature located on the plasmid for the
        # current variant base. When set, the workflow designs the first/last primers
        # against the flanks around this feature (important for end-proximal mutations).
        self._located_feature: Any = None
        # New Project wizard state: which variant-base path is active (I: plasmid+gene,
        # II: From Database; III: Mutation extractor that also locates the base on a plasmid).
        self._variant_base_path: str | None = None  # "I" | "II" | "III" | None
        self._path2_variant_base_set: bool = False  # Path II: a Variant base sequence is present
        # Path I: the gene selected on the plasmid and its (authoritative) protein.
        self._path1_selected_feature: Any = None
        self._path1_selected_protein: str = ""
        self._build()

    def _build(self) -> None:
        """Build the input widgets."""
        layout = self.layout()
        palette = self._app.active_palette

        title = QLabel("New Project")
        title.setProperty("role", "heading")
        title.setStyleSheet(f"color: {palette.fg};")
        layout.addWidget(title, alignment=Qt.AlignmentFlag.AlignLeft)

        from primut.gui.theme import scale_factor

        s = scale_factor()
        # ------------------------------------------------------------------
        # New Project wizard: the variant base (Variant base) is created on one of three
        # separate pages, opened by a mutually exclusive button group. Paths I and II are
        # complementary (only one may set the base); path III (the mutation extractor) is
        # independent. Once a variant base is selected, the variant-generation (mutations)
        # and sequence widgets below are used as before.
        # ------------------------------------------------------------------
        self._base_pages = QStackedWidget()
        self._base_pages.addWidget(self._build_path_i_page(palette, s))  # index 0
        self._base_pages.addWidget(self._build_path_ii_page(palette, s))  # index 1
        self._base_pages.addWidget(self._build_path_iii_page(palette, s))  # index 2
        self._base_button_group = QButtonGroup(self)
        self._base_button_group.setExclusive(True)
        base_buttons = QWidget()
        base_buttons_layout = QHBoxLayout(base_buttons)
        base_buttons_layout.setContentsMargins(0, 0, 0, 4)
        base_buttons_layout.setSpacing(6)
        for index, label in enumerate(("1 · Plasmid + gene", "2 · From Database", "3 · Mutation extractor")):
            button = QPushButton(label)
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setToolTip(f"Open the {label} variant-base page")
            self._base_button_group.addButton(button, index)
            base_buttons_layout.addWidget(button)
        base_buttons_layout.addStretch(1)
        self._base_button_group.idClicked.connect(self._on_base_path_button)
        self._base_button_group.button(0).setChecked(True)  # default: Path I
        layout.addWidget(base_buttons)
        # The variant-base pages fill the space while a route is being processed (the
        # post-base panel below is hidden then); they keep their natural size once the
        # base is set and the post-base panel is shown.
        layout.addWidget(self._base_pages, 1)

        # Sequence view: the graphical mutation widget (coloured, clickable residue boxes).
        # It lives in the main layout (not the post-base panel) so it stays visible while
        # a route is being processed — a sequence is loaded as part of setting the base.
        # Hidden until a sequence is loaded / fetched, then shown automatically.
        self._sequence_view = SequenceView()
        self._sequence_view.set_scheme(str(self._app.config_manager.get_config().residue_color_scheme))
        self._sequence_view.mutation_selected.connect(self._on_mutation_selected)
        self._sequence_view.hide()
        layout.addWidget(self._sequence_view)

        # Post-base panel: everything below the variant-base pages except the sequence
        # view (base status, target mutations, parameters, saved workflows, and actions).
        # While a variant-base route is being processed this panel is hidden so the route
        # gets a dedicated view; once the route sets the base it is shown again (the New
        # Project view). Toggled by _on_base_path_button / _set_base_status.
        self._post_base_panel = QWidget()
        post_base_layout = QVBoxLayout(self._post_base_panel)
        post_base_layout.setContentsMargins(0, 0, 0, 0)
        post_base_layout.setSpacing(6)

        # Variant-base status indicator: shown once a path has set the base.
        self._base_status_label = QLabel("")
        self._base_status_label.setStyleSheet(f"color: {palette.fg_secondary};")
        self._base_status_label.setWordWrap(True)
        post_base_layout.addWidget(self._base_status_label)

        # Refresh the saved-sequence list (Path II) and the Variant base-dependent gating.
        self._refresh_db_sequences()
        self._update_base_tab_state()

        # Mutations: one variant per line, comma-separated within a variant.
        mut_header = QWidget()
        mut_header_layout = QHBoxLayout(mut_header)
        mut_header_layout.setContentsMargins(0, 0, 0, 0)
        mut_label = QLabel("Target mutations (one variant per line, comma-separated within a variant)")
        mut_label.setStyleSheet(f"color: {palette.fg};")
        mut_header_layout.addWidget(mut_label)
        mut_header_layout.addStretch(1)
        new_variant_btn = QPushButton("＋ New variant")
        new_variant_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        new_variant_btn.setToolTip("Add a new (empty) variant line for another set of mutations")
        new_variant_btn.clicked.connect(self._add_variant_line)
        mut_header_layout.addWidget(new_variant_btn)
        post_base_layout.addWidget(mut_header)
        self._mutations_box = PlaceholderTextEdit(placeholder="N123G,L58A\nK2N")
        self._mutations_box.setFixedHeight(round(120 * s))
        post_base_layout.addWidget(self._mutations_box)

        # Parameters
        params = QWidget()
        grid = QGridLayout(params)
        grid.setContentsMargins(0, 6, 0, 0)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)

        grid.addWidget(QLabel("Project name"), 0, 0)
        self._project_edit = QLineEdit()
        self._project_edit.setPlaceholderText("groups variants in the databank (e.g. 4HHB)")
        grid.addWidget(self._project_edit, 0, 1)

        grid.addWidget(QLabel("Variant prefix"), 1, 0)
        self._prefix_edit = QLineEdit()
        self._prefix_edit.setPlaceholderText("defaults to the PDB code / UniProt ID")
        self._prefix_edit.textChanged.connect(self._on_prefix_edited)
        grid.addWidget(self._prefix_edit, 1, 1)

        grid.addWidget(QLabel("Max mutations per step"), 2, 0)
        self._max_muts_spin = QSpinBox()
        self._max_muts_spin.setRange(1, 2)
        self._max_muts_spin.setValue(1)
        grid.addWidget(self._max_muts_spin, 2, 1)

        grid.addWidget(QLabel("Protocol mode"), 3, 0)
        self._mode_combo = QComboBox()
        self._mode_combo.addItems(["standard", "colony_based"])
        grid.addWidget(self._mode_combo, 3, 1)

        grid.addWidget(QLabel("Output directory"), 4, 0)
        self._output_edit = QLineEdit()
        self._output_edit.setPlaceholderText(".")
        grid.addWidget(self._output_edit, 4, 1)

        self._skip_databank_check = QCheckBox("Skip variant databank (build from Variant base)")
        grid.addWidget(self._skip_databank_check, 5, 0, 1, 2)
        post_base_layout.addWidget(params)

        # Saved workflows: recall a previously-run workflow (inputs + protocol).
        saved = QWidget()
        saved_layout = QHBoxLayout(saved)
        saved_layout.setContentsMargins(0, 8, 0, 0)
        saved_layout.setSpacing(6)
        saved_label = QLabel("Saved workflows")
        saved_label.setStyleSheet(f"color: {palette.fg};")
        saved_layout.addWidget(saved_label)
        self._workflows_combo = QComboBox()
        self._workflows_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        saved_layout.addWidget(self._workflows_combo, 1)
        recall_btn = QPushButton("Recall")
        recall_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        recall_btn.setToolTip("Restore this workflow's inputs and show its saved protocol")
        recall_btn.clicked.connect(self._recall_workflow)
        saved_layout.addWidget(recall_btn)
        delete_btn = QPushButton("Delete")
        delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        delete_btn.setToolTip("Delete the selected saved workflow")
        delete_btn.clicked.connect(self._delete_workflow)
        saved_layout.addWidget(delete_btn)
        refresh_wf_btn = QPushButton("Refresh")
        refresh_wf_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_wf_btn.setToolTip("Reload the list of saved workflows")
        refresh_wf_btn.clicked.connect(self._refresh_workflows)
        saved_layout.addWidget(refresh_wf_btn)
        post_base_layout.addWidget(saved)
        self._refresh_workflows()

        # Actions
        actions = QWidget()
        actions_layout = QVBoxLayout(actions)
        actions_layout.setContentsMargins(0, 8, 0, 0)
        actions_layout.setSpacing(6)
        run_button = QPushButton("Run Complete Workflow")
        run_button.setProperty("role", "primary")
        run_button.setCursor(Qt.CursorShape.PointingHandCursor)
        run_button.clicked.connect(self._run_workflow)
        actions_layout.addWidget(run_button)
        undo_button = QPushButton("Undo last change")
        undo_button.setCursor(Qt.CursorShape.PointingHandCursor)
        undo_button.clicked.connect(self._undo_last)
        actions_layout.addWidget(undo_button)
        self._status_label.setStyleSheet(f"color: {palette.fg};")
        actions_layout.addWidget(self._status_label)
        post_base_layout.addWidget(actions)
        post_base_layout.addStretch(1)

        # The post-base panel keeps its natural size below the variant-base pages.
        layout.addWidget(self._post_base_panel)

    def showEvent(self, event: Any) -> None:
        """
        Capture a plasmid insertion point chosen on the Plasmid page when the page is shown.

        If the user uploaded a plasmid (Path I) and went to the full Plasmid page to set
        an insertion point, returning here captures that position from the Plasmid page's
        map so the workflow can design the first/last primers against the plasmid flanks.

        :param event: the Qt show event.
        :return: None.
        """
        super().showEvent(event)
        if self._plasmid is not None and self._insertion_position is None:
            from primut.gui.pages.plasmid_page import PlasmidPage

            plasmid_page = self._app._page("PlasmidPage")
            if isinstance(plasmid_page, PlasmidPage):
                self._insertion_position = plasmid_page._map.insertion_position()
        self._update_base_tab_state()

    # ------------------------------------------------------------------
    # New Project wizard: the three variant-base tabs
    # ------------------------------------------------------------------

    def _build_path_i_page(self, palette: Any, s: float) -> QWidget:
        """
        Build Path I: a full-screen, scalable plasmid map for a plasmid with a gene.

        The user uploads the GenBank plasmid, selects the gene, and presses
        **Done** to commit the variant base (the gene CDS).

        :param palette: the active colour palette.
        :param s: the UI scale factor.
        :return: the Path I page widget.
        """
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        hint = QLabel(
            "Upload an annotated plasmid (GenBank recommended) that already contains the gene of "
            "interest. Select the gene on the map, then press Done."
        )
        hint.setStyleSheet(f"color: {palette.fg_secondary};")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        # A full-screen, scalable plasmid map (the same widget the full Plasmid page uses).
        self._path1_plasmid_map = PlasmidMapWidget()
        self._path1_plasmid_map.set_show_bases(True)
        map_scroll = QScrollArea()
        map_scroll.setWidget(self._path1_plasmid_map)
        map_scroll.setWidgetResizable(True)
        map_scroll.setFixedHeight(round(560 * s))
        lay.addWidget(map_scroll, 1)

        # Gene selection: pick the annotated CDS/gene, or "Find gene" from a FASTA.
        gene_row = QWidget()
        gene_row_lay = QHBoxLayout(gene_row)
        gene_row_lay.setSpacing(8)
        gene_row_lay.addWidget(QLabel("Gene:"))
        self._path1_gene_combo = QComboBox()
        self._path1_gene_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._path1_gene_combo.setToolTip(
            "The gene of interest, chosen from the plasmid's annotated CDS/gene features."
        )
        self._path1_gene_combo.currentIndexChanged.connect(self._on_path1_gene_selected)
        gene_row_lay.addWidget(self._path1_gene_combo, 1)
        find_btn = QPushButton("Find gene")
        find_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        find_btn.setToolTip("Upload a protein FASTA to locate + mark the matching gene and check the annotation.")
        find_btn.clicked.connect(self._path1_find_gene)
        gene_row_lay.addWidget(find_btn)
        lay.addWidget(gene_row)

        # Optional Variant base sequence box + the three remote fetches (PDB / UniProt /
        # UniParc), so a known Variant base protein/DNA can be loaded alongside the plasmid.
        seq_label = QLabel("Wild-type sequence (optional — load from a file or a remote database)")
        seq_label.setStyleSheet(f"color: {palette.fg};")
        lay.addWidget(seq_label, alignment=Qt.AlignmentFlag.AlignLeft)
        self._path1_dna_box = PlaceholderTextEdit(placeholder=">variant_base\nATGCGT…  (or paste raw DNA/RNA/protein)")
        self._path1_dna_box.setFixedHeight(round(90 * s))
        lay.addWidget(self._path1_dna_box)

        fetch_row = QWidget()
        fetch_row_lay = QHBoxLayout(fetch_row)
        fetch_row_lay.setContentsMargins(0, 4, 0, 0)
        fetch_row_lay.setSpacing(8)
        upload_seq_btn = QPushButton("Upload Sequence")
        upload_seq_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        upload_seq_btn.setToolTip("Load a FASTA or plain sequence file into the box above")
        upload_seq_btn.clicked.connect(lambda: self._upload_sequence_to(self._path1_dna_box))
        fetch_row_lay.addWidget(upload_seq_btn)
        self._path1_pdb_edit = QLineEdit()
        self._path1_pdb_edit.setPlaceholderText("PDB, e.g. 4HHB")
        self._path1_pdb_edit.setFixedWidth(round(90 * s))
        self._path1_uniprot_edit = QLineEdit()
        self._path1_uniprot_edit.setPlaceholderText("UniProt, e.g. P68871")
        self._path1_uniprot_edit.setFixedWidth(round(90 * s))
        self._path1_uniparc_edit = QLineEdit()
        self._path1_uniparc_edit.setPlaceholderText("UniParc, e.g. P68871")
        self._path1_uniparc_edit.setFixedWidth(round(90 * s))
        for edit in (self._path1_pdb_edit, self._path1_uniprot_edit, self._path1_uniparc_edit):
            fetch_row_lay.addWidget(edit)
            edit.textChanged.connect(
                lambda _v="", e=edit: self._on_tab_identifier_changed(
                    self._path1_pdb_edit, self._path1_uniprot_edit, self._path1_uniparc_edit
                )
            )
        path1_fetch_btn = QPushButton("Fetch")
        path1_fetch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        path1_fetch_btn.setToolTip("Retrieve the Variant base sequence from the RCSB (PDB), UniProt, or UniParc")
        path1_fetch_btn.clicked.connect(
            lambda: self._fetch_from_edits(
                self._path1_pdb_edit,
                self._path1_uniprot_edit,
                self._path1_uniparc_edit,
                lambda seq, name: self._load_sequence_to(self._path1_dna_box, seq, name),
            )
        )
        fetch_row_lay.addWidget(path1_fetch_btn)
        fetch_row_lay.addStretch(1)
        lay.addWidget(fetch_row)

        # Upload plasmid + Done row.
        action_row = QWidget()
        action_row_lay = QHBoxLayout(action_row)
        action_row_lay.setSpacing(8)
        upload_btn = QPushButton("Upload plasmid (GenBank)")
        upload_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        upload_btn.setToolTip("Load an annotated plasmid that contains the gene of interest.")
        upload_btn.clicked.connect(self._path1_upload_plasmid)
        action_row_lay.addWidget(upload_btn)
        action_row_lay.addStretch(1)
        self._path1_done_btn = QPushButton("Done")
        self._path1_done_btn.setProperty("role", "primary")
        self._path1_done_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._path1_done_btn.setToolTip("Commit the selected gene as the project's variant base (Variant base).")
        self._path1_done_btn.setEnabled(False)
        self._path1_done_btn.clicked.connect(self._path1_done)
        action_row_lay.addWidget(self._path1_done_btn)
        lay.addWidget(action_row)
        return tab

    def _build_path_ii_page(self, palette: Any, s: float) -> QWidget:
        """
        Build Path II ("From Database"): start from a variant base in a database.

        The variant base can come from either:

        - the **local database** — a selector listing every saved sequence
          (databank variants that carry DNA, plus saved Variant base sequences);
          "Use as Variant base" loads the chosen DNA as the template; or
        - a **remote sequence database** — enter a PDB code, UniProt accession, or
          UniParc ID and press "Fetch" to retrieve the sequence and load it as the
          Variant base.

        Both go through the shared :meth:`_apply_sequence` path (committing any
        previously loaded sequence first). No raw-sequence or plasmid upload is
        offered here; plasmid insertion is done on the Plasmid page.

        :param palette: the active colour palette.
        :param s: the UI scale factor.
        :return: the Path II page widget.
        """
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        # Page-level state holder (hidden here, not part of this tab). The DNA box
        # holds the loaded Variant base template; it is read by the workflow and the
        # rollover logic. The loaded sequence is shown in the shared sequence view.
        self._dna_box = PlaceholderTextEdit(placeholder=">variant_base\nATGCGT…", parent=tab)
        self._dna_box.hide()
        self._dna_box.textChanged.connect(self._on_dna_text_changed)

        # Visible: the "From Database" selector.
        title = QLabel("Start from a variant base in the database")
        title.setStyleSheet(f"color: {palette.fg};")
        lay.addWidget(title, alignment=Qt.AlignmentFlag.AlignLeft)
        hint = QLabel(
            "Pick a sequence already stored in the database (a databank variant or a saved "
            "Variant base), or fetch one from PDB / UniProt / UniParc below, to use as the "
            "template for a new mutation series."
        )
        hint.setStyleSheet(f"color: {palette.fg_secondary};")
        hint.setWordWrap(True)
        lay.addWidget(hint, alignment=Qt.AlignmentFlag.AlignLeft)

        db_seq = QWidget()
        db_seq_layout = QHBoxLayout(db_seq)
        db_seq_layout.setContentsMargins(0, 4, 0, 0)
        db_seq_layout.setSpacing(8)
        db_seq_label = QLabel("Stored sequence:")
        db_seq_label.setStyleSheet(f"color: {palette.fg};")
        db_seq_layout.addWidget(db_seq_label)
        self._db_sequences_combo = QComboBox()
        self._db_sequences_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._db_sequences_combo.setToolTip(
            "A sequence stored in the database (a databank variant or a saved Variant base sequence) "
            "whose DNA can be loaded as the template for a new mutation series."
        )
        db_seq_layout.addWidget(self._db_sequences_combo, 1)
        use_btn = QPushButton("Use as Variant base")
        use_btn.setProperty("role", "primary")
        use_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        use_btn.setToolTip("Load the selected stored sequence's DNA as the Variant base template")
        use_btn.clicked.connect(self._use_db_sequence)
        db_seq_layout.addWidget(use_btn)
        refresh_db_btn = QPushButton("Refresh")
        refresh_db_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_db_btn.clicked.connect(self._refresh_db_sequences)
        db_seq_layout.addWidget(refresh_db_btn)
        lay.addWidget(db_seq)

        # Fetch the Variant base from a remote sequence database (PDB / UniProt / UniParc).
        # These are the page-level provenance fields the workflow reads.
        fetch_row = QWidget()
        fetch_row_lay = QHBoxLayout(fetch_row)
        fetch_row_lay.setContentsMargins(0, 4, 0, 0)
        fetch_row_lay.setSpacing(8)
        fetch_row_lay.addWidget(QLabel("Fetch Variant base:"))
        self._pdb_edit = QLineEdit(parent=tab)
        self._pdb_edit.setPlaceholderText("PDB, e.g. 4HHB")
        self._pdb_edit.setFixedWidth(round(90 * s))
        self._pdb_edit.textChanged.connect(self._on_identifier_changed)
        self._uniprot_edit = QLineEdit(parent=tab)
        self._uniprot_edit.setPlaceholderText("UniProt, e.g. P68871")
        self._uniprot_edit.setFixedWidth(round(90 * s))
        self._uniprot_edit.textChanged.connect(self._on_identifier_changed)
        self._uniparc_edit = QLineEdit(parent=tab)
        self._uniparc_edit.setPlaceholderText("UniParc, e.g. P68871")
        self._uniparc_edit.setFixedWidth(round(90 * s))
        self._uniparc_edit.textChanged.connect(self._on_identifier_changed)
        for edit in (self._pdb_edit, self._uniprot_edit, self._uniparc_edit):
            fetch_row_lay.addWidget(edit)
        fetch_btn = QPushButton("Fetch")
        fetch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        fetch_btn.setToolTip(
            "Retrieve the Variant base sequence from the RCSB (PDB), UniProt, or UniParc "
            "and load it as the template for a new mutation series."
        )
        fetch_btn.clicked.connect(
            lambda: self._fetch_from_edits(
                self._pdb_edit,
                self._uniprot_edit,
                self._uniparc_edit,
                lambda seq, name: self._apply_sequence(seq, source=name, new_sequence_name=name, keep_identifiers=True),
            )
        )
        fetch_row_lay.addWidget(fetch_btn)
        fetch_row_lay.addStretch(1)
        lay.addWidget(fetch_row)

        lay.addStretch(1)
        return tab

    def _build_path_iii_page(self, palette: Any, s: float) -> QWidget:
        """
        Build Path III: the mutation extractor.

        The flow is: (1) upload the plasmid GenBank, (2) provide the variant base
        protein (the reference the variants are compared against), (3) point at the
        variant protein FASTA. "Extract & add" aligns every variant against the
        variant base and adds the mutations; "Locate gene on plasmid" finds the
        variant base on the uploaded plasmid and uses its position (CDS + plasmid
        flanks) so the workflow can design the first/last primers against the real
        plasmid — essential when a mutation sits close to a gene end.

        :param palette: the active colour palette.
        :param s: the UI scale factor.
        :return: the Path III page widget.
        """
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(4)

        ext_title = QLabel("Extract mutations, then locate the variant base on a plasmid")
        ext_title.setStyleSheet(f"color: {palette.fg}; font-weight: bold;")
        lay.addWidget(ext_title)

        # (1) Plasmid GenBank upload — the map the variant base is located on.
        path3_plasmid_row = QWidget()
        path3_plasmid_row_lay = QHBoxLayout(path3_plasmid_row)
        path3_plasmid_row_lay.setContentsMargins(0, 4, 0, 0)
        path3_plasmid_row_lay.setSpacing(8)
        path3_plasmid_row_lay.addWidget(QLabel("Plasmid map:"))
        self._path3_plasmid_edit = QLineEdit()
        self._path3_plasmid_edit.setPlaceholderText("Path to the plasmid (GenBank recommended, or FASTA)")
        path3_plasmid_row_lay.addWidget(self._path3_plasmid_edit, 1)
        choose_plasmid_btn = QPushButton("Choose plasmid")
        choose_plasmid_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        choose_plasmid_btn.setToolTip(
            "Upload the plasmid (GenBank/EMBL/FASTA) the variant base is located on, "
            "so the primers can be designed against the real flanking DNA."
        )
        choose_plasmid_btn.clicked.connect(self._path3_choose_plasmid)
        path3_plasmid_row_lay.addWidget(choose_plasmid_btn)
        lay.addWidget(path3_plasmid_row)

        # (2) Variant base protein — the reference the variants are compared against.
        ext_row = QWidget()
        ext_row_layout = QHBoxLayout(ext_row)
        ext_row_layout.setContentsMargins(0, 4, 0, 0)
        ext_row_layout.setSpacing(8)
        ext_row_layout.addWidget(QLabel("Variant base protein:"))
        self._extract_variant_base_combo = QComboBox()
        self._extract_variant_base_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._extract_variant_base_combo.setToolTip(
            "The variant base protein the variant FASTA is aligned against (from the box below or the database)."
        )
        self._extract_variant_base_combo.currentIndexChanged.connect(self._update_path_iii_state)
        ext_row_layout.addWidget(self._extract_variant_base_combo, 1)
        refresh_ext_btn = QPushButton("Refresh")
        refresh_ext_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_ext_btn.clicked.connect(self._refresh_extract_sequences)
        ext_row_layout.addWidget(refresh_ext_btn)
        lay.addWidget(ext_row)

        # Load the Variant base protein from a remote database (PDB / UniProt / UniParc), so a
        # known Variant base can be fetched straight into the extractor's Variant base box.
        self._extract_variant_base_box = PlaceholderTextEdit(
            placeholder=">variant_base_protein\nMKVLAN…  (or fetch from a database)"
        )
        self._extract_variant_base_box.setFixedHeight(round(90 * s))
        lay.addWidget(self._extract_variant_base_box)

        path3_fetch_row = QWidget()
        path3_fetch_lay = QHBoxLayout(path3_fetch_row)
        path3_fetch_lay.setContentsMargins(0, 4, 0, 0)
        path3_fetch_lay.setSpacing(8)
        path3_fetch_lay.addWidget(QLabel("Fetch Variant base protein:"))
        self._path3_pdb_edit = QLineEdit()
        self._path3_pdb_edit.setPlaceholderText("PDB, e.g. 4HHB")
        self._path3_pdb_edit.setFixedWidth(round(90 * s))
        self._path3_uniprot_edit = QLineEdit()
        self._path3_uniprot_edit.setPlaceholderText("UniProt, e.g. P68871")
        self._path3_uniprot_edit.setFixedWidth(round(90 * s))
        self._path3_uniparc_edit = QLineEdit()
        self._path3_uniparc_edit.setPlaceholderText("UniParc, e.g. P68871")
        self._path3_uniparc_edit.setFixedWidth(round(90 * s))
        for edit in (self._path3_pdb_edit, self._path3_uniprot_edit, self._path3_uniparc_edit):
            path3_fetch_lay.addWidget(edit)
        path3_fetch_btn = QPushButton("Fetch")
        path3_fetch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        path3_fetch_btn.setToolTip(
            "Retrieve the Variant base protein from the RCSB (PDB), UniProt, or UniParc into the box above."
        )
        path3_fetch_btn.clicked.connect(
            lambda: self._fetch_from_edits(
                self._path3_pdb_edit,
                self._path3_uniprot_edit,
                self._path3_uniparc_edit,
                lambda seq, name: self._load_sequence_to(self._extract_variant_base_box, seq, name),
            )
        )
        path3_fetch_lay.addWidget(path3_fetch_btn)
        path3_fetch_lay.addStretch(1)
        lay.addWidget(path3_fetch_row)

        # (3) Variant protein FASTA — the variants to compare against the variant base.
        ext_fasta_row = QWidget()
        ext_fasta_row_layout = QHBoxLayout(ext_fasta_row)
        ext_fasta_row_layout.setContentsMargins(0, 4, 0, 0)
        ext_fasta_row_layout.setSpacing(8)
        ext_fasta_row_layout.addWidget(QLabel("Variant FASTA:"))
        self._extract_fasta_edit = QLineEdit()
        self._extract_fasta_edit.setPlaceholderText("Path to the variant protein FASTA (one or more sequences)")
        ext_fasta_row_layout.addWidget(self._extract_fasta_edit, 1)
        choose_ext_btn = QPushButton("Choose FASTA")
        choose_ext_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        choose_ext_btn.clicked.connect(self._choose_extract_fasta)
        ext_fasta_row_layout.addWidget(choose_ext_btn)
        extract_ext_btn = QPushButton("Extract & add")
        extract_ext_btn.setProperty("role", "primary")
        extract_ext_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        extract_ext_btn.setToolTip(
            "Align each variant FASTA sequence against the Variant base and add the extracted "
            "mutations to the list below (one variant per line)."
        )
        extract_ext_btn.clicked.connect(self._extract_and_add)
        ext_fasta_row_layout.addWidget(extract_ext_btn)
        lay.addWidget(ext_fasta_row)

        # Locate the variant base on the plasmid and show the result.
        locate_row = QWidget()
        locate_row_lay = QHBoxLayout(locate_row)
        locate_row_lay.setContentsMargins(0, 4, 0, 0)
        locate_row_lay.setSpacing(8)
        self._path3_locate_btn = QPushButton("Locate gene on plasmid")
        self._path3_locate_btn.setProperty("role", "primary")
        self._path3_locate_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._path3_locate_btn.setEnabled(False)
        self._path3_locate_btn.setToolTip(
            "Find the variant base on the uploaded plasmid. Its CDS becomes the primer-design "
            "template and the flanking plasmid DNA is used for the first/last primers."
        )
        self._path3_locate_btn.clicked.connect(self._path3_locate_gene)
        locate_row_lay.addWidget(self._path3_locate_btn)
        self._path3_locate_label = QLabel("Locate needs a plasmid map and a Variant base protein.")
        self._path3_locate_label.setStyleSheet(f"color: {palette.fg_secondary};")
        self._path3_locate_label.setWordWrap(True)
        locate_row_lay.addWidget(self._path3_locate_label, 1)
        lay.addWidget(locate_row)

        lay.addStretch(1)
        self._refresh_extract_sequences()
        self._update_path_iii_state()
        return tab

    def _selected_extract_variant_base(self) -> str:
        """
        Return the one-letter protein of the currently selected Variant base in Path III.

        :return: the selected variant base protein ("" when none is selected).
        """
        index = self._extract_variant_base_combo.currentIndex()
        if index < 0 or index >= len(getattr(self, "_extract_entries", [])):
            return ""
        return self._extract_entries[index].get("seq", "")

    def _update_path_iii_state(self) -> None:
        """
        Update the Path III "Locate gene on plasmid" enable state and hint.

        The Locate button is enabled only when both a plasmid map has been uploaded
        and a non-empty Variant base protein is selected; the hint explains what is
        still missing otherwise.

        :return: None.
        """
        has_plasmid = self._plasmid is not None
        has_base = bool(self._selected_extract_variant_base().strip())
        self._path3_locate_btn.setEnabled(has_plasmid and has_base)
        if has_plasmid and has_base:
            self._path3_locate_label.setText("Ready — locate the variant base on the plasmid.")
        elif not has_plasmid:
            self._path3_locate_label.setText("Upload a plasmid map to enable locating the variant base.")
        else:
            self._path3_locate_label.setText("Provide a Variant base protein to enable locating.")

    def _update_base_tab_state(self) -> None:
        """
        Record whether a Variant base sequence is currently loaded.

        The "From Database" tab no longer has plasmid controls to gate; this simply
        tracks the Variant-base state (kept for the status indicator and downstream
        checks) and is called whenever the loaded sequence may have changed.

        :return: None.
        """
        self._path2_variant_base_set = bool(self._last_dna.strip())

    def _set_base_status(self, path: str, text: str) -> None:
        """
        Show the variant-base indicator once a base has been set via a path.

        :param path: the path that set the base (``"I"`` or ``"II"``).
        :param text: the indicator text.
        :return: None.
        """
        self._variant_base_path = path
        self._base_status_label.setText(f"✓ Variant base set via path {path} — {text}. Add variants below.")
        self._base_status_label.show()
        # The route is done: return to the New Project view (show the post-base panel).
        self._post_base_panel.show()

    def _on_base_path_button(self, button_id: int) -> None:
        """
        Open the variant-base page selected by the mutually exclusive button group.

        Selecting a route opens it as a dedicated view: the post-base panel (target
        mutations, parameters, actions) is hidden while the route is processed, and is
        restored by :meth:`_set_base_status` once the route sets the variant base.

        :param button_id: the id (page index) of the clicked button.
        :return: None.
        """
        self._base_pages.setCurrentIndex(button_id)
        self._post_base_panel.hide()

    def base_path_titles(self) -> list[str]:
        """Return the labels of the three variant-base pages, in order."""
        titles = []
        for index in range(self._base_pages.count()):
            button = self._base_button_group.button(index)
            titles.append(button.text() if button is not None else "")
        return titles

    def set_base_path(self, index: int) -> None:
        """
        Open the variant-base page at ``index`` and check its button.

        :param index: the page index (0, 1, or 2).
        :return: None.
        """
        self._base_pages.setCurrentIndex(index)
        button = self._base_button_group.button(index)
        if button is not None:
            button.setChecked(True)

    def base_path_index(self) -> int:
        """Return the index of the currently open variant-base page."""
        return self._base_pages.currentIndex()

    # ------------------------------------------------------------------
    # Path I: plasmid + gene selection → commit the variant base (gene CDS)
    # ------------------------------------------------------------------

    def _path1_upload_plasmid(self) -> None:
        """Upload an annotated plasmid (GenBank) that contains the gene of interest."""
        from primut.core import plasmid_map

        path, _ = QFileDialog.getOpenFileName(
            self,
            "Upload Annotated Plasmid",
            "",
            "Plasmid maps (*.gb *.gbk *.genbank *.embl);;FASTA (*.fasta *.fa);;All files (*)",
        )
        if not path:
            return
        try:
            plasmid = plasmid_map.parse_plasmid(path)
        except Exception as exc:
            self._status_label.setText(f"Could not parse plasmid: {exc}")
            return
        self._plasmid = plasmid
        self._insertion_position = None
        self._path1_plasmid_map.set_plasmid(plasmid)
        self._populate_path1_gene_combo()
        genes = plasmid_map.gene_features(plasmid)
        self._path1_done_btn.setEnabled(False)
        self._status_label.setText(
            f"Loaded plasmid {plasmid.name!r} — {len(genes)} annotated gene(s). Select the gene of interest."
        )

    def _populate_path1_gene_combo(self) -> None:
        """Fill Path I's gene combo with the plasmid's annotated CDS/gene features."""
        from primut.core import plasmid_map

        self._path1_gene_combo.blockSignals(True)
        self._path1_gene_combo.clear()
        self._path1_gene_index: list[int] = []
        if self._plasmid is None:
            self._path1_gene_combo.addItem("(no plasmid loaded)")
            self._path1_gene_combo.blockSignals(False)
            return
        genes = plasmid_map.gene_features(self._plasmid)
        if not genes:
            self._path1_gene_combo.addItem("(no annotated genes)")
            self._path1_gene_combo.blockSignals(False)
            return
        for index, feature in enumerate(genes):
            self._path1_gene_combo.addItem(f"{feature.name}  ·  {feature.location}")
            self._path1_gene_index.append(index)
        self._path1_gene_combo.setCurrentIndex(-1)
        self._path1_gene_combo.blockSignals(False)

    def _on_path1_gene_selected(self, index: int) -> None:
        """Select the gene at the combo index (manual pick) and enable Done."""
        from primut.core import plasmid_map

        if index < 0 or index >= len(self._path1_gene_index) or self._plasmid is None:
            return
        genes = plasmid_map.gene_features(self._plasmid)
        if index >= len(genes):
            return
        feature = genes[index]
        table = int(self._app.config_manager.get_config().translation_table)
        try:
            protein = plasmid_map.translate_feature(self._plasmid, feature, table=table)
        except ValueError:
            protein = ""
        self._path1_selected_feature = feature
        self._path1_selected_protein = protein
        self._path1_plasmid_map.set_selected_gene(feature.start, feature.end, "#F59E0B", feature.name or "gene")
        self._path1_plasmid_map.set_gene_protein(protein)
        self._path1_done_btn.setEnabled(True)
        self._status_label.setText(f"Selected gene {feature.name!r} ({feature.location}). Press Done to commit.")

    def _path1_find_gene(self) -> None:
        """Upload a protein FASTA to find + mark the matching gene (annotation check)."""
        from primut.core import plasmid_map
        from primut.io.fasta import read_fasta_first

        if self._plasmid is None:
            self._status_label.setText("Upload a plasmid first.")
            return
        if not plasmid_map.gene_features(self._plasmid):
            self._status_label.setText("No annotated genes on this plasmid to match against.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Find Gene — Protein FASTA", "", "Protein FASTA (*.fasta *.fa)")
        if not path:
            return
        try:
            _header, protein = read_fasta_first(path)
        except Exception as exc:
            self._status_label.setText(f"Could not read the protein FASTA: {exc}")
            return
        if not protein.strip():
            self._status_label.setText("The protein FASTA is empty.")
            return
        table = int(self._app.config_manager.get_config().translation_table)
        feature, identity = plasmid_map.find_gene_in_plasmid(self._plasmid, protein, table=table)
        if feature is None:
            self._status_label.setText("No gene feature matched the uploaded protein.")
            return
        # The uploaded protein is authoritative (priority over the annotation).
        self._path1_selected_feature = feature
        self._path1_selected_protein = protein.strip().upper()
        self._path1_plasmid_map.set_selected_gene(feature.start, feature.end, "#F59E0B", feature.name or "gene")
        self._path1_plasmid_map.set_gene_protein(self._path1_selected_protein)
        self._sync_path1_gene_combo(feature)
        self._path1_done_btn.setEnabled(True)
        percent = identity * 100.0
        if identity >= 0.95:
            message = (
                f"Found gene {feature.name!r} — {percent:.1f}% match. GenBank annotation looks correct. Press Done."
            )
        else:
            message = (
                f"Found gene {feature.name!r} — {percent:.1f}% match. Annotation may be off; uploaded protein used."
            )
        self._status_label.setText(message)

    def _sync_path1_gene_combo(self, feature: Any) -> None:
        """Move Path I's gene combo selection to the given feature (no re-trigger)."""
        from primut.core import plasmid_map

        if self._plasmid is None:
            return
        genes = plasmid_map.gene_features(self._plasmid)
        for combo_index, gene in enumerate(genes):
            if gene is feature:
                self._path1_gene_combo.blockSignals(True)
                self._path1_gene_combo.setCurrentIndex(combo_index)
                self._path1_gene_combo.blockSignals(False)
                return

    def _path1_done(self) -> None:
        """
        Commit Path I's selected gene as the project's variant base (Variant base).

        The gene CDS (DNA) is stored as a Variant base sequence tagged with the project name
        so the visual variant designer can use it as the template for new variants.
        """
        from primut.core import plasmid_map
        from primut.io import variant_base_io

        feature = getattr(self, "_path1_selected_feature", None)
        if self._plasmid is None or feature is None:
            self._status_label.setText("Select a gene first.")
            return
        cds = plasmid_map.feature_cds(self._plasmid, feature)
        if not cds:
            self._status_label.setText("The selected gene has no CDS.")
            return
        project = self._project_edit.text().strip() or feature.name or "project"
        variant_base_name = f"{project}_{feature.name}"
        # Idempotent: only add if not already stored under this name.
        if variant_base_io.get_variant_base_sequence(self._app.engine, variant_base_name) is None:
            variant_base_io.add_variant_base_sequence(
                self._app.engine, variant_base_name, cds, protein=self._path1_selected_protein or None
            )
        # Feed the CDS into the Variant base box so the variant designer works on it,
        # naming the sequence after the gene so the variants committed below are labelled
        # to include it.
        self._apply_sequence(cds, source=f"plasmid gene {feature.name}", new_sequence_name=feature.name)
        # Now that the variant base is set, keep the target-mutation variants in the box
        # in sync with the databank (idempotent; a no-op when the box is empty).
        variants_stored = self._commit_variants()
        self._set_base_status("I", f"gene {feature.name!r} ({len(cds)} bp) saved as variant base {variant_base_name!r}")
        variant_note = f" {variants_stored} variant(s) tracked in the databank." if variants_stored else ""
        status_text = (
            f"Variant base set: gene {feature.name!r} ({len(cds)} bp) "
            f"saved as variant base {variant_base_name!r} for project {project!r}.{variant_note}"
        )
        self._status_label.setText(status_text)
        self._app.status(f"Variant base (gene {feature.name!r}) saved.")

    # ------------------------------------------------------------------
    # Sequence sourcing: upload, fetch (PDB / UniProt), and auto-conversion
    # ------------------------------------------------------------------

    def _upload_sequence_to(self, box: Any) -> None:
        """
        Open a file picker and load a FASTA / plain sequence into the given box.

        :param box: the text box to receive the loaded sequence.
        :return: None.
        """
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Upload Sequence",
            "",
            "Sequence files (*.fasta *.fa *.fastq *.txt *.seq);;All files (*)",
        )
        if not path:
            return
        try:
            from pathlib import Path

            raw = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            self._status_label.setText(f"Could not read file: {exc}")
            return
        box.set_content(raw)
        self._status_label.setText(f"Loaded sequence from {Path(path).name}.")

    def _load_sequence_to(self, box: Any, sequence: str, name: str) -> None:
        """
        Load a fetched sequence into the given box (for the Path I / III fetches).

        :param box: the text box to receive the sequence.
        :param sequence: the fetched sequence text.
        :param name: the identifier that produced it (PDB / UniProt / UniParc).
        :return: None.
        """
        box.set_content(sequence)
        self._status_label.setText(f"Loaded {name!r} into the sequence box.")

    def _fetch_from_edits(
        self, pdb_edit: QLineEdit, uniprot_edit: QLineEdit, uniparc_edit: QLineEdit, apply: Any
    ) -> None:
        """
        Fetch a sequence from the given identifier fields (background) and apply it.

        Shared by the three variant-base tabs so each can offer PDB / UniProt /
        UniParc retrieval into its own sequence box.

        :param pdb_edit: the PDB-code identifier field for this tab.
        :param uniprot_edit: the UniProt-accession field for this tab.
        :param uniparc_edit: the UniParc-ID field for this tab.
        :param apply: a callable ``(sequence, name)`` invoked with the fetched
            sequence (e.g. :meth:`_apply_sequence`).
        :return: None.
        """
        from primut.core.fetch import fetch_pdb_sequences, fetch_uniparc_sequence, fetch_uniprot_sequence

        pdb_code = pdb_edit.text().strip()
        accession = uniprot_edit.text().strip()
        uniparc = uniparc_edit.text().strip()
        if not pdb_code and not accession and not uniparc:
            self._status_label.setText("Enter a PDB code, a UniProt accession, or a UniParc ID first.")
            return
        self._status_label.setText("Fetching sequence…")
        self.update()

        def _work() -> str:
            if pdb_code:
                sequences = fetch_pdb_sequences(pdb_code)
                if not sequences:
                    raise RuntimeError(f"No polypeptide chains found for PDB {pdb_code!r}.")
                # Return the longest chain (the main polypeptide).
                return max(sequences, key=len)
            if accession:
                return fetch_uniprot_sequence(accession)
            return fetch_uniparc_sequence(uniparc)

        name = pdb_code or accession or uniparc
        self._app._run_in_background(
            _work,
            lambda seq: apply(str(seq), name),
            lambda exc: self._status_label.setText(f"Fetch failed: {exc}"),
        )

    def _on_tab_identifier_changed(self, pdb_edit: QLineEdit, uniprot_edit: QLineEdit, uniparc_edit: QLineEdit) -> None:
        """
        Keep the variant prefix in sync with a tab's PDB/UniProt/UniParc ID.

        :param pdb_edit: the PDB-code field for the tab.
        :param uniprot_edit: the UniProt-accession field for the tab.
        :param uniparc_edit: the UniParc-ID field for the tab.
        :return: None.
        """
        pdb = self._sanitize_name(pdb_edit.text())
        acc = self._sanitize_name(uniprot_edit.text())
        up = self._sanitize_name(uniparc_edit.text())
        desired = f"{pdb}-" if pdb else (f"{acc}-" if acc else (f"{up}-" if up else ""))
        if desired:
            following = self._prefix_source in ("pdb", "uniprot", "uniparc")
            if following or not self._prefix_edit.text().strip():
                self._set_prefix(desired, "pdb" if pdb else ("uniprot" if acc else "uniparc"))
        elif self._prefix_source in ("pdb", "uniprot", "uniparc"):
            self._prefix_source = None

    # ------------------------------------------------------------------
    # Re-use a sequence already in the database as a starting template
    # ------------------------------------------------------------------

    def _refresh_db_sequences(self) -> None:
        """
        Populate the "Start from saved sequence" combo from the database.

        Lists every constructed variant (databank) that has a stored DNA, grouped
        by project, followed by any saved variant base sequences. Each entry's
        display text carries the label, its project (for variants), and its
        mutations (for variants) so the user can pick the right construct.

        :return: None.
        """
        from primut.io import databank_io, variant_base_io

        engine = self._app.engine
        current = self._db_sequences_combo.currentText()
        self._db_sequence_entries: list[dict[str, str]] = []
        self._db_sequences_combo.blockSignals(True)
        self._db_sequences_combo.clear()
        try:
            variants = [v for v in databank_io.search_variants(engine, "") if v.dna]
            variants.sort(key=lambda v: (v.project or "", v.label))
            for v in variants:
                dna = v.dna
                if not dna:
                    continue
                project = v.project or "no project"
                display = f"{v.label}   ·   {project}   ·   {v.mutations or 'no mutations'}"
                self._db_sequences_combo.addItem(display)
                self._db_sequence_entries.append(
                    {"display": display, "dna": dna, "name": v.label, "project": v.project or ""}
                )
            variant_base_sequences = variant_base_io.load_variant_base_sequences(engine)
            variant_base_sequences.sort(key=lambda s: s.name)
            for variant_base in variant_base_sequences:
                if not variant_base.dna:
                    continue
                display = f"{variant_base.name}   (Variant base)"
                self._db_sequences_combo.addItem(display)
                self._db_sequence_entries.append(
                    {"display": display, "dna": variant_base.dna, "name": variant_base.name, "project": ""}
                )
        except Exception as exc:
            self._db_sequences_combo.blockSignals(False)
            self._status_label.setText(f"Could not list database sequences: {exc}")
            return
        # Keep a sensible default selection: the first entry, or restore the
        # previous choice if it is still present.
        if current and any(e["display"] == current for e in self._db_sequence_entries):
            self._db_sequences_combo.setCurrentText(current)
        elif self._db_sequence_entries:
            self._db_sequences_combo.setCurrentIndex(0)
        else:
            self._db_sequences_combo.addItem("(no sequences stored yet)")
        self._db_sequences_combo.blockSignals(False)

    def _use_db_sequence(self) -> None:
        """
        Load the selected database sequence's DNA as the template for a new series.

        The chosen sequence's DNA is loaded through :meth:`_apply_sequence` (the
        same path as upload / fetch), which commits any variants belonging to the
        previously loaded sequence, then loads the new DNA and defaults the prefix
        and project. If the source was a databank variant, the Project field is set
        to the source's project so the new series is grouped with it.

        :return: None.
        """
        index = self._db_sequences_combo.currentIndex()
        if index < 0 or index >= len(getattr(self, "_db_sequence_entries", [])):
            self._status_label.setText("No database sequence selected.")
            return
        entry = self._db_sequence_entries[index]
        dna = entry["dna"]
        if not dna:
            self._status_label.setText(f"No DNA stored for {entry['name']!r}; nothing to load.")
            return
        self._apply_sequence(dna, source=f"database {entry['name']}", new_sequence_name=entry["name"])
        # Group the new series under the source variant's project, if it has one.
        if entry.get("project") and self._project_edit.text().strip() != entry["project"]:
            self._project_edit.setText(entry["project"])
        if self._last_dna.strip():
            self._set_base_status("II", f"started from database sequence {entry['name']!r}")
        self._status_label.setText(
            f"Loaded {entry['name']!r} from the database as the starting template — "
            f"add new mutations to build a series on top of it."
        )

    # ------------------------------------------------------------------
    # Vector / plasmid upload + insertion-point selection (gene insertion)
    # ------------------------------------------------------------------

    def _plasmid_insertion_ready(self) -> bool:
        """Return whether a plasmid + insertion point are both set."""
        return self._plasmid is not None and self._insertion_position is not None

    def _capture_plasmid_flanks(self) -> tuple[str, str]:
        """
        Return the plasmid flanking DNA for the current located gene / insertion point.

        When a gene feature has been located on the plasmid (Path III), the flanks
        are the DNA immediately before/after that feature (``flanks_around_feature``).
        Otherwise, when an insertion point is set, the flanks are around that point.
        Returns empty strings when neither a located feature nor an insertion point
        is available.

        :return: ``(upstream_flank, downstream_flank)`` DNA strings.
        """
        if self._plasmid is None:
            return "", ""
        from primut.core import plasmid_map

        flank = int(self._app.config_manager.get_config().plasmid_flank_bases)
        if self._located_feature is not None:
            return plasmid_map.flanks_around_feature(self._plasmid, self._located_feature, flank, flank)
        if self._insertion_position is not None:
            return plasmid_map.flanking_sequence(self._plasmid, self._insertion_position, flank, flank)
        return "", ""

    def _apply_sequence(
        self, raw: str, source: str, new_sequence_name: str | None = None, keep_identifiers: bool = False
    ) -> None:
        """
        Load a raw sequence, rolling over from any previously loaded one.

        If a different sequence is already loaded, its variants are first stored
        in the databank (named to include that sequence) and the inputs are
        cleared. The new sequence is then loaded, auto-converting DNA/RNA to
        protein, and the variant prefix is defaulted to the PDB code / UniProt ID
        when available.

        The sequence type is detected:

        - a **nucleotide** sequence is kept in the box (the workflow needs the
          DNA to design primers) and is translated to protein using the
          genetic-code table chosen in Settings; the protein is shown in the
          status line so the conversion is visible.
        - a **protein** sequence is sanitised and stored as-is (the workflow
          requires DNA, so a protein-only input is stored for reference).

        :param raw: the raw sequence text (may include a FASTA header / whitespace).
        :param source: a short label describing where the sequence came from.
        :param new_sequence_name: the name to associate with the loaded sequence
            (e.g. the fetched PDB code or UniProt accession), or ``None``.
        :param keep_identifiers: when ``True`` (a fetch), the PDB/UniProt fields
            are kept because they identify the sequence just loaded.
        """
        from primut.core.sequence import (
            NUCLEOTIDE_ALPHABET,
            PROTEIN_ALPHABET,
            detect_sequence_type,
            sanitize_sequence,
            translate_dna_to_protein,
        )

        # A new variant base invalidates any previously located gene (it was found
        # for the old sequence), so clear it before loading the new one.
        self._located_feature = None
        seq_type = detect_sequence_type(raw)
        try:
            if seq_type == "nucleotide":
                table = int(self._app.config_manager.get_config().translation_table)
                dna = sanitize_sequence(raw, alphabet="".join(sorted(NUCLEOTIDE_ALPHABET)))
                if not dna:
                    self._status_label.setText(f"Sequence from {source} is empty after cleaning.")
                    return
                # Translate with the configured table to confirm it is valid and
                # to display the protein the user will work with.
                protein = translate_dna_to_protein(raw, table=table)
                stored, old_name = self._commit_and_clear_if_changed(dna, keep_identifiers=keep_identifiers)
                with self._suppress_loading():
                    self._dna_box.set_content(dna)
                self._last_dna = dna
                self._current_sequence_name = new_sequence_name
                # Mutations are protein-coordinate, so show the translated protein.
                self._show_sequence_view(protein, is_protein=True)
                self._maybe_set_default_prefix()
                self._status_label.setText(
                    self._rollover_note(stored, old_name)
                    + f"Loaded DNA from {source}: {len(dna)} bp → protein {len(protein)} aa "
                    f"(table {table}). First 10 aa: {protein[:10]}"
                )
            elif seq_type == "protein":
                cleaned = sanitize_sequence(raw, alphabet="".join(sorted(PROTEIN_ALPHABET)))
                stored, old_name = self._commit_and_clear_if_changed(cleaned, keep_identifiers=keep_identifiers)
                with self._suppress_loading():
                    self._dna_box.set_content(cleaned)
                self._last_dna = cleaned
                self._current_sequence_name = new_sequence_name
                self._show_sequence_view(cleaned, is_protein=True)
                self._maybe_set_default_prefix()
                self._status_label.setText(
                    self._rollover_note(stored, old_name) + f"Loaded protein from {source}: {len(cleaned)} aa "
                    f"(note: the workflow needs a DNA template)."
                )
            else:
                stripped = raw.strip()
                stored, old_name = self._commit_and_clear_if_changed(stripped, keep_identifiers=keep_identifiers)
                with self._suppress_loading():
                    self._dna_box.set_content(stripped)
                self._last_dna = stripped
                self._current_sequence_name = new_sequence_name
                self._show_sequence_view(stripped, is_protein=False)
                self._maybe_set_default_prefix()
                self._status_label.setText(
                    self._rollover_note(stored, old_name)
                    + f"Loaded sequence from {source} (type could not be detected)."
                )
        except Exception as exc:
            self._status_label.setText(f"Could not load sequence from {source}: {exc}")

    def _commit_and_clear_if_changed(self, new_sequence: str, keep_identifiers: bool = False) -> tuple[int, str | None]:
        """
        Commit + clear when the new sequence differs from the one currently loaded.

        :param new_sequence: the sanitised sequence about to be loaded.
        :param keep_identifiers: pass through to :meth:`_commit_and_clear`.
        :return: ``(count, old_name)`` as from :meth:`_commit_and_clear`.
        """
        if self._last_dna and new_sequence != self._last_dna:
            return self._commit_and_clear(keep_identifiers=keep_identifiers)
        return 0, None

    @staticmethod
    def _rollover_note(stored: int, old_name: str | None) -> str:
        """Return the status prefix describing a committed previous sequence."""
        if stored:
            return f"Stored {stored} variant(s) for {old_name} in the databank; inputs cleared. "
        return ""

    @contextmanager
    def _suppress_loading(self) -> Iterator[None]:
        """Temporarily ignore DNA-box change signals during programmatic edits."""
        self._loading_depth += 1
        try:
            yield
        finally:
            self._loading_depth -= 1

    def _maybe_set_default_prefix(self) -> None:
        """Default the variant prefix (and Project name) once a sequence is loaded."""
        if not self._prefix_edit.text().strip():
            default = self._default_prefix()
            if default:
                if self._sanitize_name(self._pdb_edit.text()):
                    source = "pdb"
                elif self._sanitize_name(self._uniprot_edit.text()):
                    source = "uniprot"
                else:
                    source = "uniparc"
                self._set_prefix(default, source)
        self._maybe_set_project_name()

    def _show_sequence_view(self, sequence: str, is_protein: bool) -> None:
        """
        Populate and show the sequence view for a newly loaded sequence.

        :param sequence: the one-letter sequence to display.
        :param is_protein: whether the sequence is a protein.
        """
        # Pick up the current residue colour scheme (may have changed in Settings).
        self._sequence_view.set_scheme(str(self._app.config_manager.get_config().residue_color_scheme))
        if sequence:
            self._sequence_view.set_sequence(sequence, is_protein)
            self._sequence_view.show()
        else:
            self._sequence_view.hide()

    def _on_mutation_selected(self, mutation: str) -> None:
        """
        Add a mutation picked in the sequence view to the current variant line.

        The mutation is appended (comma-separated) to the last line of the box —
        the variant currently being built — so several mutations accumulate on one
        line. If that last line is a blank "new variant" line, the mutation starts
        it; otherwise it is appended to the last line's existing mutations. Picking
        a mutation therefore never merges into the *previous* variant line.

        :param mutation: the mutation string (e.g. ``"A123B"``).
        """
        # Use the raw block structure (a blank "new variant" line is preserved as
        # a trailing empty entry), not the stripped content.
        blocks = self._raw_lines()
        if not blocks or blocks[-1]:
            # No pending blank line: append to the last (non-blank) variant line,
            # or start the first line if the box is empty.
            if blocks:
                blocks[-1] = f"{blocks[-1]},{mutation}"
            else:
                blocks = [mutation]
        else:
            # A blank "new variant" line is pending: start it with this mutation.
            blocks[-1] = mutation
        self._mutations_box.set_content("\n".join(blocks))
        self._mutations_box.moveCursor(QTextCursor.MoveOperation.End)
        self._status_label.setText(f"Added mutation {mutation} to variant {len(self._variant_lines())}.")

    def _raw_lines(self) -> list[str]:
        """
        Return the full line structure of the mutations box (rstripped).

        Unlike :meth:`_variant_lines`, this preserves a trailing blank "new
        variant" line (a line the user has started but not yet filled), so the
        block structure matches what the cursor sees.

        :return: list of lines (last may be ``""``).
        """
        return [line.rstrip() for line in self._mutations_box.toPlainText().split("\n")]

    def _variant_lines(self) -> list[str]:
        """
        Return the non-blank variant lines of the mutations box (rstripped).

        :return: list of variant lines, each holding comma-separated mutations.
        """
        lines = self._raw_lines()
        while lines and not lines[-1]:
            lines.pop()
        return lines

    def _add_variant_line(self) -> None:
        """Add a new (empty) variant line and place the cursor on it."""
        text = self._mutations_box.toPlainText()
        blocks = text.split("\n")
        # Collapse any existing trailing blank line(s) so a repeated click does not
        # stack empty lines; then add exactly one fresh variant line.
        while blocks and not blocks[-1]:
            blocks.pop()
        blocks.append("")
        self._mutations_box.set_content("\n".join(blocks))
        self._mutations_box.moveCursor(QTextCursor.MoveOperation.End)
        self._mutations_box.setFocus()
        self._status_label.setText("Added a new variant line — enter its mutations (comma-separated).")

    # ------------------------------------------------------------------
    # Mutation extraction (align a variant FASTA against a Variant base sequence)
    # ------------------------------------------------------------------

    def _refresh_extract_sequences(self) -> None:
        """
        Populate the extractor's Variant base-sequence combo.

        The first entry is the sequence currently loaded in the DNA box (if any);
        the remaining entries are the protein sequences stored in the database
        (constructed variants with a DNA, then saved Variant base sequences).

        :return: None.
        """
        from primut.io import databank_io, variant_base_io

        current = self._extract_variant_base_combo.currentText()
        self._extract_entries: list[dict[str, str]] = []
        self._extract_variant_base_combo.blockSignals(True)
        self._extract_variant_base_combo.clear()

        # The sequence currently in the extractor's Variant base box (e.g. fetched from a
        # database) is the natural reference for this path.
        variant_base_box_seq = self._extract_variant_base_box.get_content().strip()
        if variant_base_box_seq:
            display = "(Variant base protein in the box)"
            self._extract_variant_base_combo.addItem(display)
            self._extract_entries.append({"display": display, "seq": variant_base_box_seq})
        # A sequence pasted into the main DNA box is also a valid reference.
        box_seq = self._dna_box.get_content().strip()
        if box_seq:
            display = "(current sequence in the box)"
            self._extract_variant_base_combo.addItem(display)
            self._extract_entries.append({"display": display, "seq": box_seq})

        engine = self._app.engine
        try:
            table = int(self._app.config_manager.get_config().translation_table)
            # Constructed variants that carry a DNA, then saved Variant base sequences.
            for v in databank_io.search_variants(engine, ""):
                if not v.dna:
                    continue
                protein = _dna_to_protein(v.dna, table)
                if not protein:
                    continue
                display = f"{v.label}   ·   {v.project or 'no project'}"
                self._extract_variant_base_combo.addItem(display)
                self._extract_entries.append({"display": display, "seq": protein})
            for variant_base in variant_base_io.load_variant_base_sequences(engine):
                if not variant_base.dna:
                    continue
                protein = _dna_to_protein(variant_base.dna, table)
                if not protein:
                    continue
                display = f"{variant_base.name}   (Variant base)"
                self._extract_variant_base_combo.addItem(display)
                self._extract_entries.append({"display": display, "seq": protein})
        except Exception as exc:
            self._extract_variant_base_combo.blockSignals(False)
            self._status_label.setText(f"Could not list variant base sequences: {exc}")
            self._update_path_iii_state()
            return

        if current and any(e["display"] == current for e in self._extract_entries):
            self._extract_variant_base_combo.setCurrentText(current)
        elif self._extract_entries:
            self._extract_variant_base_combo.setCurrentIndex(0)
        else:
            self._extract_variant_base_combo.addItem("(no variant base sequence available)")
        self._extract_variant_base_combo.blockSignals(False)
        self._update_path_iii_state()

    def _choose_extract_fasta(self) -> None:
        """Open a file picker for the variant protein FASTA."""
        path, _ = QFileDialog.getOpenFileName(self, "Choose Variant FASTA", "", "FASTA (*.fasta *.fa)")
        if path:
            self._extract_fasta_edit.setText(path)

    def _extract_and_add(self) -> None:
        """
        Align each variant FASTA sequence against the chosen Variant base and add the extracted mutations.

        Each variant FASTA record is aligned against the chosen variant base sequence;
        the detected mutations are appended to the mutations box, one variant per
        line (comma-separated within a variant).

        :return: None.
        """
        from primut.core.alignment import find_mutations_from_alignment
        from primut.io.fasta import read_fasta

        index = self._extract_variant_base_combo.currentIndex()
        if index < 0 or index >= len(self._extract_entries):
            self._status_label.setText("Choose a variant base sequence first.")
            return
        variant_base_seq = self._extract_entries[index]["seq"]
        fasta_path = self._extract_fasta_edit.text().strip()
        if not variant_base_seq:
            self._status_label.setText("The chosen variant base sequence is empty.")
            return
        if not fasta_path:
            self._status_label.setText("Choose a variant FASTA file first.")
            return
        try:
            records = read_fasta(fasta_path)
        except Exception as exc:
            self._status_label.setText(f"Could not read the variant FASTA: {exc}")
            return
        if not records:
            self._status_label.setText("The variant FASTA contains no sequences.")
            return

        new_lines: list[str] = []
        total = 0
        for _header, variant_seq in records:
            mutations, _identity, _n = find_mutations_from_alignment(variant_base_seq, variant_seq)
            if mutations:
                new_lines.append(",".join(mutations))
                total += len(mutations)
        if not new_lines:
            self._status_label.setText("No mutations detected (the variant matches the variant base).")
            return

        existing = self._variant_lines()
        combined = existing + new_lines
        self._mutations_box.set_content("\n".join(combined))
        self._status_label.setText(
            f"Extracted {total} mutation(s) across {len(new_lines)} variant(s) and added them to the list."
        )

    def _path3_choose_plasmid(self) -> None:
        """
        Choose (and parse) the plasmid the variant base will be located on.

        Sets the shared :attr:`_plasmid` state and clears any previously located
        gene (the old location is invalid for a different plasmid).

        :return: None.
        """
        from primut.core import plasmid_map

        path, _ = QFileDialog.getOpenFileName(
            self,
            "Choose Plasmid Map",
            "",
            "GenBank (*.gb *.gbk *.genbank *.embl);;FASTA (*.fasta *.fa *.fna);;All files (*)",
        )
        if not path:
            return
        try:
            plasmid = plasmid_map.parse_plasmid(path)
        except Exception as exc:
            self._status_label.setText(f"Could not parse the plasmid: {exc}")
            return
        self._plasmid = plasmid
        self._insertion_position = None
        self._located_feature = None
        self._path3_plasmid_edit.setText(path)
        self._path3_locate_label.setText(f"Loaded plasmid {plasmid.name!r} ({plasmid.length} bp).")
        self._status_label.setText(f"Loaded plasmid {plasmid.name!r} ({plasmid.length} bp).")
        self._update_path_iii_state()

    def _path3_locate_gene(self) -> None:
        """
        Locate the selected Variant base on the uploaded plasmid and arm primer design.

        The best-matching gene feature is found by aligning the variant base protein
        against every gene feature's translation. On a match, the feature's CDS
        becomes the workflow's DNA template and the plasmid DNA immediately
        upstream/downstream of the feature becomes the flanks used for the
        first/last primers (so end-proximal mutations still get a good primer). A
        low match identity is surfaced as a warning (possible annotation error).

        :return: None.
        """
        from primut.core import plasmid_map

        if self._plasmid is None:
            self._status_label.setText("Upload a plasmid map first.")
            return
        protein = self._selected_extract_variant_base().strip()
        if not protein:
            self._status_label.setText("Provide a Variant base protein first.")
            return
        table = int(self._app.config_manager.get_config().translation_table)
        flank = int(self._app.config_manager.get_config().plasmid_flank_bases)
        feature, identity, gene_cds, upstream, downstream = plasmid_map.locate_gene_with_flanks(
            self._plasmid, protein, table=table, upstream=flank, downstream=flank
        )
        if feature is None or not gene_cds:
            self._located_feature = None
            self._path3_locate_label.setText("No matching gene feature found on the plasmid.")
            self._status_label.setText("No gene on the plasmid matches the Variant base protein.")
            self._update_path_iii_state()
            return
        self._located_feature = feature
        # The located CDS is the DNA template for the workflow; set it without
        # triggering a rollover/commit of the previous sequence.
        with self._suppress_loading():
            self._dna_box.set_content(gene_cds)
        self._last_dna = gene_cds
        self._set_base_status("III", f"located {feature.name!r} on {self._plasmid.name!r}")
        note = "" if identity >= 0.9 else "  (low match — check the annotation!)"
        self._path3_locate_label.setText(
            f"Located {feature.name!r} at {feature.location} "
            f"(identity {identity * 100:.0f}%, CDS {len(gene_cds)} bp, "
            f"flanks {len(upstream)}+{len(downstream)} bp){note}."
        )
        self._status_label.setText(
            f"Located {feature.name!r} at {feature.location} (identity {identity * 100:.0f}%). "
            f"Primer design will use the flanking plasmid DNA.{note}"
        )

    # ------------------------------------------------------------------
    # Sequence identity, default prefix, and variant committing
    # ------------------------------------------------------------------

    @staticmethod
    def _sanitize_name(name: str) -> str:
        """
        Reduce a name to ``[A-Z0-9_]`` for use in a variant label.

        :param name: the raw name (PDB code, UniProt accession, or prefix).
        :return: the sanitized name, upper-cased.
        """
        return "".join(ch for ch in name.upper() if ch.isalnum() or ch == "_").strip()

    def _sequence_name(self) -> str:
        """
        Return the canonical name of the currently loaded sequence.

        Used to name committed variants so the label includes the sequence.

        :return: the sequence name (PDB/UniProt if known, else the prefix, else ``"Variant base"``).
        """
        if self._current_sequence_name:
            return self._sanitize_name(self._current_sequence_name)
        prefix = self._prefix_edit.text().strip().rstrip("-").strip()
        if prefix:
            return self._sanitize_name(prefix)
        pdb = self._pdb_edit.text().strip()
        if pdb:
            return self._sanitize_name(pdb)
        acc = self._uniprot_edit.text().strip()
        if acc:
            return self._sanitize_name(acc)
        return "Variant base"

    def _project_name(self) -> str:
        """
        Return the project name to tag committed variants with.

        Uses the Project name field when it is filled in, otherwise falls back
        to the sequence name so variants are still grouped sensibly.

        :return: the project name (non-empty).
        """
        name = self._project_edit.text().strip()
        if name:
            return name
        return self._sequence_name()

    def _maybe_set_project_name(self) -> None:
        """Default the Project name field to the sequence name if it is empty."""
        if self._project_edit.text().strip():
            return
        self._project_edit.setText(self._sequence_name())

    def _default_prefix(self) -> str:
        """
        Return the default variant prefix from the entered PDB / UniProt / UniParc ID.

        :return: ``"<PDB>-"``, ``"<UniProt>-"``, or ``"<UniParc>-"`` (PDB preferred),
            or ``""`` if none.
        """
        pdb = self._sanitize_name(self._pdb_edit.text())
        if pdb:
            return f"{pdb}-"
        acc = self._sanitize_name(self._uniprot_edit.text())
        if acc:
            return f"{acc}-"
        up = self._sanitize_name(self._uniparc_edit.text())
        if up:
            return f"{up}-"
        return ""

    def _set_prefix(self, text: str, source: str | None) -> None:
        """
        Set the variant prefix programmatically (without tripping the edit hook).

        :param text: the prefix text.
        :param source: ``"pdb"``, ``"uniprot"``, ``"uniparc"``, or ``None`` for a manual value.
        """
        self._prefix_depth += 1
        try:
            self._prefix_edit.setText(text)
        finally:
            self._prefix_depth -= 1
        self._prefix_source = source

    def _on_prefix_edited(self) -> None:
        """Mark the prefix as user-edited so identifier changes stop overriding it."""
        if self._prefix_depth:
            return
        self._prefix_source = None

    def _on_identifier_changed(self) -> None:
        """Keep the prefix in sync with the PDB / UniProt / UniParc ID while following."""
        pdb = self._sanitize_name(self._pdb_edit.text())
        acc = self._sanitize_name(self._uniprot_edit.text())
        up = self._sanitize_name(self._uniparc_edit.text())
        desired = f"{pdb}-" if pdb else (f"{acc}-" if acc else (f"{up}-" if up else ""))
        if desired:
            following = self._prefix_source in ("pdb", "uniprot", "uniparc")
            if following or not self._prefix_edit.text().strip():
                self._set_prefix(desired, "pdb" if pdb else ("uniprot" if acc else "uniparc"))
        elif self._prefix_source in ("pdb", "uniprot", "uniparc"):
            # The identifier was cleared; stop following (leave the text as-is).
            self._prefix_source = None

    def _commit_variants(self) -> int:
        """
        Store each variant line in the databank, named to include the sequence.

        Labels are ``<sequence-name>-<NN>``. A variant whose mutation set is
        already recorded under this sequence name is skipped (idempotent), so the
        method can safely be called both after a run and when the sequence changes.

        :return: the number of variants newly stored.
        """
        from primut.io import databank_io

        lines = [line for line in (ln.strip() for ln in self._mutations_box.get_content().splitlines()) if line]
        if not lines or not self._last_dna:
            return 0
        engine = self._app.engine
        name = self._sequence_name()
        prefix = f"{name}-"
        dna = self._last_dna
        existing = databank_io.load_databank(engine)
        seq_labels = [label for label in existing if label.startswith(prefix)]
        next_num = (
            max((int(label[len(prefix) :]) for label in seq_labels if label[len(prefix) :].isdigit()), default=0) + 1
        )
        recorded = {frozenset(existing[label].split(",")) for label in seq_labels}
        committed = 0
        for line in lines:
            mutations = [m.strip() for m in line.split(",") if m.strip()]
            key = frozenset(mutations)
            if not mutations or key in recorded:
                continue
            label = f"{prefix}{next_num:02d}"
            while label in existing:
                next_num += 1
                label = f"{prefix}{next_num:02d}"
            databank_io.add_variant(
                engine, label, ",".join(mutations), dna=dna, variant_base_label=name, project=self._project_name()
            )
            existing[label] = ",".join(mutations)
            recorded.add(key)
            next_num += 1
            committed += 1
        return committed

    def _clear_inputs(self, keep_identifiers: bool = False) -> None:
        """
        Clear the sequence/variant inputs (programmatic; signals suppressed).

        :param keep_identifiers: when ``True`` (a fetch), the PDB/UniProt fields
            are kept because they identify the sequence just loaded.
        """
        self._loading_depth += 1
        self._prefix_depth += 1
        try:
            self._dna_box.set_content("")
            self._mutations_box.set_content("")
            self._project_edit.setText("")
            self._prefix_edit.setText("")
            if not keep_identifiers:
                self._pdb_edit.setText("")
                self._uniprot_edit.setText("")
            self._max_muts_spin.setValue(1)
            self._mode_combo.setCurrentIndex(0)
            self._skip_databank_check.setChecked(False)
        finally:
            self._loading_depth -= 1
            self._prefix_depth -= 1
        self._last_dna = ""
        self._current_sequence_name = None
        self._prefix_source = None
        self._located_feature = None
        self._sequence_view.set_sequence("", is_protein=False)
        self._sequence_view.hide()

    def _on_dna_text_changed(self) -> None:
        """
        Detect a manually pasted / replaced sequence and roll over to it.

        When the box changes to a *substantial* sequence that differs from the
        one currently loaded (and the change was not programmatic), the previous
        variants are committed to the databank and the inputs are cleared before
        the new sequence is processed. Short edits (typing a few bases) are
        ignored so character-by-character entry does not trigger a rollover.

        :return: None.
        """
        if self._loading_depth:
            return
        new_content = self._dna_box.get_content()
        if new_content and len(new_content) >= self._MIN_SEQUENCE_LEN and new_content != self._last_dna:
            # A (new) sequence was pasted / typed over the previous one.
            self._apply_sequence(new_content, source="paste")
        else:
            self._last_dna = new_content
        # Refresh the (shared) Variant-base state.
        self._update_base_tab_state()

    def _commit_and_clear(self, keep_identifiers: bool = False) -> tuple[int, str | None]:
        """
        Commit the current variants for the loaded sequence and clear the inputs.

        :param keep_identifiers: pass through to :meth:`_clear_inputs`.
        :return: ``(count, old_name)`` — the number of variants committed and the
            name they were stored under (``None`` when nothing was committed).
        """
        if not self._last_dna:
            return 0, None
        old_name = self._sequence_name()
        committed = self._commit_variants()
        self._clear_inputs(keep_identifiers=keep_identifiers)
        return committed, (old_name if committed else None)

    def _run_workflow(self) -> None:
        """Run the complete primer + protocol workflow (delegates to core)."""
        # Sanitise the raw box content (strips a FASTA header, whitespace, and
        # upper-cases) so a pasted plain DNA sequence cannot crash the workflow.
        from primut.core.sequence import sanitize_sequence, translate_dna_to_protein

        dna = sanitize_sequence(self._dna_box.get_content(), alphabet="ACGT")
        if not dna:
            self._status_label.setText("No DNA sequence provided.")
            return
        self._status_label.setText("Running workflow…")
        self.update()
        # Capture the inputs (for the persisted workflow) on the GUI thread.
        mutations_raw = self._mutations_box.get_content().strip()
        prefix = self._prefix_edit.text().strip()
        pdb_code = self._pdb_edit.text().strip() or None
        uniprot_accession = self._uniprot_edit.text().strip() or None
        max_muts = self._max_muts_spin.value()
        mode = self._mode_combo.currentText()
        out_dir = self._output_edit.text().strip() or "."
        skip_databank = self._skip_databank_check.isChecked()
        # Plasmid for gene insertion: capture the flanking DNA on the GUI thread so
        # the background worker stays pure. When a plasmid + insertion point are
        # set, the first/last primers are designed against these flanks.
        plasmid_upstream, plasmid_downstream = self._capture_plasmid_flanks()
        # Derive the protein for provenance (best effort; the workflow needs DNA).
        protein = self._dna_box.get_content().strip()
        if sanitize_sequence(protein, alphabet="ACGT"):
            table = int(self._app.config_manager.get_config().translation_table)
            try:
                translated = translate_dna_to_protein(protein, table=table)
            except ValueError:
                translated = ""
            if translated:
                protein = translated

        def _work() -> dict[str, Any]:
            from pathlib import Path

            from primut.core.build_order import BuildOrderPlanner
            from primut.core.primer_design import PrimerGenerator
            from primut.io import primer_io
            from primut.protocol import export_protocol
            from primut.protocol_html import render_html

            generator = PrimerGenerator()
            lines = [line.strip() for line in mutations_raw.splitlines() if line.strip()]
            variant_input = [[m.strip() for m in line.split(",") if m.strip()] for line in lines]
            all_mutations = [mut for v in variant_input for mut in v]
            if plasmid_upstream or plasmid_downstream:
                # Gene insertion: the DNA is the single source of truth; the first
                # and last primers span the gene↔plasmid junctions using the real
                # plasmid flanking DNA captured above.
                primer_sets = generator.generate_insertion_primers(
                    dna, plasmid_upstream, plasmid_downstream, all_mutations
                )
            else:
                primer_sets = generator.generate_primers(dna, all_mutations)
            planner = BuildOrderPlanner(
                variant_input=variant_input,
                max_mutations_per_step=max_muts,
                variant_prefix=prefix,
                primer_sets=[ps.__dict__ for ps in primer_sets],
                skip_databank=skip_databank,
                mode=mode,
            )
            protocol = planner.plan()
            result = export_protocol(protocol, out_dir, html=True, pdf=True, json=True)
            # Persist the primer sets so the Primer page can list them (the CLI
            # does the same; the GUI previously only wrote the protocol files).
            from primut.io.output_naming import prefixed_filename

            out_path = Path(out_dir)
            out_path.mkdir(parents=True, exist_ok=True)
            primer_io.primer_sets_to_json(
                primer_sets, out_path / prefixed_filename(primer_io.PRIMER_JSON_FILENAME, prefix)
            )
            return {
                "protocol": protocol,
                "html": render_html(protocol),
                "export": result,
                "dna": dna,
                "protein": protein,
            }

        self._app._run_in_background(
            _work,
            lambda r: self._on_workflow_done(
                r, prefix, dna, protein, pdb_code, uniprot_accession, mutations_raw, max_muts, mode
            ),
            lambda exc: self._status_label.setText(f"Error: {exc}"),
        )

    def _protocol_page(self) -> ProtocolPage | None:
        """
        Return the Protocol Results page, or ``None`` if it is not available.

        :return: the :class:`ProtocolPage` widget, or ``None``.
        """
        from primut.gui.pages.protocol_page import ProtocolPage

        page = self._app._page("ProtocolPage")
        return page if isinstance(page, ProtocolPage) else None

    def _primer_page(self) -> PrimerPage | None:
        """
        Return the Primer page, or ``None`` if it is not available.

        :return: the :class:`PrimerPage` widget, or ``None``.
        """
        from primut.gui.pages.primer_page import PrimerPage

        page = self._app._page("PrimerPage")
        return page if isinstance(page, PrimerPage) else None

    def _on_workflow_done(
        self,
        result: dict[str, Any],
        prefix: str,
        dna: str,
        protein: str,
        pdb_code: str | None,
        uniprot_accession: str | None,
        mutations_raw: str,
        max_muts: int,
        mode: str,
    ) -> None:
        """
        Persist a completed workflow and show its HTML protocol in the window.

        :param result: the dict returned by the background worker.
        :param prefix: the variant prefix used.
        :param dna: the variant base DNA used.
        :param protein: the variant base protein (best-effort).
        :param pdb_code: the PDB identifier, or ``None``.
        :param uniprot_accession: the UniProt accession, or ``None``.
        :param mutations_raw: the raw target-mutations text.
        :param max_muts: the max mutations per step.
        :param mode: the protocol mode.
        """
        from primut.io import workflow_io

        protocol = result["protocol"]
        html = result["html"]
        out_dir = self._output_edit.text().strip() or "."
        # Remember the export location so the Primer list and "Open HTML in
        # browser" find the files this run just wrote.
        self._app.output_dir = out_dir

        # Persist the workflow so it can be recalled later.
        base_name = prefix.replace("-", " ").strip() or "workflow"
        from datetime import datetime

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        name = workflow_io.unique_workflow_name(self._app.engine, f"{base_name} {stamp}")
        try:
            workflow_io.save_workflow(
                self._app.engine,
                name=name,
                dna=dna,
                protein=protein,
                pdb_code=pdb_code,
                uniprot_accession=uniprot_accession,
                mutations=mutations_raw,
                variant_prefix=prefix,
                max_mutations_per_step=max_muts,
                protocol_mode=mode,
                protocol=protocol,
                html=html,
            )
        except Exception as exc:
            self._status_label.setText(f"Workflow complete, but saving to the database failed: {exc}")

        # Update the databank entry for each variant of this run (idempotent).
        variants_stored = self._commit_variants()

        # Show the rendered HTML protocol in the main window.
        protocol_page = self._protocol_page()
        if protocol_page is not None:
            protocol_page.show_protocol_html(html, protocol)
            self._app.show_frame("ProtocolPage")
        # Refresh the primer list with this run's primer sets.
        primer_page = self._primer_page()
        if primer_page is not None:
            primer_page._refresh()
        self._refresh_workflows()
        variant_note = f" {variants_stored} new variant(s) stored in the databank." if variants_stored else ""
        export = result["export"]
        html_name = export.html_path.name if export.html_path is not None else "mutagenesis_protocol.html"
        self._status_label.setText(
            f"Workflow complete — saved as {name!r}.{variant_note} "
            f"Protocol shown below; files in {out_dir} (e.g. {html_name})."
        )

    def _refresh_workflows(self) -> None:
        """Reload the saved-workflows combo box from the database."""
        from primut.io import workflow_io

        current = self._workflows_combo.currentText()
        self._workflows_combo.blockSignals(True)
        self._workflows_combo.clear()
        try:
            workflows = workflow_io.list_workflows(self._app.engine)
        except Exception as exc:
            self._workflows_combo.blockSignals(False)
            self._status_label.setText(f"Could not load saved workflows: {exc}")
            return
        self._workflows_combo.addItems([wf.name for wf in workflows])
        # Restore the previous selection if it still exists.
        if current in [wf.name for wf in workflows]:
            self._workflows_combo.setCurrentText(current)
        self._workflows_combo.blockSignals(False)

    def load_workflow_inputs(self, payload: dict[str, Any]) -> None:
        """
        Populate the input widgets from a saved-workflow payload.

        :param payload: a dictionary as returned by
            :func:`primut.io.workflow_io.workflow_payload`.
        """
        if payload.get("dna"):
            self._dna_box.set_content(payload["dna"])
        if payload.get("mutations"):
            self._mutations_box.set_content(payload["mutations"])
        self._prefix_edit.setText(payload.get("variant_prefix") or "")
        self._max_muts_spin.setValue(int(payload.get("max_mutations_per_step") or 1))
        mode_idx = self._mode_combo.findText(payload.get("protocol_mode") or "")
        if mode_idx >= 0:
            self._mode_combo.setCurrentIndex(mode_idx)
        if payload.get("pdb_code"):
            self._pdb_edit.setText(payload["pdb_code"])
        if payload.get("uniprot_accession"):
            self._uniprot_edit.setText(payload["uniprot_accession"])
        # Track the recalled sequence so a later change commits under its name.
        if payload.get("dna"):
            self._last_dna = self._dna_box.get_content()
            self._current_sequence_name = payload.get("pdb_code") or payload.get("uniprot_accession")

    def _recall_workflow(self) -> None:
        """Restore the selected saved workflow's inputs and show its protocol."""
        name = self._workflows_combo.currentText()
        if not name:
            self._status_label.setText("No saved workflow selected.")
            return
        if self._app.recall_workflow(name):
            self._workflows_combo.setCurrentText(name)
            self._status_label.setText(f"Recalled workflow {name!r}; its protocol is shown.")
        else:
            self._status_label.setText(f"Saved workflow {name!r} not found.")

    def _delete_workflow(self) -> None:
        """Delete the selected saved workflow."""
        from primut.io import workflow_io

        name = self._workflows_combo.currentText()
        if not name:
            self._status_label.setText("No saved workflow selected.")
            return
        if workflow_io.delete_workflow(self._app.engine, name):
            self._status_label.setText(f"Deleted workflow {name!r}.")
        else:
            self._status_label.setText(f"Could not find workflow {name!r} to delete.")
        self._refresh_workflows()

    def _undo_last(self) -> None:
        """Undo the last change (databank/Variant base undo)."""
        if self._app.undo_stack:
            self._app.undo_stack.pop()
            self._status_label.setText("Undone.")
        else:
            self._status_label.setText("Nothing to undo.")


def _dna_to_protein(dna: str, table: int) -> str:
    """
    Translate a DNA sequence to protein (best effort, for the extractor's Variant base list).

    :param dna: the DNA sequence (may carry a FASTA header / whitespace).
    :param table: the genetic-code table number.
    :return: the one-letter protein sequence, or ``""`` if it is not DNA or the
        translation fails.
    """
    from primut.core.sequence import detect_sequence_type, sanitize_sequence, translate_dna_to_protein

    clean = sanitize_sequence(dna, alphabet="ACGT")
    if not clean or detect_sequence_type(clean) != "nucleotide":
        return ""
    try:
        return translate_dna_to_protein(clean, table=table)
    except ValueError:
        return ""
