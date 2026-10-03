"""
Plasmid page: full-screen plasmid map for locating and working with a gene.

A dedicated page that shows the :class:`~primut.gui.plasmid_map_widget.PlasmidMapWidget`
at full size. The default workflow:

1. **Upload** an annotated plasmid map (a GenBank/EMBL file whose plasmid already
   contains the gene of interest). The map shows the backbone, the annotated
   features (genes/CDS as arcs), and the nucleotide bases + every-10th numbers.
2. **Select the gene** on the map — either pick it from the *Gene* list (the
   plasmid's annotated CDS/gene features) or press **Find gene** to upload a
   protein FASTA. The uploaded protein is aligned against each annotated CDS to
   *find and mark* the matching gene, and to *check whether the GenBank gene
   annotation is correct* (the match identity is reported).
3. The **uploaded protein sequence always takes priority** over the GenBank
   annotation: it is the authoritative gene protein, and "Find gene" determines
   which feature is the gene. The selected gene is highlighted on the map and its
   CDS + protein are shown in the result view below.

The map is also interactive for the *insertion* use case: clicking the backbone
selects an insertion position, and **Insert gene** splices the current Variant base gene
(from the New Project page) into the plasmid at that site, storing the full-length
construct in the DNA sequence databank (role = plasmid) and switching to a result
view.

A stored plasmid construct can also be opened here directly (e.g. by double-clicking
its row in the sequence databank), which re-renders the full-screen result view.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from primut.gui.plasmid_map_widget import PlasmidMapWidget
from primut.gui.widgets import PlaceholderTextEdit, ScrollableFrame

if TYPE_CHECKING:
    from primut.core.plasmid_map import Plasmid, PlasmidFeature
    from primut.gui.alignment_colors import AlignmentColorScheme
    from primut.gui.app import MutagenesisApp


#: Colour used to mark the inserted gene arc.
_GENE_ARC_COLOR = "#4CAF50"

#: Colour used to highlight the selected gene (a feature already on the plasmid).
_SELECTED_GENE_COLOR = "#F59E0B"

#: Identity (0-1) at or above which a "Find gene" match is considered a confident
#: annotation (the uploaded protein matches the GenBank-annotated CDS).
_ANNOTATION_CONFIDENT = 0.95


class PlasmidPage(ScrollableFrame):
    """Full-screen plasmid map for selecting a gene-insertion position."""

    def __init__(self, parent: QWidget, app: MutagenesisApp) -> None:
        """
        Create the plasmid page.

        :param parent: the parent container (unused; kept for API symmetry).
        :param app: the main application.
        """
        super().__init__(parent)
        del parent
        self._app = app
        layout = self.layout()
        palette = app.active_palette

        self._plasmid: Plasmid | None = None
        self._gene: str = ""
        self._gene_name: str = ""
        self._construct_name: str = ""
        self._plasmid_meta: dict[str, Any] = {}
        # Gene-of-interest state: the annotated feature selected on the map, and the
        # authoritative (uploaded) protein that takes priority over the annotation.
        self._selected_gene_feature: PlasmidFeature | None = None
        self._selected_gene_protein: str = ""
        # Maps a gene combo display string back to its feature index (for the combo).
        self._gene_feature_index: list[int] = []

        heading = QLabel("Plasmid — Gene selection & insertion")
        heading.setProperty("role", "heading")
        heading.setStyleSheet(f"color: {palette.fg};")
        layout.addWidget(heading, alignment=Qt.AlignmentFlag.AlignLeft)

        # Controls row: upload, gene label, insert/back buttons.
        controls = QWidget()
        ctrl = QHBoxLayout(controls)
        ctrl.setContentsMargins(0, 0, 0, 0)
        upload = QPushButton("Upload plasmid map")
        upload.setCursor(Qt.CursorShape.PointingHandCursor)
        upload.setToolTip("Load an annotated plasmid (GenBank/EMBL/FASTA) that contains the gene of interest")
        upload.clicked.connect(self._upload_plasmid)
        ctrl.addWidget(upload)
        self._gene_label = QLabel("Gene: not loaded")
        self._gene_label.setStyleSheet(f"color: {palette.fg_secondary};")
        self._gene_label.setWordWrap(True)
        ctrl.addWidget(self._gene_label, 1)
        self._insert_button = QPushButton("Insert gene")
        self._insert_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._insert_button.setToolTip(
            "Splice the current Variant base gene (New Project page) into the plasmid at the clicked position"
        )
        self._insert_button.setEnabled(False)
        self._insert_button.clicked.connect(self._insert_gene)
        ctrl.addWidget(self._insert_button)
        self._back_button = QPushButton("← New selection")
        self._back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._back_button.setVisible(False)
        self._back_button.clicked.connect(self._back_to_selection)
        ctrl.addWidget(self._back_button)
        layout.addWidget(controls)

        # Gene selection row: pick the gene of interest from the annotated features,
        # or "Find gene" to locate it from an uploaded protein FASTA.
        gene_row = QWidget()
        gene_row_layout = QHBoxLayout(gene_row)
        gene_row_layout.setContentsMargins(0, 4, 0, 0)
        gene_row_layout.setSpacing(8)
        gene_row_layout.addWidget(QLabel("Gene:"))
        self._gene_combo = QComboBox()
        self._gene_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._gene_combo.setToolTip("The gene of interest, chosen from the plasmid's annotated CDS/gene features.")
        self._gene_combo.currentIndexChanged.connect(self._on_gene_selected)
        gene_row_layout.addWidget(self._gene_combo, 1)
        find_btn = QPushButton("Find gene")
        find_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        find_btn.setToolTip(
            "Upload a protein FASTA. It is aligned against the annotated CDS to find "
            "and mark the matching gene, and to check the GenBank annotation."
        )
        find_btn.clicked.connect(self._find_gene)
        gene_row_layout.addWidget(find_btn)
        layout.addWidget(gene_row)

        self._status_label = QLabel("Upload a plasmid map to begin.")
        self._status_label.setStyleSheet(f"color: {palette.fg_secondary};")
        self._status_label.setWordWrap(True)
        layout.addWidget(self._status_label, alignment=Qt.AlignmentFlag.AlignLeft)

        # The full-size plasmid map.
        from primut.gui.theme import scale_factor

        map_size = round(560 * scale_factor())
        self._map = PlasmidMapWidget()
        self._map.set_show_bases(True)
        self._map.setFixedSize(map_size, map_size)
        self._map.position_selected.connect(self._on_position_selected)
        # Colour the DNA/protein rings with the alignment scheme from Settings.
        from primut.gui.alignment_colors import parse_alignment_scheme

        self._map.set_alignment_scheme(parse_alignment_scheme(app.config_manager.get_config().alignment_color_scheme))
        map_scroll = QScrollArea()
        map_scroll.setWidget(self._map)
        map_scroll.setWidgetResizable(True)
        map_scroll.setFixedHeight(map_size)
        layout.addWidget(map_scroll)

        # Selected-gene result area: the located/selected gene's CDS + protein.
        self._gene_result_frame = QFrame()
        gene_result_layout = QVBoxLayout(self._gene_result_frame)
        gene_result_layout.setContentsMargins(0, 6, 0, 0)
        gene_result_layout.setSpacing(4)
        self._gene_result_title = QLabel("")
        self._gene_result_title.setStyleSheet(f"color: {palette.fg}; font-weight: bold;")
        gene_result_layout.addWidget(self._gene_result_title)
        self._gene_cds_display = PlaceholderTextEdit(placeholder="")
        self._gene_cds_display.setReadOnly(True)
        gene_result_layout.addWidget(self._gene_cds_display)
        self._gene_protein_label = QLabel("")
        self._gene_protein_label.setStyleSheet(f"color: {palette.fg_secondary};")
        gene_result_layout.addWidget(self._gene_protein_label)
        self._gene_protein_display = PlaceholderTextEdit(placeholder="")
        self._gene_protein_display.setReadOnly(True)
        gene_result_layout.addWidget(self._gene_protein_display)
        self._gene_result_frame.setVisible(False)
        layout.addWidget(self._gene_result_frame)

        # Result area: the construct's DNA + protein translation underneath.
        self._result_frame = QFrame()
        result_layout = QVBoxLayout(self._result_frame)
        result_layout.setContentsMargins(0, 0, 0, 0)
        result_layout.setSpacing(4)
        self._result_title = QLabel("")
        self._result_title.setStyleSheet(f"color: {palette.fg}; font-weight: bold;")
        result_layout.addWidget(self._result_title)
        self._dna_display = PlaceholderTextEdit(placeholder="")
        self._dna_display.setReadOnly(True)
        result_layout.addWidget(self._dna_display)
        self._protein_label = QLabel("")
        self._protein_label.setStyleSheet(f"color: {palette.fg_secondary};")
        result_layout.addWidget(self._protein_label)
        self._protein_display = PlaceholderTextEdit(placeholder="")
        self._protein_display.setReadOnly(True)
        result_layout.addWidget(self._protein_display)
        self._result_frame.setVisible(False)
        layout.addWidget(self._result_frame)

        self._refresh_gene()

    def showEvent(self, event: Any) -> None:
        """Refresh the current gene each time the page is shown."""
        super().showEvent(event)
        self._refresh_gene()

    # ------------------------------------------------------------------
    # Gene source
    # ------------------------------------------------------------------

    def _refresh_gene(self) -> None:
        """
        Load the current gene.

        A gene already selected from the plasmid map (via the gene list or
        "Find gene") takes priority and is preserved; otherwise the Variant base gene is
        taken from the Input page (else the project's Variant base) for the insertion flow.
        """
        from primut.io import variant_base_io

        # A gene selected from the plasmid is authoritative and must not be clobbered.
        if self._selected_gene_feature is not None and self._gene:
            self._gene_label.setText(f"Gene: {self._gene_name}  ({len(self._gene)} bp)  ·  selected from plasmid")
            return

        input_page = self._app._page("InputPage")
        gene = ""
        gene_name = ""
        last_dna = getattr(input_page, "_last_dna", "") or ""
        if last_dna:
            gene = last_dna
            gene_name = self._sequence_name(input_page)
        else:
            # Fall back to the project's Variant base sequence from the database.
            gene, gene_name = self._project_variant_base_gene()
        if gene:
            self._gene = gene
            self._gene_name = gene_name or "Variant base gene"
            self._gene_label.setText(f"Gene: {self._gene_name}  ({len(gene)} bp)")
            self._status_label.setText(
                f"Loaded gene {self._gene_name!r}. Upload a plasmid, then select a gene or set an insertion point."
            )
        else:
            self._gene = ""
            self._gene_name = ""
            self._gene_label.setText(
                "Gene: not loaded (select a gene on the map, or set a Variant base DNA on New Project)"
            )
        del variant_base_io

    def _sequence_name(self, input_page: Any) -> str:
        """Return the Input page's sequence name (best effort)."""
        name_fn = getattr(input_page, "_sequence_name", None)
        if callable(name_fn):
            try:
                return str(name_fn())
            except Exception:
                return ""
        return ""

    def _project_variant_base_gene(self) -> tuple[str, str]:
        """Return the project's Variant base gene ``(dna, name)`` from the database, or empty."""
        from primut.io import databank_io, variant_base_io

        input_page = self._app._page("InputPage")
        project = ""
        project_fn = getattr(input_page, "_project_name", None)
        if callable(project_fn):
            try:
                project = str(project_fn())
            except Exception:
                project = ""
        if not project:
            return "", ""
        variants = databank_io.variants_for_project(self._app.engine, project)
        if not variants:
            return "", ""
        variant_base_label = next((v.variant_base_label for v in variants if v.variant_base_label), "")
        if not variant_base_label:
            return "", ""
        variant_base = variant_base_io.get_variant_base_sequence(self._app.engine, variant_base_label)
        if variant_base is not None and variant_base.dna:
            return variant_base.dna, variant_base.name
        # The variant itself stores the Variant base DNA.
        dna = next((v.dna for v in variants if v.dna), "")
        return dna, variant_base_label

    def apply_alignment_scheme(self, scheme: AlignmentColorScheme) -> None:
        """
        Push a new alignment colour scheme to the plasmid map's rings.

        Called by the app when the Settings alignment-scheme changes, so the map's
        DNA/protein rings recolor to match the variant-alignment view.

        :param scheme: the alignment colour scheme to apply.
        """
        self._map.set_alignment_scheme(scheme)

    # ------------------------------------------------------------------
    # Plasmid upload + selection
    # ------------------------------------------------------------------

    def _upload_plasmid(self) -> None:
        """Open a file picker and load an annotated plasmid map at full size."""
        from primut.core import plasmid_map

        path, _ = QFileDialog.getOpenFileName(
            self,
            "Upload Plasmid Map",
            "",
            "Plasmid maps (*.gb *.gbk *.genbank *.embl *.fasta *.fa *.fna);;All files (*)",
        )
        if not path:
            return
        try:
            plasmid = plasmid_map.parse_plasmid(path)
        except Exception as exc:
            self._status_label.setText(f"Could not parse plasmid map: {exc}")
            return
        self._enter_selection_mode(plasmid)
        genes = plasmid_map.gene_features(plasmid)
        if genes:
            message = (
                f"Loaded plasmid {plasmid.name!r} — {plasmid.length} bp, "
                f"{len(genes)} annotated genes. Select a gene or press Find gene."
            )
        else:
            message = (
                f"Loaded plasmid {plasmid.name!r} — {plasmid.length} bp. "
                f"No annotated genes; click the map to set an insertion point."
            )
        self._status_label.setText(message)

    def _enter_selection_mode(self, plasmid: Plasmid) -> None:
        """Show the plasmid in selection mode (bases on, no arcs, gene combo reset)."""
        self._plasmid = plasmid
        self._map.set_plasmid(plasmid)
        self._map.set_show_bases(True)
        self._map.clear_inserted_gene()
        self._map.clear_selected_gene()
        self._result_frame.setVisible(False)
        self._gene_result_frame.setVisible(False)
        self._insert_button.setVisible(True)
        self._insert_button.setEnabled(False)
        self._back_button.setVisible(False)
        self._plasmid_meta = {}
        self._selected_gene_feature = None
        self._selected_gene_protein = ""
        self._populate_gene_combo()

    def _on_position_selected(self, position: int) -> None:
        """Record the insertion point and enable the insert button."""
        self._insert_button.setEnabled(self._plasmid is not None and bool(self._gene))
        if self._plasmid is not None:
            self._status_label.setText(
                f"Insertion point set at base {self._plasmid.residue(position)} (position {position + 1})."
            )

    def _back_to_selection(self) -> None:
        """Return to selection mode (keep the loaded plasmid, clear the result)."""
        if self._plasmid is not None:
            self._enter_selection_mode(self._plasmid)
            self._status_label.setText(
                f"Plasmid {self._plasmid.name!r} loaded. Select a gene, or click the map to set an insertion point."
            )

    # ------------------------------------------------------------------
    # Gene selection (the gene of interest, already on the plasmid)
    # ------------------------------------------------------------------

    def _populate_gene_combo(self) -> None:
        """
        Fill the gene combo with the plasmid's annotated CDS/gene features.

        :return: None.
        """
        from primut.core import plasmid_map

        self._gene_feature_index = []
        self._gene_combo.blockSignals(True)
        self._gene_combo.clear()
        if self._plasmid is None:
            self._gene_combo.addItem("(no plasmid loaded)")
            self._gene_combo.blockSignals(False)
            return
        genes = plasmid_map.gene_features(self._plasmid)
        if not genes:
            self._gene_combo.addItem("(no annotated genes)")
            self._gene_combo.blockSignals(False)
            return
        for index, feature in enumerate(genes):
            label = f"{feature.name}  ·  {feature.location}"
            self._gene_combo.addItem(label)
            self._gene_feature_index.append(index)
        # Start with no gene selected (index -1) so the user explicitly chooses one;
        # this also guarantees the first pick fires currentIndexChanged.
        self._gene_combo.setCurrentIndex(-1)
        self._gene_combo.blockSignals(False)

    def _on_gene_selected(self, index: int) -> None:
        """Select the gene at the combo's index (manual selection from the list)."""
        if index < 0 or index >= len(self._gene_feature_index) or self._plasmid is None:
            return
        from primut.core import plasmid_map

        genes = plasmid_map.gene_features(self._plasmid)
        if index >= len(genes):
            return
        # A manual selection: the uploaded protein (if any) still takes priority for
        # the gene protein, but the selected feature is what is highlighted.
        self._select_gene(genes[index], protein=self._selected_gene_protein or "")
        self._status_label.setText(
            f"Selected gene {genes[index].name!r} ({genes[index].location}) from the plasmid annotation."
        )

    def _find_gene(self) -> None:
        """
        Upload a protein FASTA and use it to find + mark the matching gene.

        The uploaded protein is the authoritative gene protein. Each annotated
        CDS is translated and aligned against it; the best-matching feature is
        selected and marked on the map, and the match identity is reported (to
        check whether the GenBank gene annotation is correct).

        :return: None.
        """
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
        # The uploaded protein is authoritative: it is the gene protein regardless of
        # what the GenBank annotation translates to.
        self._selected_gene_protein = protein.strip().upper()
        self._select_gene(feature, protein=self._selected_gene_protein)
        # Keep the combo in sync with the located feature.
        self._sync_gene_combo_to_feature(feature)
        percent = identity * 100.0
        if identity >= _ANNOTATION_CONFIDENT:
            self._status_label.setText(
                f"Found gene {feature.name!r} ({feature.location}) — {percent:.1f}% match to the uploaded protein. "
                "GenBank annotation looks correct."
            )
        else:
            self._status_label.setText(
                f"Found gene {feature.name!r} ({feature.location}) — {percent:.1f}% match to the uploaded protein. "
                "Low match: the GenBank gene annotation may be incorrect; the uploaded protein is used."
            )

    def _sync_gene_combo_to_feature(self, feature: PlasmidFeature) -> None:
        """Move the gene combo's selection to the given feature (no re-trigger)."""
        from primut.core import plasmid_map

        if self._plasmid is None:
            return
        genes = plasmid_map.gene_features(self._plasmid)
        for combo_index, gene in enumerate(genes):
            if gene is feature:
                # Block the signal: _find_gene has already selected this feature (and
                # set the authoritative protein); re-firing would just re-select it.
                self._gene_combo.blockSignals(True)
                self._gene_combo.setCurrentIndex(combo_index)
                self._gene_combo.blockSignals(False)
                return

    def _select_gene(self, feature: PlasmidFeature, protein: str) -> None:
        """
        Mark a gene feature on the map and capture its CDS + authoritative protein.

        :param feature: the annotated gene feature to select.
        :param protein: the authoritative protein (the uploaded protein, or ``""``
            to fall back to the GenBank-translated CDS).
        :return: None.
        """
        from primut.core import plasmid_map

        if self._plasmid is None:
            return
        self._selected_gene_feature = feature
        # The uploaded protein takes priority; otherwise use the translated CDS.
        table = int(self._app.config_manager.get_config().translation_table)
        if protein:
            self._selected_gene_protein = protein
        else:
            try:
                self._selected_gene_protein = plasmid_map.translate_feature(self._plasmid, feature, table=table)
            except ValueError:
                self._selected_gene_protein = ""
        # The gene CDS (DNA) is the feature's bounds on the plasmid.
        self._gene = plasmid_map.feature_cds(self._plasmid, feature)
        self._gene_name = feature.name or "gene"
        # Mark it on the map (a distinct highlight from an inserted gene) and show
        # the gene's protein on the inner ring.
        self._map.set_selected_gene(feature.start, feature.end, _SELECTED_GENE_COLOR, feature.name or "gene")
        self._map.set_gene_protein(self._selected_gene_protein)
        # Show the located gene in the result area.
        self._show_gene_result(feature)

    def _show_gene_result(self, feature: PlasmidFeature) -> None:
        """Render the selected gene's CDS + authoritative protein in the result area."""
        cds = self._gene
        protein = self._selected_gene_protein
        self._gene_result_title.setText(f"Selected gene: {feature.name}  ·  {feature.location}  ·  {len(cds)} bp CDS")
        self._gene_cds_display.set_content(_wrap(cds, 80) if cds else "(no CDS)")
        self._gene_protein_label.setText(
            f"Protein ({len(protein)} aa)" + ("  ·  uploaded protein" if self._selected_gene_protein else "")
        )
        self._gene_protein_display.set_content(_wrap(protein, 80) if protein else "(no protein)")
        self._gene_result_frame.setVisible(True)

    # ------------------------------------------------------------------
    # Gene insertion
    # ------------------------------------------------------------------

    def _insert_gene(self) -> None:
        """Insert the current gene at the selected position and store the construct."""
        if self._plasmid is None or not self._gene:
            return
        position = self._map.insertion_position()
        if position is None:
            self._status_label.setText("Click the map first to choose an insertion point.")
            return

        from primut.io import variant_base_io

        plasmid = self._plasmid
        gene = self._gene
        gene_name = self._gene_name or "gene"
        # The full construct: the plasmid with the gene spliced in at the position.
        seq = plasmid.sequence
        if plasmid.is_circular:
            construct_dna = seq[:position] + gene + seq[position:]
        else:
            position = max(0, min(position, len(seq)))
            construct_dna = seq[:position] + gene + seq[position:]
        construct_name = f"{plasmid.name}_{gene_name}_pos{position + 1}"
        description = (
            f"Full-length plasmid {plasmid.name} including the Variant base gene {gene_name} "
            f"(inserted at position {position + 1})."
        )
        meta = {
            "plasmid_name": plasmid.name,
            "insertion_position": position,
            "gene": gene,
            "gene_name": gene_name,
            "gene_length": len(gene),
            "is_circular": plasmid.is_circular,
            "construct_length": len(construct_dna),
        }
        # Store in the DNA sequence table (role = plasmid) so it is available in the
        # sequence databank and can be re-opened full-screen. Idempotent by name.
        if variant_base_io.get_variant_base_sequence(self._app.engine, construct_name) is None:
            variant_base_io.add_plasmid_construct(
                self._app.engine,
                construct_name,
                construct_dna,
                description=description,
                plasmid_meta=json.dumps(meta),
            )

        self._construct_name = construct_name
        self._plasmid_meta = meta
        self._show_result(construct_dna, position, len(gene), gene_name)
        self._status_label.setText(
            f"Inserted {gene_name!r} at position {position + 1}. Stored as {construct_name!r} "
            f"({len(construct_dna)} bp, role=plasmid). Double-click it in the databank to re-open."
        )
        self._app.status(f"Plasmid construct {construct_name!r} stored.")

    def _show_result(self, construct_dna: str, gene_start: int, gene_length: int, gene_name: str) -> None:
        """Render the result view: plasmid + gene arc, DNA and protein underneath."""
        from primut.core.sequence import translate_dna_to_protein
        from primut.io import variant_base_io
        from primut.io.db import get_session

        # Rebuild a Plasmid view of the *original* plasmid (without the gene) so the
        # map can draw the backbone + the gene arc. We reconstruct the original
        # sequence by removing the inserted gene from the construct.
        meta = self._plasmid_meta
        original = construct_dna[:gene_start] + construct_dna[gene_start + gene_length :]
        from primut.core.plasmid_map import Plasmid

        plasmid = Plasmid(
            name=meta.get("plasmid_name", "plasmid"), sequence=original, is_circular=meta.get("is_circular", True)
        )
        self._plasmid = plasmid
        self._map.set_plasmid(plasmid)
        self._map.set_show_bases(True)
        # Mark the inserted gene as a coloured arc with a label, and show its protein
        # on the inner ring.
        self._map.set_inserted_gene(gene_start, gene_start + gene_length, _GENE_ARC_COLOR, gene_name)
        table = int(self._app.config_manager.get_config().translation_table)
        try:
            gene_protein = translate_dna_to_protein(construct_dna[gene_start : gene_start + gene_length], table=table)
        except ValueError:
            gene_protein = ""
        self._map.set_gene_protein(gene_protein)

        self._result_title.setText(f"Construct: {self._construct_name}  ·  {len(construct_dna)} bp")
        self._dna_display.set_content(_wrap(construct_dna, 80))
        try:
            protein = translate_dna_to_protein(construct_dna, table=table)
        except ValueError:
            protein = ""
        self._protein_label.setText(f"Protein translation ({len(protein)} aa)")
        self._protein_display.set_content(_wrap(protein, 80) if protein else "(no translation)")
        self._result_frame.setVisible(True)
        self._insert_button.setVisible(False)
        self._back_button.setVisible(True)
        del get_session, variant_base_io

    # ------------------------------------------------------------------
    # Open a stored construct (from a databank double-click)
    # ------------------------------------------------------------------

    def open_construct(self, name: str) -> bool:
        """
        Open a stored plasmid construct in full-screen result mode.

        :param name: the construct name (a ``role="plasmid"`` DNA sequence).
        :return: ``True`` if the construct was found and shown.
        """
        from primut.io import variant_base_io

        seq = variant_base_io.get_variant_base_sequence(self._app.engine, name)
        if seq is None or not seq.dna:
            return False
        try:
            meta = json.loads(seq.plasmid_meta or "{}")
        except (ValueError, TypeError):
            meta = {}
        if not meta:
            self._status_label.setText(f"Plasmid {name!r} has no insertion metadata; showing its DNA only.")
            self._result_title.setText(f"Construct: {name}  ·  {len(seq.dna)} bp")
            self._dna_display.set_content(_wrap(seq.dna, 80))
            self._result_frame.setVisible(True)
            return True

        from primut.core.plasmid_map import Plasmid
        from primut.core.sequence import translate_dna_to_protein

        construct_dna = seq.dna
        gene_start = int(meta.get("insertion_position", 0))
        gene_length = int(meta.get("gene_length", 0))
        gene_name = str(meta.get("gene_name", "gene"))
        original = construct_dna[:gene_start] + construct_dna[gene_start + gene_length :]
        plasmid = Plasmid(
            name=str(meta.get("plasmid_name", "plasmid")),
            sequence=original,
            is_circular=bool(meta.get("is_circular", True)),
        )
        self._plasmid = plasmid
        self._map.set_plasmid(plasmid)
        self._map.set_show_bases(True)
        self._map.set_inserted_gene(gene_start, gene_start + gene_length, _GENE_ARC_COLOR, gene_name)
        self._construct_name = name
        self._plasmid_meta = meta
        table = int(self._app.config_manager.get_config().translation_table)
        try:
            protein = translate_dna_to_protein(construct_dna, table=table)
        except ValueError:
            protein = ""
        # Show the inserted gene's own protein on the inner ring (just the gene CDS).
        try:
            gene_protein = translate_dna_to_protein(construct_dna[gene_start : gene_start + gene_length], table=table)
        except ValueError:
            gene_protein = ""
        self._map.set_gene_protein(gene_protein)
        self._result_title.setText(f"Construct: {name}  ·  {len(construct_dna)} bp")
        self._dna_display.set_content(_wrap(construct_dna, 80))
        self._protein_label.setText(f"Protein translation ({len(protein)} aa)")
        self._protein_display.set_content(_wrap(protein, 80) if protein else "(no translation)")
        self._result_frame.setVisible(True)
        self._insert_button.setVisible(False)
        self._back_button.setVisible(True)
        self._status_label.setText(f"Showing plasmid construct {name!r}.")
        self._app.status(f"Opened plasmid {name!r}.")
        return True


def _wrap(text: str, width: int) -> str:
    """
    Wrap a string to a fixed width.

    :param text: the text to wrap.
    :param width: the maximum line width.
    :return: the wrapped text.
    """
    if not text:
        return ""
    return "\n".join(text[i : i + width] for i in range(0, len(text), width))
