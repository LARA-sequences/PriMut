"""
Vector / Plasmid page: full-screen plasmid map for gene insertion.

A dedicated page that shows the :class:`~primut.gui.vector_map_widget.VectorMapWidget`
at full size. The user uploads a plasmid/vector map, the map shows the nucleotide
bases and every-10th base numbers, and clicking the backbone selects an insertion
position (the selected base + position are shown). Choosing the position inserts the
current WT gene at that site, stores the full-length vector construct (vector + gene)
in the DNA sequence databank (role = vector), and switches the page to a **result**
view: the plasmid with the inserted gene marked by a coloured arc + label, with the
construct's DNA and its protein translation displayed underneath.

A stored vector construct can also be opened here directly (e.g. by double-clicking
its row in the sequence databank), which re-renders the full-screen result view.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from primut.gui.vector_map_widget import VectorMapWidget
from primut.gui.widgets import PlaceholderTextEdit, ScrollableFrame

if TYPE_CHECKING:
    from primut.core.vector_map import Plasmid
    from primut.gui.app import MutagenesisApp


#: Colour used to mark the inserted gene arc.
_GENE_ARC_COLOR = "#4CAF50"


class VectorPage(ScrollableFrame):
    """Full-screen vector/plasmid map for selecting a gene-insertion position."""

    def __init__(self, parent: QWidget, app: MutagenesisApp) -> None:
        """
        Create the vector page.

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
        self._vector_meta: dict[str, Any] = {}

        heading = QLabel("Vector / Plasmid — Gene Insertion")
        heading.setProperty("role", "heading")
        heading.setStyleSheet(f"color: {palette.fg};")
        layout.addWidget(heading, alignment=Qt.AlignmentFlag.AlignLeft)

        # Controls row: upload, gene label, insert/back buttons.
        controls = QWidget()
        ctrl = QHBoxLayout(controls)
        ctrl.setContentsMargins(0, 0, 0, 0)
        upload = QPushButton("Upload vector map")
        upload.setCursor(Qt.CursorShape.PointingHandCursor)
        upload.clicked.connect(self._upload_vector)
        ctrl.addWidget(upload)
        self._gene_label = QLabel("Gene: not loaded")
        self._gene_label.setStyleSheet(f"color: {palette.fg_secondary};")
        self._gene_label.setWordWrap(True)
        ctrl.addWidget(self._gene_label, 1)
        self._insert_button = QPushButton("Insert gene")
        self._insert_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._insert_button.setEnabled(False)
        self._insert_button.clicked.connect(self._insert_gene)
        ctrl.addWidget(self._insert_button)
        self._back_button = QPushButton("← New insertion")
        self._back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._back_button.setVisible(False)
        self._back_button.clicked.connect(self._back_to_selection)
        ctrl.addWidget(self._back_button)
        layout.addWidget(controls)

        self._status_label = QLabel("Upload a vector/plasmid map to begin.")
        self._status_label.setStyleSheet(f"color: {palette.fg_secondary};")
        self._status_label.setWordWrap(True)
        layout.addWidget(self._status_label, alignment=Qt.AlignmentFlag.AlignLeft)

        # The full-size plasmid map.
        from primut.gui.theme import scale_factor

        map_size = round(560 * scale_factor())
        self._map = VectorMapWidget()
        self._map.set_show_bases(True)
        self._map.setFixedSize(map_size, map_size)
        self._map.position_selected.connect(self._on_position_selected)
        map_scroll = QScrollArea()
        map_scroll.setWidget(self._map)
        map_scroll.setWidgetResizable(True)
        map_scroll.setFixedHeight(map_size)
        layout.addWidget(map_scroll)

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
        """Load the current WT gene (from the Input page, else the project's WT)."""
        from primut.io import wt_io

        input_page = self._app._page("InputPage")
        gene = ""
        gene_name = ""
        last_dna = getattr(input_page, "_last_dna", "") or ""
        if last_dna:
            gene = last_dna
            gene_name = self._sequence_name(input_page)
        else:
            # Fall back to the project's WT sequence from the database.
            gene, gene_name = self._project_wt_gene()
        if gene:
            self._gene = gene
            self._gene_name = gene_name or "WT gene"
            self._gene_label.setText(f"Gene: {self._gene_name}  ({len(gene)} bp)")
            self._status_label.setText(
                f"Loaded gene {self._gene_name!r}. Upload a vector and click the map to set the insertion point."
            )
        else:
            self._gene = ""
            self._gene_name = ""
            self._gene_label.setText("Gene: not loaded (set a WT DNA on the User Input page)")
        del wt_io

    def _sequence_name(self, input_page: Any) -> str:
        """Return the Input page's sequence name (best effort)."""
        name_fn = getattr(input_page, "_sequence_name", None)
        if callable(name_fn):
            try:
                return str(name_fn())
            except Exception:
                return ""
        return ""

    def _project_wt_gene(self) -> tuple[str, str]:
        """Return the project's WT gene ``(dna, name)`` from the database, or empty."""
        from primut.io import databank_io, wt_io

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
        wt_label = next((v.wt_label for v in variants if v.wt_label), "")
        if not wt_label:
            return "", ""
        wt = wt_io.get_wt_sequence(self._app.engine, wt_label)
        if wt is not None and wt.dna:
            return wt.dna, wt.name
        # The variant itself stores the WT DNA.
        dna = next((v.dna for v in variants if v.dna), "")
        return dna, wt_label

    # ------------------------------------------------------------------
    # Vector upload + selection
    # ------------------------------------------------------------------

    def _upload_vector(self) -> None:
        """Open a file picker and load a plasmid/vector map at full size."""
        from primut.core import vector_map

        path, _ = QFileDialog.getOpenFileName(
            self,
            "Upload Vector / Plasmid Map",
            "",
            "Vector maps (*.gb *.gbk *.genbank *.embl *.fasta *.fa *.fna);;All files (*)",
        )
        if not path:
            return
        try:
            plasmid = vector_map.parse_plasmid(path)
        except Exception as exc:
            self._status_label.setText(f"Could not parse vector map: {exc}")
            return
        self._enter_selection_mode(plasmid)
        self._status_label.setText(
            f"Loaded vector {plasmid.name!r} ({plasmid.length} bp). Click the map to set the insertion point."
        )

    def _enter_selection_mode(self, plasmid: Plasmid) -> None:
        """Show the vector in selection mode (bases on, no gene arc)."""
        self._plasmid = plasmid
        self._map.set_plasmid(plasmid)
        self._map.set_show_bases(True)
        self._map.clear_inserted_gene()
        self._result_frame.setVisible(False)
        self._insert_button.setVisible(True)
        self._insert_button.setEnabled(False)
        self._back_button.setVisible(False)
        self._vector_meta = {}

    def _on_position_selected(self, position: int) -> None:
        """Record the insertion point and enable the insert button."""
        self._insert_button.setEnabled(self._plasmid is not None and bool(self._gene))
        if self._plasmid is not None:
            self._status_label.setText(
                f"Insertion point set at base {self._plasmid.residue(position)} (position {position + 1})."
            )

    def _back_to_selection(self) -> None:
        """Return to selection mode (keep the loaded vector, clear the result)."""
        if self._plasmid is not None:
            self._enter_selection_mode(self._plasmid)
            self._status_label.setText(
                f"Vector {self._plasmid.name!r} loaded. Click the map to set the insertion point."
            )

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

        from primut.io import wt_io

        plasmid = self._plasmid
        gene = self._gene
        gene_name = self._gene_name or "gene"
        # The full construct: the vector with the gene spliced in at the position.
        seq = plasmid.sequence
        if plasmid.is_circular:
            construct_dna = seq[:position] + gene + seq[position:]
        else:
            position = max(0, min(position, len(seq)))
            construct_dna = seq[:position] + gene + seq[position:]
        construct_name = f"{plasmid.name}_{gene_name}_pos{position + 1}"
        description = (
            f"Full-length vector {plasmid.name} including the WT gene {gene_name} "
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
        # Store in the DNA sequence table (role = vector) so it is available in the
        # sequence databank and can be re-opened full-screen. Idempotent by name.
        if wt_io.get_wt_sequence(self._app.engine, construct_name) is None:
            wt_io.add_vector_construct(
                self._app.engine,
                construct_name,
                construct_dna,
                description=description,
                vector_meta=json.dumps(meta),
            )

        self._construct_name = construct_name
        self._vector_meta = meta
        self._show_result(construct_dna, position, len(gene), gene_name)
        self._status_label.setText(
            f"Inserted {gene_name!r} at position {position + 1}. Stored as {construct_name!r} "
            f"({len(construct_dna)} bp, role=vector). Double-click it in the databank to re-open."
        )
        self._app.status(f"Vector construct {construct_name!r} stored.")

    def _show_result(self, construct_dna: str, gene_start: int, gene_length: int, gene_name: str) -> None:
        """Render the result view: plasmid + gene arc, DNA and protein underneath."""
        from primut.core.sequence import translate_dna_to_protein
        from primut.io import wt_io
        from primut.io.db import get_session

        # Rebuild a Plasmid view of the *original* vector (without the gene) so the
        # map can draw the backbone + the gene arc. We reconstruct the original
        # sequence by removing the inserted gene from the construct.
        meta = self._vector_meta
        original = construct_dna[:gene_start] + construct_dna[gene_start + gene_length :]
        from primut.core.vector_map import Plasmid

        plasmid = Plasmid(
            name=meta.get("plasmid_name", "vector"), sequence=original, is_circular=meta.get("is_circular", True)
        )
        self._plasmid = plasmid
        self._map.set_plasmid(plasmid)
        self._map.set_show_bases(True)
        # Mark the inserted gene as a coloured arc with a label.
        self._map.set_inserted_gene(gene_start, gene_start + gene_length, _GENE_ARC_COLOR, gene_name)

        self._result_title.setText(f"Construct: {self._construct_name}  ·  {len(construct_dna)} bp")
        self._dna_display.set_content(_wrap(construct_dna, 80))
        table = int(self._app.config_manager.get_config().translation_table)
        try:
            protein = translate_dna_to_protein(construct_dna, table=table)
        except ValueError:
            protein = ""
        self._protein_label.setText(f"Protein translation ({len(protein)} aa)")
        self._protein_display.set_content(_wrap(protein, 80) if protein else "(no translation)")
        self._result_frame.setVisible(True)
        self._insert_button.setVisible(False)
        self._back_button.setVisible(True)
        del get_session, wt_io

    # ------------------------------------------------------------------
    # Open a stored construct (from a databank double-click)
    # ------------------------------------------------------------------

    def open_construct(self, name: str) -> bool:
        """
        Open a stored vector construct in full-screen result mode.

        :param name: the construct name (a ``role="vector"`` DNA sequence).
        :return: ``True`` if the construct was found and shown.
        """
        from primut.io import wt_io

        seq = wt_io.get_wt_sequence(self._app.engine, name)
        if seq is None or not seq.dna:
            return False
        try:
            meta = json.loads(seq.vector_meta or "{}")
        except (ValueError, TypeError):
            meta = {}
        if not meta:
            self._status_label.setText(f"Vector {name!r} has no insertion metadata; showing its DNA only.")
            self._result_title.setText(f"Construct: {name}  ·  {len(seq.dna)} bp")
            self._dna_display.set_content(_wrap(seq.dna, 80))
            self._result_frame.setVisible(True)
            return True

        from primut.core.sequence import translate_dna_to_protein
        from primut.core.vector_map import Plasmid

        construct_dna = seq.dna
        gene_start = int(meta.get("insertion_position", 0))
        gene_length = int(meta.get("gene_length", 0))
        gene_name = str(meta.get("gene_name", "gene"))
        original = construct_dna[:gene_start] + construct_dna[gene_start + gene_length :]
        plasmid = Plasmid(
            name=str(meta.get("plasmid_name", "vector")),
            sequence=original,
            is_circular=bool(meta.get("is_circular", True)),
        )
        self._plasmid = plasmid
        self._map.set_plasmid(plasmid)
        self._map.set_show_bases(True)
        self._map.set_inserted_gene(gene_start, gene_start + gene_length, _GENE_ARC_COLOR, gene_name)
        self._construct_name = name
        self._vector_meta = meta
        table = int(self._app.config_manager.get_config().translation_table)
        try:
            protein = translate_dna_to_protein(construct_dna, table=table)
        except ValueError:
            protein = ""
        self._result_title.setText(f"Construct: {name}  ·  {len(construct_dna)} bp")
        self._dna_display.set_content(_wrap(construct_dna, 80))
        self._protein_label.setText(f"Protein translation ({len(protein)} aa)")
        self._protein_display.set_content(_wrap(protein, 80) if protein else "(no translation)")
        self._result_frame.setVisible(True)
        self._insert_button.setVisible(False)
        self._back_button.setVisible(True)
        self._status_label.setText(f"Showing vector construct {name!r}.")
        self._app.status(f"Opened vector {name!r}.")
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
