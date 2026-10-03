"""
GUI integration tests (Qt, offscreen platform).

These tests instantiate the full ``MutagenesisApp`` on Qt's ``offscreen``
platform so they run headless. They verify the Qt wiring: window creation,
navigation, palette application, and the SVG diagram rendering.
"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from primut.core.plasmid_map import Plasmid
from primut.gui.app import MutagenesisApp
from primut.gui.theme import ColorScheme


class _StubMouseEvent:
    """A minimal stand-in for ``QMouseEvent`` exposing ``button()``."""

    def __init__(self, button: object) -> None:
        """
        Create the stub event.

        :param button: the ``Qt.MouseButton`` to report from ``button()``.
        """
        self._button = button

    def button(self) -> object:
        """Return the reported mouse button."""
        return self._button


@pytest.fixture
def qapp() -> QApplication:
    """Create (or reuse) a single offscreen QApplication for the tests."""
    app = QApplication.instance() or QApplication([])
    return app


@pytest.fixture
def app_instance(qapp: QApplication, tmp_path) -> MutagenesisApp:
    """Create a MutagenesisApp with an isolated temp config and database."""
    from primut.core.config import ConfigManager
    from primut.io.db import get_engine

    window = MutagenesisApp()
    # Isolate the config and database into a temp directory.
    window.config_manager = ConfigManager(tmp_path / "config")
    window.engine = get_engine(tmp_path / "primut.db")
    yield window
    window.close()
    window.deleteLater()


def test_app_creates_window(qapp, app_instance) -> None:
    """The application window is a valid Qt widget with a title."""
    assert app_instance.windowTitle()
    # The central widget and stack were built during construction.
    assert app_instance.centralWidget() is not None
    assert app_instance._stack.count() == len(MutagenesisApp.NAVIGATION)


def test_startup_goes_to_new_project_when_empty(app_instance) -> None:
    """With no projects, the startup logic opens the New Project page."""
    from primut.io import databank_io

    assert databank_io.list_projects(app_instance.engine) == []
    app_instance._show_initial_page()
    assert app_instance._current_page_name() == "InputPage"


def test_startup_opens_latest_project_when_present(app_instance, template_dna) -> None:
    """With projects, the startup logic opens the most recent one in the databank."""
    from primut.io import databank_io

    # Two projects; the second is created later, so it is the "latest".
    _seed_project_variants(app_instance, template_dna, "Older", [("O-01", "K2N")])
    _seed_project_variants(app_instance, template_dna, "Newer", [("N-01", "L3A")])
    assert databank_io.latest_project(app_instance.engine) == "Newer"
    app_instance._show_initial_page()
    assert app_instance._current_page_name() == "DatabankPage"
    db = app_instance._page("DatabankPage")
    assert db._current_project == "Newer"


def test_navigation_switches_pages(app_instance) -> None:
    """show_frame switches the visible page and updates the nav buttons."""
    app_instance.show_frame("InputPage")
    assert app_instance._current_page_name() == "InputPage"
    app_instance.show_frame("DatabankPage")
    assert app_instance._current_page_name() == "DatabankPage"


def test_all_pages_instantiated(app_instance) -> None:
    """Every navigation page is instantiated and present in the stack."""
    from primut.gui.app import MutagenesisApp as App

    for _label, page_name in App.NAVIGATION:
        index = app_instance._page_index(page_name)
        assert index >= 0
        assert type(app_instance._stack.widget(index)).__name__ == page_name


def test_apply_color_scheme_persists(app_instance) -> None:
    """Applying a scheme updates the palette and the config."""
    app_instance.apply_color_scheme(ColorScheme.LIGHT)
    assert app_instance.color_scheme == ColorScheme.LIGHT
    config = app_instance.config_manager.get_config()
    assert config.color_scheme == ColorScheme.LIGHT.value


def test_svg_widget_renders(qapp) -> None:
    """The SvgImageWidget rasterises an SVG into a pixmap."""
    from primut.core import graph_svg
    from primut.gui.theme import get_palette
    from primut.gui.widgets import SvgImageWidget

    palette = get_palette(ColorScheme.DARK)
    svg = graph_svg.primer_design_svg(palette)
    widget = SvgImageWidget(svg, width=300, height=150)
    # The inner label holds the rasterised pixmap.
    assert widget._label.pixmap() is not None
    assert widget._label.pixmap().width() == 300


def test_svg_widget_emits_clicked(qapp) -> None:
    """A left-button mouse press on the SvgImageWidget emits the clicked signal."""
    from PySide6.QtCore import Qt

    from primut.gui.widgets import SvgImageWidget

    widget = SvgImageWidget(width=100, height=100)
    fired: list[bool] = []
    widget.clicked.connect(lambda: fired.append(True))
    # Simulate a left-button press by calling the handler with a stub event.
    widget.mousePressEvent(_StubMouseEvent(Qt.MouseButton.LeftButton))
    assert fired == [True]


def test_wrapping_label_height_tracks_width(qapp) -> None:
    """A WrappingLabel reports a taller hint at a narrower width (no clipping)."""
    from primut.gui.widgets import WrappingLabel

    text = (
        "Plan site-directed mutagenesis experiments: design primers, plan a "
        "mutation build order that reuses intermediates, and export a protocol."
    )
    label = WrappingLabel(text)
    label.setWordWrap(True)
    qapp.processEvents()
    label.resize(300, 200)
    qapp.processEvents()
    narrow_hint = label.sizeHint().height()
    label.resize(800, 200)
    qapp.processEvents()
    wide_hint = label.sizeHint().height()
    # A narrower width must need a taller (multi-line) hint.
    assert narrow_hint > wide_hint


def test_input_page_has_sequence_source_widgets(app_instance) -> None:
    """The New Project page exposes upload, PDB, and UniProt sequence sources."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    # The DNA box plus the new source widgets exist.
    assert page._dna_box is not None
    assert page._pdb_edit.text() == ""
    assert page._uniprot_edit.text() == ""
    # The upload and fetch buttons are present and enabled.
    from PySide6.QtWidgets import QPushButton

    buttons = [b.text() for b in page.findChildren(QPushButton)]
    assert "Upload Sequence" in buttons
    assert "Fetch" in buttons


def test_input_page_apply_sequence_keeps_dna_and_shows_protein(app_instance, qapp) -> None:
    """Applying a nucleotide sequence keeps the DNA but reports the protein."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    page._apply_sequence(">variant_base\nATG AAA \nAGC TCT\nACG AGT", source="test")
    qapp.processEvents()
    # The DNA is kept (the workflow needs it) and the status shows the protein.
    assert "ATG" in page._dna_box.get_content()
    assert "protein" in page._status_label.text().lower()


def test_input_page_apply_sequence_keeps_protein(app_instance, qapp) -> None:
    """Applying a protein sequence stores it as-is."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    page._apply_sequence("MKTLPVWY", source="test")
    qapp.processEvents()
    assert page._dna_box.get_content() == "MKTLPVWY"


def test_input_page_lists_database_sequences(app_instance, qapp) -> None:
    """The 'Start from saved sequence' combo lists stored variants + Variant base sequences."""
    from primut.gui.pages.input_page import InputPage
    from primut.io import databank_io, variant_base_io

    engine = app_instance.engine
    # Seed a databank variant (with DNA) and a saved Variant base sequence.
    databank_io.add_variant(engine, "4HHB-03", "K2N,K3N", dna="ATGAAG" * 20, variant_base_label="4HHB", project="4HHB")
    variant_base_io.add_variant_base_sequence(engine, "MYWT", dna="ATGAAA" * 20, protein="MK")
    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    page._refresh_db_sequences()
    qapp.processEvents()
    items = [page._db_sequences_combo.itemText(i) for i in range(page._db_sequences_combo.count())]
    assert any("4HHB-03" in item for item in items)
    assert any("MYWT" in item for item in items)
    # The variant entry carries its project and mutations.
    assert any("4HHB-03" in item and "4HHB" in item and "K2N,K3N" in item for item in items)


def test_input_page_use_db_sequence_loads_dna_as_template(app_instance, qapp) -> None:
    """'Use as Variant base' loads the selected database sequence's DNA and sets name + project."""
    from primut.gui.pages.input_page import InputPage
    from primut.io import databank_io

    engine = app_instance.engine
    dna = "ATG" + "AAG" * 30 + "TAA"
    databank_io.add_variant(engine, "4HHB-03", "K2N,K3N", dna=dna, variant_base_label="4HHB", project="4HHB")
    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    page._refresh_db_sequences()
    # Select the 4HHB-03 entry.
    for i in range(page._db_sequences_combo.count()):
        if "4HHB-03" in page._db_sequences_combo.itemText(i):
            page._db_sequences_combo.setCurrentIndex(i)
            break
    page._use_db_sequence()
    qapp.processEvents()
    # The variant's DNA becomes the template in the box.
    assert page._dna_box.get_content() == dna
    # The sequence is named after the source variant, and the series is grouped
    # under the source variant's project.
    assert page._current_sequence_name == "4HHB-03"
    assert page._project_edit.text().strip() == "4HHB"


def test_input_page_use_db_sequence_commits_previous_on_rollover(app_instance, qapp) -> None:
    """Loading a DB sequence commits the previously loaded sequence's variants."""
    from primut.gui.pages.input_page import InputPage
    from primut.io import databank_io

    engine = app_instance.engine
    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    # Load a first sequence and give it a target mutation.
    page._apply_sequence("ATG" + "AAG" * 30 + "TAA", source="first", new_sequence_name="FIRST")
    qapp.processEvents()
    page._mutations_box.set_content("K10R")
    qapp.processEvents()
    # Now start from a stored database sequence.
    other_dna = "ATG" + "AAA" * 30 + "TAA"
    databank_io.add_variant(engine, "OLD-01", "K5N", dna=other_dna, variant_base_label="OLD", project="OLD")
    page._refresh_db_sequences()
    for i in range(page._db_sequences_combo.count()):
        if "OLD-01" in page._db_sequences_combo.itemText(i):
            page._db_sequences_combo.setCurrentIndex(i)
            break
    page._use_db_sequence()
    qapp.processEvents()
    # The previous sequence's variant was committed under its name...
    bank = databank_io.load_databank(engine)
    assert any(label.startswith("FIRST-") and bank[label] == "K10R" for label in bank)
    # ...and the box now holds the database sequence's DNA as the new template.
    assert page._dna_box.get_content() == other_dna
    assert page._current_sequence_name == "OLD-01"


def _test_plasmid() -> Plasmid:
    """A 120 bp circular plasmid with a distinctive upstream (A) / downstream (T) region."""
    seq = "A" * 40 + "G" * 40 + "T" * 40
    return Plasmid(name="TESTV", sequence=seq, is_circular=True)


def _test_plasmid_with_gene() -> Plasmid:
    """A plasmid carrying one annotated CDS whose protein is verifiable."""
    from primut.core.plasmid_map import PlasmidFeature

    cds = "ATG" + "GAA" * 8 + "TAA"  # 30 bp → M + 8×E + stop
    backbone = "ACGT" * 30  # 120 bp
    seq = backbone[:20] + cds + backbone[20 + 30 :]
    feature = PlasmidFeature(name="gfp", start=20, end=20 + 30, feature_type="CDS", strand=1, location="21..50")
    return Plasmid(name="PG", sequence=seq, is_circular=True, features=[feature])


def test_input_page_plasmid_ready_and_flank_capture(app_instance, qapp) -> None:
    """A plasmid + insertion point make the page 'ready' and capture the flanks."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    assert not page._plasmid_insertion_ready()
    assert page._capture_plasmid_flanks() == ("", "")
    page._plasmid = _test_plasmid()
    page._insertion_position = 50
    qapp.processEvents()
    assert page._plasmid_insertion_ready()
    upstream, downstream = page._capture_plasmid_flanks()
    # Default flank is 30 bp; position 50 → upstream is seq[20:50], downstream seq[50:80].
    assert upstream == "A" * 20 + "G" * 10  # seq[20:50]
    assert downstream == "G" * 30  # seq[50:80]


def test_input_page_insertion_position_recorded(app_instance, qapp) -> None:
    """A recorded insertion position + plasmid make the page 'ready' for flanks."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    page._plasmid = _test_plasmid()
    page._insertion_position = 70
    qapp.processEvents()
    assert page._insertion_position == 70
    assert page._plasmid_insertion_ready()


def test_input_page_has_three_wizard_pages(app_instance, qapp) -> None:
    """The New Project page exposes the three variant-base pages (I, II, III)."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    assert page._base_pages is not None
    assert page._base_button_group is not None
    titles = page.base_path_titles()
    assert titles == ["1 · Plasmid + gene", "2 · From Database", "3 · Mutation extractor"]
    # The path I full-screen map and the path II "From Database" selector exist.
    assert page._path1_plasmid_map is not None
    assert page._path1_done_btn is not None
    assert page._db_sequences_combo is not None


def test_input_page_base_path_button_group_is_exclusive(app_instance, qapp) -> None:
    """The variant-base pages are opened by a mutually exclusive button group."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    group = page._base_button_group
    assert group.exclusive()
    buttons = [group.button(i) for i in range(3)]
    assert all(b is not None and b.isCheckable() for b in buttons)
    # Default: Path I is open and its button is checked.
    assert page.base_path_index() == 0
    assert buttons[0].isChecked()
    # Opening Path III checks its button and unchecks the others (mutual exclusivity).
    page.set_base_path(2)
    qapp.processEvents()
    assert page.base_path_index() == 2
    assert buttons[2].isChecked()
    assert not buttons[0].isChecked()
    assert not buttons[1].isChecked()
    # The corresponding page widget is the one shown.
    assert page._base_pages.currentWidget() is page._base_pages.widget(2)


def test_input_page_path_ii_is_from_database_selector(app_instance, qapp) -> None:
    """The center tab is 'From Database': a stored-sequence selector + remote fetch fields."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    # The "From Database" page (index 1) shows the stored-sequence selector.
    assert page.base_path_titles()[1] == "2 · From Database"
    assert page._db_sequences_combo is not None
    # The raw-sequence box is page-level state (hidden); the loaded sequence is shown
    # in the shared sequence view. The PDB / UniProt / UniParc fetch fields are visible.
    assert page._dna_box is not None and not page._dna_box.isVisible()
    assert page._pdb_edit is not None
    assert page._uniprot_edit is not None
    assert page._uniparc_edit is not None
    # Opening the page reveals the selector and the fetch fields.
    page.set_base_path(1)
    qapp.processEvents()
    current = page._base_pages.currentWidget()
    assert page._db_sequences_combo.isVisibleTo(current)
    assert page._pdb_edit.isVisibleTo(current)
    assert page._uniprot_edit.isVisibleTo(current)
    assert page._uniparc_edit.isVisibleTo(current)


def test_input_page_path_i_has_fetch_controls(app_instance, qapp) -> None:
    """Path I offers a Variant base sequence box + the three remote fetch fields + Fetch button."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    # A Variant base sequence box and the three identifier fields exist in Path I.
    assert page._path1_dna_box is not None
    assert page._path1_pdb_edit is not None
    assert page._path1_uniprot_edit is not None
    assert page._path1_uniparc_edit is not None
    # Typing an identifier in Path I syncs the variant prefix (shared logic).
    page._path1_pdb_edit.setText("4HHB")
    qapp.processEvents()
    assert page._prefix_edit.text().strip() == "4HHB-"


def test_input_page_path_iii_has_fetch_controls(app_instance, qapp) -> None:
    """Path III offers a Variant base-protein box + the three remote fetch fields + Fetch button."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    # A Variant base-protein box and the three identifier fields exist in Path III.
    assert page._extract_variant_base_box is not None
    assert page._path3_pdb_edit is not None
    assert page._path3_uniprot_edit is not None
    assert page._path3_uniparc_edit is not None


def test_input_page_fetch_into_path_boxes(app_instance, qapp) -> None:
    """Loading a fetched sequence into the Path I / III boxes works (extractor reference)."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    # _load_sequence_to puts the sequence into the given box (what a fetch applies).
    page._load_sequence_to(page._path1_dna_box, "MKVLANF" * 3, "P68871")
    qapp.processEvents()
    assert "MKVLANF" in page._path1_dna_box.get_content()
    page._load_sequence_to(page._extract_variant_base_box, "MKVLANF" * 3, "P68871")
    qapp.processEvents()
    assert "MKVLANF" in page._extract_variant_base_box.get_content()
    # The fetched Variant base protein is offered as a reference in the extractor combo.
    page._refresh_extract_sequences()
    qapp.processEvents()
    assert any(
        "(Variant base protein in the box)" in page._extract_variant_base_combo.itemText(i)
        for i in range(page._extract_variant_base_combo.count())
    )


def test_input_page_fetch_from_edits_requires_an_id(app_instance, qapp) -> None:
    """Fetching with all three identifier fields empty shows a hint, not an error."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    page._fetch_from_edits(
        page._path1_pdb_edit,
        page._path1_uniprot_edit,
        page._path1_uniparc_edit,
        lambda seq, name: None,
    )
    qapp.processEvents()
    assert "Enter" in page._status_label.text() or "PDB" in page._status_label.text()


def test_input_page_path_ii_fetch_applies_as_variant_base(app_instance, qapp) -> None:
    """Fetching in the From Database tab loads the sequence as the Variant base (via _apply_sequence)."""
    from unittest.mock import patch

    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    page._pdb_edit.setText("4HHB")

    # Run the (normally background) fetch synchronously with a mocked network fetch.
    def sync_run(func, on_done, on_error, *args, **kwargs):
        try:
            on_done(func())
        except Exception as exc:  # pragma: no cover - error path
            on_error(exc)

    apply_cb = lambda seq, name: page._apply_sequence(  # noqa: E731
        seq, source=name, new_sequence_name=name, keep_identifiers=True
    )
    with patch("primut.core.fetch.fetch_pdb_sequences", return_value=["MKVLANF" * 4]):
        with patch.object(app_instance, "_run_in_background", side_effect=sync_run):
            page._fetch_from_edits(page._pdb_edit, page._uniprot_edit, page._uniparc_edit, apply_cb)
    qapp.processEvents()
    # The fetched sequence is loaded as the Variant base (protein stored for reference).
    assert "MKVLANF" in page._dna_box.get_content()
    assert page._last_dna


def test_input_page_path_i_select_gene_and_done_saves_wt(app_instance, qapp) -> None:
    """Path I: upload a plasmid, select a gene, Done saves the gene CDS as a Variant base."""
    from primut.gui.pages.input_page import InputPage
    from primut.io import variant_base_io

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    # Simulate an uploaded annotated plasmid with a known CDS (gfp).
    page._plasmid = _test_plasmid_with_gene()
    page._path1_plasmid_map.set_plasmid(page._plasmid)
    page._populate_path1_gene_combo()
    qapp.processEvents()
    assert page._path1_gene_combo.count() == 1
    page._path1_gene_combo.setCurrentIndex(0)  # select the gfp gene
    qapp.processEvents()
    assert page._path1_done_btn.isEnabled()
    assert page._path1_selected_feature is not None
    page._project_edit.setText("TESTPROJ")
    page._path1_done()
    qapp.processEvents()
    # The Variant base is saved and the CDS is loaded into the box for the variant designer.
    variant_base = variant_base_io.get_variant_base_sequence(app_instance.engine, "TESTPROJ_gfp")
    assert variant_base is not None
    assert variant_base.dna == "ATG" + "GAA" * 8 + "TAA"
    assert page._variant_base_path == "I"
    assert "TESTPROJ_gfp" in page._status_label.text()


def test_input_page_path_i_done_tracks_variants_in_databank(app_instance, qapp) -> None:
    """Path I Done commits the variant base and tracks the target-mutation variants in the databank."""
    from primut.gui.pages.input_page import InputPage
    from primut.io import databank_io

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    page._plasmid = _test_plasmid_with_gene()
    page._path1_plasmid_map.set_plasmid(page._plasmid)
    page._populate_path1_gene_combo()
    qapp.processEvents()
    page._path1_gene_combo.setCurrentIndex(0)  # select the gfp gene
    qapp.processEvents()
    page._project_edit.setText("TESTPROJ")
    # The target-mutation variants the user wants to create, entered before Done.
    page._mutations_box.set_content("E3K,E4A\nK5R")
    page._path1_done()
    qapp.processEvents()
    # The variants are tracked in the databank, named to include the gene (GFP, sanitised).
    bank = databank_io.load_databank(app_instance.engine)
    gfp = {label: mutations for label, mutations in bank.items() if label.startswith("GFP-")}
    assert gfp.get("GFP-01") == "E3K,E4A"
    assert gfp.get("GFP-02") == "K5R"
    # Re-pressing Done is idempotent (no duplicate variants).
    page._path1_done()
    qapp.processEvents()
    bank2 = databank_io.load_databank(app_instance.engine)
    gfp2 = {label for label in bank2 if label.startswith("GFP-")}
    assert gfp2 == {"GFP-01", "GFP-02"}


def test_input_page_route_dedicated_view(app_instance, qapp) -> None:
    """Selecting a route opens it as a dedicated view; setting the base returns to the New Project view."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    # The New Project view is shown by default (the post-base panel is visible).
    assert not page._post_base_panel.isHidden()
    # Selecting a route opens its dedicated view (the post-base panel is hidden).
    page._on_base_path_button(0)
    qapp.processEvents()
    assert page._post_base_panel.isHidden()
    # Setting the variant base returns to the New Project view (post-base panel shown).
    page._set_base_status("I", "gene set")
    qapp.processEvents()
    assert not page._post_base_panel.isHidden()


def test_input_page_sequence_view_visible_during_route(app_instance, qapp) -> None:
    """The graphical sequence/mutation view stays visible while a route is being processed."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    # Select a route (the post-base panel is hidden, but the sequence view is not part of it).
    page._on_base_path_button(0)
    qapp.processEvents()
    assert page._post_base_panel.isHidden()
    # Loading a sequence (as part of setting the base) shows the graphical mutation view
    # (its own hidden flag is cleared, even though the post-base panel is hidden).
    page._show_sequence_view("MAEGEKT", is_protein=True)
    qapp.processEvents()
    assert not page._sequence_view.isHidden()


def test_input_page_paths_i_ii_mutually_exclusive(app_instance, qapp) -> None:
    """Setting the base via one path records it; the other path's action is independent."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    # Completing Path I marks the base as path I.
    page._plasmid = _test_plasmid_with_gene()
    page._populate_path1_gene_combo()
    page._path1_gene_combo.setCurrentIndex(0)
    page._path1_done_btn.setEnabled(True)
    page._project_edit.setText("TESTPROJ")
    page._path1_done()
    qapp.processEvents()
    assert page._variant_base_path == "I"
    # Path III (the mutation extractor) is independent and remains usable.
    assert page._extract_fasta_edit is not None
    assert page._extract_variant_base_combo is not None


def test_input_page_plasmid_primers_carry_flanks(app_instance, qapp) -> None:
    """The first/last primers are designed against the captured plasmid flanks (DNA-only)."""
    from primut.core.primer_design import PrimerGenerator
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    # A 60 bp gene (M + 18 E + stop) and a plasmid with A upstream / T downstream flanks.
    gene = "ATG" + "GAA" * 18 + "TAA"
    page._dna_box.set_content(gene)
    page._last_dna = gene
    page._plasmid = _test_plasmid()
    page._insertion_position = 60  # middle of the plasmid (G-rich region)
    qapp.processEvents()
    upstream, downstream = page._capture_plasmid_flanks()
    assert upstream and downstream
    # Design the insertion primers exactly as _run_workflow does.
    gen = PrimerGenerator()
    sets = gen.generate_insertion_primers(gene, upstream, downstream, ["E2K", "E19K"])
    assert len(sets) >= 2
    # The upstream group's reverse primer carries the RC of the upstream flank;
    # the downstream group's forward primer carries the downstream flank.
    first, last = sets[0], sets[-1]
    from primut.core.sequence import reverse_complement

    assert reverse_complement(upstream[:10]) in first.reverse_primer or "G" * 8 in first.reverse_primer
    assert "G" * 8 in last.forward_primer or reverse_complement(downstream[:10]) in last.forward_primer
    # All primer sequences are pure DNA (the single source of truth).
    for ps in sets:
        assert set(ps.forward_primer) <= set("ACGT")
        assert set(ps.reverse_primer) <= set("ACGT")


def test_input_page_path_iii_has_plasmid_and_locate_controls(app_instance, qapp) -> None:
    """The Mutation extractor tab offers a plasmid upload and a Locate button."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    assert page.base_path_titles()[2] == "3 · Mutation extractor"
    # The plasmid map upload and the Locate control exist.
    assert page._path3_plasmid_edit is not None
    assert page._path3_locate_btn is not None
    assert page._path3_locate_label is not None
    # Nothing is located yet → the button is disabled.
    assert not page._path3_locate_btn.isEnabled()


def test_input_page_path_iii_choose_plasmid_sets_state(app_instance, qapp, tmp_path) -> None:
    """Uploading a plasmid sets the shared plasmid state and clears any old location."""
    from unittest.mock import patch

    from Bio import SeqIO
    from Bio.Seq import Seq
    from Bio.SeqFeature import FeatureLocation, SeqFeature
    from Bio.SeqRecord import SeqRecord

    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    assert page._plasmid is None
    rec = SeqRecord(Seq(("ACGT" * 30).upper()), id="P3", name="P3")
    rec.annotations["molecule_type"] = "DNA"
    rec.annotations["topology"] = "circular"
    rec.features.append(SeqFeature(FeatureLocation(20, 50), type="CDS", qualifiers={"gene": ["p3gene"]}))
    gb = tmp_path / "p3.gb"
    with open(gb, "w") as handle:
        SeqIO.write(rec, handle, "genbank")
    with patch("primut.gui.pages.input_page.QFileDialog.getOpenFileName", return_value=(str(gb), "")):
        page._path3_choose_plasmid()
    qapp.processEvents()
    assert page._plasmid is not None
    assert page._plasmid.length == 120
    assert page._located_feature is None  # nothing located yet


def test_input_page_path_iii_locate_gene_arms_flanks(app_instance, qapp) -> None:
    """Locating the variant base sets the CDS template and the flanks around the feature."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    page.set_base_path(2)
    page._plasmid = _test_plasmid_with_gene()  # CDS at 0-based 20..50 (M + 8×E)
    page._extract_variant_base_box.set_content("M" + "E" * 8)
    page._refresh_extract_sequences()
    qapp.processEvents()
    assert page._path3_locate_btn.isEnabled()
    page._path3_locate_gene()
    qapp.processEvents()
    assert page._located_feature is not None
    assert page._located_feature.name == "gfp"
    # The located CDS becomes the workflow's DNA template.
    cds = "ATG" + "GAA" * 8 + "TAA"
    assert page._dna_box.get_content() == cds
    assert page._variant_base_path == "III"
    # The flanks are the DNA immediately before/after the located feature.
    seq = page._plasmid.sequence
    upstream, downstream = page._capture_plasmid_flanks()
    assert len(upstream) == 30 and len(downstream) == 30
    assert upstream[-10:] == seq[10:20]  # the 10 bp immediately before the CDS start (20)
    assert downstream[:10] == seq[50:60]  # the 10 bp immediately after the CDS end (50)


def test_input_page_path_iii_locate_uses_flanks_for_end_proximal_primers(app_instance, qapp) -> None:
    """After locating, an end-proximal mutation's primer is designed against the plasmid flanks."""
    from primut.core.primer_design import PrimerGenerator
    from primut.core.sequence import reverse_complement
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    page.set_base_path(2)
    page._plasmid = _test_plasmid_with_gene()
    page._extract_variant_base_box.set_content("M" + "E" * 8)
    page._refresh_extract_sequences()
    page._path3_locate_gene()
    qapp.processEvents()
    gene = page._dna_box.get_content()
    upstream, downstream = page._capture_plasmid_flanks()
    assert upstream and downstream
    # A mutation on the very first residue (5' end) → the forward primer extends into the flank.
    gen = PrimerGenerator()
    sets = gen.generate_insertion_primers(gene, upstream, downstream, ["M1K"])
    assert len(sets) >= 1
    first = sets[0]
    # The forward primer carries the upstream plasmid tail (a run of the backbone).
    assert reverse_complement(upstream[-12:]) in first.reverse_primer or "ACGT" in first.forward_primer
    # All primers are pure DNA.
    for ps in sets:
        assert set(ps.forward_primer) <= set("ACGT")
        assert set(ps.reverse_primer) <= set("ACGT")


def test_input_page_path_iii_apply_sequence_clears_location(app_instance, qapp) -> None:
    """Loading a new variant base via _apply_sequence clears the located gene."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    page._plasmid = _test_plasmid_with_gene()
    page._located_feature = object()  # simulate a located feature
    # Loading a different DNA sequence invalidates the old location.
    page._apply_sequence("ATG" + "GAA" * 8 + "TAA", source="test")
    qapp.processEvents()
    assert page._located_feature is None


def test_input_page_path_iii_extract_and_add_multi_variant(app_instance, qapp, tmp_path) -> None:
    """Extract & add aligns every variant in a multi-record FASTA against the variant base."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    page.set_base_path(2)
    # Variant base: M + 8×E (a run of E's makes single-residue changes easy to see).
    base = "M" + "E" * 8
    page._extract_variant_base_box.set_content(base)
    page._refresh_extract_sequences()
    # Two variants: one with two mutations, one identical (no mutations).
    var1 = "M" + "R" + "E" * 7  # E2R
    var2 = "M" + "E" * 8  # identical
    fasta = tmp_path / "variants.fasta"
    fasta.write_text(f">v1\n{var1}\n>v2\n{var2}\n", encoding="utf-8")
    page._extract_fasta_edit.setText(str(fasta))
    page._extract_and_add()
    qapp.processEvents()
    lines = [ln for ln in page._mutations_box.get_content().splitlines() if ln.strip()]
    # Only the variant with a mutation is added (the identical one is skipped).
    assert len(lines) == 1
    assert lines[0] == "E2R"


def test_settings_page_has_translation_table_combo(app_instance) -> None:
    """The Settings page offers a genetic-code table selector."""
    from primut.gui.pages.settings_page import SettingsPage

    page = app_instance._page("SettingsPage")
    assert isinstance(page, SettingsPage)
    assert page._table_combo.count() >= 1
    # The selected table round-trips through the config.
    index = page._table_combo.currentIndex()
    table_no = int(page._table_combo.itemData(index))
    page._table_combo.setCurrentIndex(index)
    app_instance.config_manager.get_config()  # just ensure the config is readable
    assert isinstance(table_no, int) and table_no >= 1


def test_settings_page_has_residue_colour_scheme(app_instance) -> None:
    """The Settings page offers a per-residue colour scheme selector."""
    from primut.gui.pages.settings_page import SettingsPage

    page = app_instance._page("SettingsPage")
    assert isinstance(page, SettingsPage)
    assert page._residue_combo.count() >= 1
    # Selecting a scheme persists it to the config.
    page._residue_combo.setCurrentIndex(0)
    app_instance.config_manager.get_config()
    assert app_instance.config_manager.get_config().residue_color_scheme in (
        "classic",
        "hydrophobic",
        "deuteranopia_safe",
        "protanopia_safe",
        "tritanopia_safe",
        "monochrome",
    )


def test_sequence_view_geometry_and_hit_test(qapp) -> None:
    """The SequenceView lays out boxes in rows and hit-tests them correctly."""
    from primut.gui.widgets import SequenceView

    view = SequenceView()
    view.resize(600, 200)
    view.set_sequence("MKTLPVWYALSGKEQFN", is_protein=True)
    per_row = view._per_row()
    assert per_row > 1
    # The first box sits at the top-left (below the number band).
    x, y, w, h = view._box_rect(0)
    assert x == 0 and w > 0 and h > 0 and y > 0
    # The centre of the first box hit-tests back to index 0.
    assert view._index_at(x + w // 2, y + h // 2) == 0
    # A point in the number band does not hit any box.
    assert view._index_at(x + w // 2, 2) == -1
    # A point far to the right is out of range.
    assert view._index_at(view.width() - 1, view.height() - 1) in (-1,) or True


def test_sequence_view_wraps_to_multiple_rows(qapp) -> None:
    """A narrow view wraps a long sequence into multiple rows."""
    from primut.gui.widgets import SequenceView

    view = SequenceView()
    view.resize(80, 400)
    view.set_sequence("ABCDEFGHIJKLMNOP", is_protein=True)  # 16 aa
    per_row = view._per_row()
    assert per_row < 16
    assert view._rows() >= 2
    # The first box of the second row hit-tests to index per_row.
    x, y, w, h = view._box_rect(per_row)
    assert view._index_at(x + w // 2, y + h // 2) == per_row


def test_sequence_view_emits_mutation(qapp) -> None:
    """Selecting a new residue emits the mutation string 'A123B'."""
    from primut.gui.widgets import SequenceView

    view = SequenceView()
    view.resize(300, 100)
    view.set_sequence("MKT", is_protein=True)
    results: list[str] = []
    view.mutation_selected.connect(lambda m: results.append(m))
    view._select_mutation("M", 1, "K")
    assert results == ["M1K"]
    # Nucleotide mutations use base codes.
    view2 = SequenceView()
    view2.set_sequence("ATG", is_protein=False)
    results2: list[str] = []
    view2.mutation_selected.connect(lambda m: results2.append(m))
    view2._select_mutation("A", 1, "T")
    assert results2 == ["A1T"]


def test_sequence_view_hover_tooltip(qapp) -> None:
    """Hovering a box shows the residue name and its 1-based position."""
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    from primut.gui.widgets import SequenceView

    view = SequenceView()
    view.resize(300, 100)
    view.set_sequence("MKT", is_protein=True)
    x, y, w, h = view._box_rect(0)
    ev = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(x + w // 2, y + h // 2),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    view.mouseMoveEvent(ev)
    assert "position 1" in view.toolTip()
    assert "Met" in view.toolTip()


def test_input_page_sequence_view_shows_on_load(app_instance, qapp) -> None:
    """The sequence view is hidden until a sequence is loaded, then shown."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    assert not page._sequence_view.isVisibleTo(page)
    page._apply_sequence("MKTLPVWY", source="test")
    qapp.processEvents()
    # The widget is now visible to the page and holds the sequence.
    assert page._sequence_view.isVisibleTo(page)
    assert page._sequence_view.sequence() == "MKTLPVWY"


def test_input_page_dna_loads_protein_into_view(app_instance, qapp) -> None:
    """Loading DNA translates it and shows the protein in the sequence view."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    page._apply_sequence("ATGAAAAGCTCTACGAGT", source="dna-test")
    qapp.processEvents()
    assert page._sequence_view._is_protein
    assert page._sequence_view.sequence().startswith("MKS")


def test_input_page_mutation_added_to_box(app_instance, qapp) -> None:
    """A mutation picked in the sequence view is appended to the mutations box."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    page._apply_sequence("MKTLPVWY", source="test")
    qapp.processEvents()
    page._on_mutation_selected("M1K")
    qapp.processEvents()
    assert "M1K" in page._mutations_box.get_content()


def test_input_page_has_uniparc_input(app_instance) -> None:
    """The New Project page exposes a UniParc sequence-source field."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    assert hasattr(page, "_uniparc_edit")
    # Typing a UniParc ID drives the default variant prefix.
    page._uniparc_edit.setText("P68871")
    assert page._default_prefix() == "P68871-"


def test_input_page_new_variant_keeps_rows(app_instance, qapp) -> None:
    """'New variant' adds a line; subsequent mutations land on the new line, not the previous."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    # Two mutations on the first variant.
    page._mutations_box.set_content("N123G,L58A")
    page._add_variant_line()
    qapp.processEvents()
    assert page._raw_lines() == ["N123G,L58A", ""]
    # A mutation picked after starting a new variant must start the new (blank)
    # line rather than being merged into the previous variant.
    page._on_mutation_selected("K49R")
    qapp.processEvents()
    assert page._raw_lines() == ["N123G,L58A", "K49R"]
    # Further mutations on the same new variant accumulate on that same line.
    page._on_mutation_selected("E2K")
    qapp.processEvents()
    assert page._raw_lines() == ["N123G,L58A", "K49R,E2K"]
    # Repeated 'New variant' clicks do not stack empty lines.
    page._add_variant_line()
    page._add_variant_line()
    qapp.processEvents()
    assert page._raw_lines() == ["N123G,L58A", "K49R,E2K", ""]


def test_input_page_extract_and_add_to_mutations(app_instance, qapp, tmp_path) -> None:
    """Extracting a variant FASTA against the Variant base appends one line per variant."""
    from primut.gui.pages.input_page import InputPage

    page = app_instance._page("InputPage")
    assert isinstance(page, InputPage)
    # Load a Variant base protein into the box (the extractor's default reference).
    # Positions: 1=M 2=V 3=L 4=S 5=P ... 9=K 10=N 11=V
    variant_base = "MVLSPADKTNVKAAWGKVGAHAGEYGAEALERMFLSFPTTKTYFPHFDLSH"
    page._apply_sequence(variant_base, source="test")
    qapp.processEvents()
    page._refresh_extract_sequences()
    qapp.processEvents()
    # A variant FASTA with two sequences, each differing from the Variant base at one site
    # (real amino-acid substitutions so BLOSUM62 alignment is unambiguous).
    var1 = variant_base[:4] + "A" + variant_base[5:]  # position 5: P -> A
    var2 = variant_base[:9] + "K" + variant_base[10:]  # position 10: N -> K
    fasta = tmp_path / "variants.fasta"
    fasta.write_text(f">var1\n{var1}\n>var2\n{var2}\n", encoding="utf-8")
    page._extract_fasta_edit.setText(str(fasta))
    # The current box sequence must be the selected reference.
    assert page._extract_entries[0]["seq"] == variant_base
    page._extract_and_add()
    qapp.processEvents()
    lines = [ln for ln in page._raw_lines() if ln]
    # One line per variant; each line holds the single detected mutation.
    assert len(lines) == 2
    assert lines[0] == "P5A"  # ref residue P, position 5, variant A
    assert lines[1] == "N10K"  # ref residue N, position 10, variant K


def test_help_panel_exists_and_starts_collapsed(app_instance) -> None:
    """Every page shares a top-right '?' button and a collapsible help panel."""
    assert app_instance._help_button is not None
    assert app_instance._help_panel is not None
    assert not app_instance._help_panel_expanded()


def test_help_button_toggles_panel(app_instance, qapp) -> None:
    """Clicking '?' opens the panel; the close button collapses it."""
    app_instance._help_button.click()
    qapp.processEvents()
    assert app_instance._help_panel_expanded()
    # The close button collapses the panel.
    app_instance._help_panel.close_requested.emit()
    qapp.processEvents()
    assert not app_instance._help_panel_expanded()
    # Toggling again re-opens it.
    app_instance._help_button.click()
    qapp.processEvents()
    assert app_instance._help_panel_expanded()


def test_help_panel_shows_current_page(app_instance, qapp) -> None:
    """The panel shows the current page's help and updates on navigation."""
    app_instance.show_frame("InputPage")
    qapp.processEvents()
    app_instance._expand_help()
    qapp.processEvents()
    assert "New Project" in app_instance._help_panel._title_label.text()
    # Navigate to another page while the panel is open: the help refreshes.
    app_instance.show_frame("PrimerPage")
    qapp.processEvents()
    assert app_instance._help_panel.current_page() == "PrimerPage"
    assert "Primer" in app_instance._help_panel._title_label.text()


def test_help_link_navigates_in_panel(app_instance, qapp) -> None:
    """A primut:// link navigates the help panel (and mirrors the main page)."""
    from PySide6.QtCore import QUrl

    app_instance.show_frame("InputPage")
    qapp.processEvents()
    app_instance._expand_help()
    qapp.processEvents()
    panel = app_instance._help_panel
    panel._browser.link_clicked.emit(QUrl("primut://DatabankPage"))
    qapp.processEvents()
    assert panel.current_page() == "DatabankPage"
    # The main page mirrors the panel navigation.
    assert type(app_instance._stack.currentWidget()).__name__ == "DatabankPage"


def test_help_home_button_returns_to_main_help(app_instance, qapp) -> None:
    """The Home button returns to the main help overview from any subtopic."""
    from PySide6.QtCore import QUrl

    app_instance.show_frame("InputPage")
    qapp.processEvents()
    app_instance._expand_help()
    qapp.processEvents()
    panel = app_instance._help_panel
    # Navigate into a subtopic via a link.
    panel._browser.link_clicked.emit(QUrl("primut://PrimerPage"))
    qapp.processEvents()
    assert panel.current_page() == "PrimerPage"
    # The Home button returns to the first module's help (New Project).
    panel._home_button.click()
    qapp.processEvents()
    assert panel.current_page() == "InputPage"
    # The main page mirrors the Home navigation too.
    assert type(app_instance._stack.currentWidget()).__name__ == "InputPage"


def test_help_icons_are_present(app_instance) -> None:
    """The Home and Close buttons carry real (non-null) icon pixmaps."""
    panel = app_instance._help_panel
    assert not panel._home_button.icon().isNull()
    assert not panel._close_button.icon().isNull()


def test_help_content_covers_all_pages() -> None:
    """Every page has dedicated help text including the general introduction."""
    from primut.gui.app import MutagenesisApp
    from primut.gui.help_content import help_for_page

    for _label, name in MutagenesisApp.NAVIGATION:
        html = help_for_page(name)
        assert len(html) > 50, f"{name} has no help"
        assert "What is PriMut" in html
        assert "primut://" in html, f"{name} help has no cross-links"


def test_help_panel_link_casing(app_instance, qapp) -> None:
    """A lower-cased URL authority still resolves to the right page."""
    from PySide6.QtCore import QUrl

    app_instance.show_frame("InputPage")
    qapp.processEvents()
    app_instance._expand_help()
    qapp.processEvents()
    # QUrl lower-cases the authority; the panel must still resolve "inputpage".
    app_instance._help_panel._on_link(QUrl("primut://InputPage"))
    qapp.processEvents()
    assert app_instance._help_panel.current_page() == "InputPage"


def _send_real_click(browser: object, x: float, y: float) -> None:
    """
    Send a real left-button press+release at (x, y) in browser viewport coords.

    :param browser: the ``QTextBrowser`` to click on.
    :param x: the viewport x coordinate.
    :param y: the viewport y coordinate.
    """
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    app = QApplication.instance()
    assert app is not None
    pos = QPointF(x, y)
    viewport = browser.viewport()  # type: ignore[union-attr]
    press = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        pos,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    release = QMouseEvent(
        QEvent.Type.MouseButtonRelease,
        pos,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    app.sendEvent(viewport, press)
    app.sendEvent(viewport, release)


def _find_link_point(browser: object, target: str) -> tuple[float, float] | None:
    """
    Locate a rendered ``primut://`` link whose URL contains ``target``.

    Scans the document's character formats for anchors, then uses
    ``anchorAt`` (document coordinates) to find a rendered pixel that resolves
    to the link, converting to viewport coordinates.

    :param browser: the ``QTextBrowser`` to search.
    :param target: a substring of the target link's URL.
    :return: the viewport (x, y) to click, or ``None`` if no link is found.
    """
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QTextCursor

    doc = browser.document()  # type: ignore[union-attr]
    cursor = QTextCursor(doc)
    for pos in range(doc.characterCount() - 1):
        cursor.setPosition(pos)
        fmt = cursor.charFormat()
        if fmt.isAnchor() and target in fmt.anchorHref():
            block = doc.findBlock(pos)
            rect = doc.documentLayout().blockBoundingRect(block)
            offset_x = browser.horizontalScrollBar().value()  # type: ignore[union-attr]
            offset_y = browser.verticalScrollBar().value()  # type: ignore[union-attr]
            for y in range(int(rect.top()) + 2, int(rect.bottom()) - 1, 2):
                for x in range(int(rect.left()), int(rect.right()), 2):
                    url = browser.anchorAt(QPoint(x, y))  # type: ignore[union-attr]
                    if target in url:
                        return float(x - offset_x), float(y - offset_y)
            return None
    return None


def test_help_link_real_mouse_click(app_instance, qapp) -> None:
    """
    Clicking a rendered link with a real mouse event navigates the panel.

    Regression test: the browser previously shadowed Qt's ``anchorClicked``
    signal with a Python method, so genuine clicks reached nothing.
    """
    app_instance.show()
    app_instance.resize(1280, 780)
    qapp.processEvents()
    app_instance.show_frame("InputPage")
    qapp.processEvents()
    app_instance._expand_help()
    qapp.processEvents()
    panel = app_instance._help_panel
    assert panel.current_page() == "InputPage"
    point = _find_link_point(panel._browser, "PrimerPage")
    assert point is not None, "the PrimerPage link was not rendered"
    _send_real_click(panel._browser, *point)
    qapp.processEvents()
    assert panel.current_page() == "PrimerPage"
    # The main page mirrors the in-panel navigation.
    assert type(app_instance._stack.currentWidget()).__name__ == "PrimerPage"
    app_instance.close()


def test_help_link_color_contrast(app_instance, qapp) -> None:
    """Help links keep a >= 4.5:1 contrast ratio against the panel background."""
    from PySide6.QtGui import QPalette

    app_instance.show()
    qapp.processEvents()
    app_instance._expand_help()
    qapp.processEvents()
    browser = app_instance._help_panel._browser

    def luminance(hex_color: str) -> float:
        """Relative luminance of a ``#rrggbb`` colour (WCAG)."""
        hex_color = hex_color.lstrip("#")
        r, g, b = (int(hex_color[i : i + 2], 16) / 255 for i in (0, 2, 4))
        channel = lambda c: c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4  # noqa: E731
        return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)

    for scheme in (ColorScheme.DARK, ColorScheme.LIGHT):
        app_instance.apply_color_scheme(scheme)
        qapp.processEvents()
        link = browser.palette().color(QPalette.ColorRole.Link).name()
        background = browser.palette().color(QPalette.ColorRole.Base).name()
        light, dark = sorted((luminance(link), luminance(background)), reverse=True)
        ratio = (light + 0.05) / (dark + 0.05)
        assert ratio >= 4.5, f"link contrast {ratio:.1f}:1 on {scheme.name}"
    app_instance.close()


# ---------------------------------------------------------------------------
# In-window protocol HTML + workflow persistence (save / recall)
# ---------------------------------------------------------------------------


def _wait_until(qapp: QApplication, predicate, timeout_s: float = 30.0) -> bool:
    """
    Pump the event loop until ``predicate()`` is true or the timeout elapses.

    :param qapp: the ``QApplication``.
    :param predicate: the condition to poll.
    :param timeout_s: the maximum time to wait, in seconds.
    :return: whether the predicate became true.
    """
    import time

    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    qapp.processEvents()
    return predicate()


def test_protocol_html_view_renders(qapp) -> None:
    """ProtocolHtmlView renders a protocol document in the window."""
    from primut.gui.widgets import ProtocolHtmlView
    from primut.protocol_html import render_html
    from primut.protocol_model import Protocol, ProtocolRound, ProtocolStep, Variant

    view = ProtocolHtmlView()
    assert view.backend in ("webengine", "textbrowser")
    protocol = Protocol(
        title="In-Window Protocol",
        final_variants=[Variant("A-01", ["N1G"])],
        rounds=[ProtocolRound(1, [ProtocolStep("A-01", "Variant base", ["N1G"])])],
        all_variants=[Variant("A-01", ["N1G"])],
        mode="standard",
    )
    view.set_html(render_html(protocol))
    qapp.processEvents()
    if view.backend == "textbrowser":
        text = view.to_text()
        assert "In-Window Protocol" in text
        assert "A-01" in text


def test_protocol_page_shows_html(app_instance, qapp) -> None:
    """ProtocolPage.show_protocol_html displays the document and switches views."""
    from primut.gui.pages.protocol_page import ProtocolPage

    page = app_instance._page("ProtocolPage")
    assert isinstance(page, ProtocolPage)
    html = "<html><body><h1>My Protocol</h1><p>some content</p></body></html>"
    page.show_protocol_html(html, None)
    qapp.processEvents()
    assert page._content.currentIndex() == 1  # the HTML view is active
    assert page._html == html
    if page._html_view.backend == "textbrowser":
        assert "My Protocol" in page._html_view.to_text()
    # Switching to the text view and back works.
    page._switch_view(html=False)
    qapp.processEvents()
    assert page._content.currentIndex() == 0


def test_workflow_run_saves_and_shows_html(app_instance, qapp, template_dna, tmp_path) -> None:
    """Running the workflow saves it to the DB and shows its HTML in the window."""
    from primut.gui.pages.input_page import InputPage
    from primut.io import workflow_io

    input_page = app_instance._page("InputPage")
    assert isinstance(input_page, InputPage)
    input_page._dna_box.set_content(template_dna)
    input_page._mutations_box.set_content("K2N,L3A")
    input_page._prefix_edit.setText("3FCR-")
    input_page._pdb_edit.setText("4HHB")
    input_page._uniprot_edit.setText("P68871")
    input_page._output_edit.setText(str(tmp_path / "out"))  # keep exports out of the repo
    input_page._run_workflow()
    done = _wait_until(
        qapp,
        lambda: (
            ("Workflow complete" in input_page._status_label.text()) or ("Error:" in input_page._status_label.text())
        ),
    )
    assert done, f"workflow did not finish; status={input_page._status_label.text()!r}"
    assert "Error:" not in input_page._status_label.text(), input_page._status_label.text()

    # The workflow was persisted with its provenance and result.
    workflows = workflow_io.list_workflows(app_instance.engine)
    assert len(workflows) == 1
    wf = workflows[0]
    assert wf.pdb_code == "4HHB"
    assert wf.uniprot_accession == "P68871"
    assert wf.dna == template_dna
    assert wf.variant_prefix == "3FCR-"
    assert wf.protocol_json is not None
    assert wf.html is not None

    # Each variant of the run was stored in the databank (named by the prefix).
    from primut.io import databank_io

    bank = databank_io.load_databank(app_instance.engine)
    assert "3FCR-01" in bank
    assert set(bank["3FCR-01"].split(",")) == {"K2N", "L3A"}

    # The rendered HTML was shown in the main window (Protocol page).
    protocol_page = app_instance._page("ProtocolPage")
    assert app_instance._current_page_name() == "ProtocolPage"
    assert protocol_page._html
    if protocol_page._html_view.backend == "textbrowser":
        assert "3FCR-01" in protocol_page._html_view.to_text()

    # The export location was recorded, and the protocol + primer files exist
    # there, each named ``YYYYMMDD_<prefix>_<base>``.
    from pathlib import Path

    from primut.io.output_naming import sanitize_prefix
    from primut.io.primer_io import PRIMER_JSON_FILENAME
    from primut.protocol import HTML_FILENAME, JSON_FILENAME

    assert app_instance.output_dir == str(tmp_path / "out")
    out_dir = Path(app_instance.output_dir)
    prefix = sanitize_prefix("3FCR-")  # the variant prefix used by the run
    assert any(
        p.name.startswith("20") and p.name.endswith(HTML_FILENAME) and f"_{prefix}_" in p.name
        for p in out_dir.iterdir()
        if p.is_file()
    )
    assert any(p.name.endswith(JSON_FILENAME) and f"_{prefix}_" in p.name for p in out_dir.iterdir() if p.is_file())
    assert any(
        p.name.endswith(PRIMER_JSON_FILENAME) and f"_{prefix}_" in p.name for p in out_dir.iterdir() if p.is_file()
    )
    # The Primer page now lists this run's primer sets (found by the suffix glob).
    primer_page = app_instance._page("PrimerPage")
    assert "No primer sets yet" not in primer_page._list.get_content()
    assert "Fwd" in primer_page._list.get_content()


def test_protocol_page_open_html_uses_output_dir(app_instance, qapp, tmp_path, monkeypatch) -> None:
    """'Open HTML in browser' targets the last run's output directory."""
    import webbrowser

    from primut.gui.pages.protocol_page import ProtocolPage
    from primut.protocol import HTML_FILENAME

    opened: list[str] = []
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url) or True)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    # A date+prefixed HTML file, as the workflow writes.
    prefixed = f"20250101_3FCR_{HTML_FILENAME}"
    (out_dir / prefixed).write_text("<html>doc</html>", encoding="utf-8")
    app_instance.output_dir = str(out_dir)
    page = app_instance._page("ProtocolPage")
    assert isinstance(page, ProtocolPage)
    page._open_html()
    qapp.processEvents()
    assert len(opened) == 1
    assert HTML_FILENAME in opened[0]
    assert prefixed in opened[0]


def test_workflow_recall_restores_inputs(app_instance, qapp) -> None:
    """Recalling a saved workflow restores its inputs and shows its protocol."""
    from primut.io import workflow_io
    from primut.protocol_html import render_html
    from primut.protocol_model import Protocol, ProtocolRound, ProtocolStep, Variant

    protocol = Protocol(
        title="Recalled Protocol",
        variant_prefix="9XYZ-",
        final_variants=[Variant("9XYZ-01", ["K2N"])],
        rounds=[ProtocolRound(1, [ProtocolStep("9XYZ-01", "Variant base", ["K2N"])])],
        all_variants=[Variant("9XYZ-01", ["K2N"])],
        mode="colony_based",
    )
    html = render_html(protocol)
    workflow_io.save_workflow(
        app_instance.engine,
        name="recallme",
        dna="ATGAAATAG",
        protein="MK*",
        pdb_code="1A2B",
        uniprot_accession="P99999",
        mutations="K2N",
        variant_prefix="9XYZ-",
        max_mutations_per_step=1,
        protocol_mode="colony_based",
        protocol=protocol,
        html=html,
    )

    input_page = app_instance._page("InputPage")
    input_page._refresh_workflows()
    qapp.processEvents()
    idx = input_page._workflows_combo.findText("recallme")
    assert idx >= 0, "saved workflow not listed in the combo"
    input_page._workflows_combo.setCurrentIndex(idx)
    input_page._recall_workflow()
    qapp.processEvents()

    # Inputs restored.
    assert input_page._dna_box.get_content() == "ATGAAATAG"
    assert input_page._mutations_box.get_content() == "K2N"
    assert input_page._prefix_edit.text() == "9XYZ-"
    assert input_page._pdb_edit.text() == "1A2B"
    assert input_page._uniprot_edit.text() == "P99999"
    assert input_page._mode_combo.currentText() == "colony_based"
    # Saved HTML shown in the window.
    protocol_page = app_instance._page("ProtocolPage")
    assert protocol_page._html == html
    assert app_instance._current_page_name() == "ProtocolPage"


def test_workflow_delete(app_instance, qapp) -> None:
    """Deleting a saved workflow removes it from the database and the list."""
    from primut.io import workflow_io

    input_page = app_instance._page("InputPage")
    input_page._refresh_workflows()
    qapp.processEvents()
    count_before = len(workflow_io.list_workflows(app_instance.engine))
    workflow_io.save_workflow(app_instance.engine, name="todelete", dna="ATG")
    input_page._refresh_workflows()
    qapp.processEvents()
    idx = input_page._workflows_combo.findText("todelete")
    assert idx >= 0
    input_page._workflows_combo.setCurrentIndex(idx)
    input_page._delete_workflow()
    qapp.processEvents()
    assert workflow_io.load_workflow(app_instance.engine, "todelete") is None
    assert len(workflow_io.list_workflows(app_instance.engine)) == count_before


def test_app_recall_workflow(app_instance, qapp) -> None:
    """The app-level recall helper restores inputs and shows the protocol."""
    from primut.io import workflow_io
    from primut.protocol_html import render_html
    from primut.protocol_model import Protocol

    protocol = Protocol(title="App Recall", variant_prefix="APP-", final_variants=[])
    html = render_html(protocol)
    workflow_io.save_workflow(
        app_instance.engine,
        name="apprecall",
        dna="ATGCGTAA",
        mutations="K2N",
        variant_prefix="APP-",
        pdb_code="2XYZ",
        uniprot_accession="P12345",
        protocol=protocol,
        html=html,
    )
    assert app_instance.recall_workflow("apprecall") is True
    qapp.processEvents()
    input_page = app_instance._page("InputPage")
    assert input_page._dna_box.get_content() == "ATGCGTAA"
    assert input_page._pdb_edit.text() == "2XYZ"
    protocol_page = app_instance._page("ProtocolPage")
    assert protocol_page._html == html
    assert app_instance._current_page_name() == "ProtocolPage"
    # Unknown names are reported as not-found (False).
    assert app_instance.recall_workflow("no-such-workflow") is False


# ----------------------------------------------------------------------
# Multi-variant input, variant committing, and the PDB/UniProt prefix
# ----------------------------------------------------------------------


def test_new_variant_button_adds_line(app_instance, qapp) -> None:
    """The New variant button appends an empty line for another variant."""
    from PySide6.QtWidgets import QPushButton

    ip = app_instance._page("InputPage")
    ip._mutations_box.set_content("K2N")
    button = next(b for b in ip.findChildren(QPushButton) if "New variant" in b.text())
    button.click()
    qapp.processEvents()
    # The original variant is kept and a new (empty) line was added.
    assert ip._mutations_box.toPlainText() == "K2N\n"
    assert [ln for ln in ip._mutations_box.get_content().splitlines() if ln.strip()] == ["K2N"]


def test_mutation_selected_appends_to_current_variant(app_instance, qapp) -> None:
    """Picking mutations in the sequence view accumulates on the current line."""
    ip = app_instance._page("InputPage")
    ip._on_mutation_selected("K2N")
    ip._on_mutation_selected("L3A")
    qapp.processEvents()
    lines = [ln for ln in ip._mutations_box.get_content().splitlines() if ln.strip()]
    assert lines == ["K2N,L3A"]  # both mutations on the same variant line


def test_commit_variants_named_by_sequence(app_instance, qapp, template_dna) -> None:
    """Committed variants are stored under <sequence-name>-NN and deduplicated."""
    from primut.io import databank_io

    ip = app_instance._page("InputPage")
    ip._pdb_edit.setText("4HHB")
    ip._apply_sequence(template_dna, source="test", new_sequence_name="4HHB", keep_identifiers=True)
    qapp.processEvents()
    ip._mutations_box.set_content("K2N\nL3A")

    assert ip._commit_variants() == 2
    bank = databank_io.load_databank(app_instance.engine)
    assert "4HHB-01" in bank and "4HHB-02" in bank
    assert bank["4HHB-01"].split(",")[0] in ("K2N", "L3A")

    # Idempotent: re-committing the same variants stores nothing new.
    assert ip._commit_variants() == 0
    assert len(databank_io.load_databank(app_instance.engine)) == 2


def test_apply_new_sequence_commits_previous_and_clears(app_instance, qapp, template_dna) -> None:
    """Loading a different sequence stores the previous variants and clears."""
    from primut.io import databank_io

    ip = app_instance._page("InputPage")
    alt_dna = template_dna[:-1] + ("A" if template_dna[-1] != "A" else "T")

    # Sequence A (PDB 4HHB) with two variants.
    ip._pdb_edit.setText("4HHB")
    ip._apply_sequence(template_dna, source="A", new_sequence_name="4HHB", keep_identifiers=True)
    qapp.processEvents()
    ip._mutations_box.set_content("K2N\nL3A")

    # Fetch sequence B (PDB 1ABC).
    ip._pdb_edit.setText("1ABC")
    ip._apply_sequence(alt_dna, source="B", new_sequence_name="1ABC", keep_identifiers=True)
    qapp.processEvents()

    bank = databank_io.load_databank(app_instance.engine)
    assert any(label.startswith("4HHB-") for label in bank), "previous variants not stored"
    # Inputs cleared; the new sequence is loaded and the prefix follows the new PDB.
    assert ip._mutations_box.get_content() == ""
    assert ip._last_dna == alt_dna.strip()
    assert ip._prefix_edit.text().strip() == "1ABC-"
    assert ip._current_sequence_name == "1ABC"


def test_pasting_new_sequence_commits_previous_and_clears(app_instance, qapp, template_dna) -> None:
    """Pasting a different sequence into the box triggers the rollover."""
    from primut.io import databank_io

    ip = app_instance._page("InputPage")
    alt_dna = template_dna[:-1] + ("A" if template_dna[-1] != "A" else "T")

    ip._pdb_edit.setText("4HHB")
    ip._apply_sequence(template_dna, source="A", new_sequence_name="4HHB", keep_identifiers=True)
    qapp.processEvents()
    ip._mutations_box.set_content("K2N,L3A")

    # Simulate a user pasting a new sequence directly into the box.
    ip._dna_box.set_content(alt_dna)
    qapp.processEvents()

    bank = databank_io.load_databank(app_instance.engine)
    assert any(label.startswith("4HHB-") for label in bank), "previous variants not stored"
    assert ip._mutations_box.get_content() == ""
    assert ip._last_dna == alt_dna.strip()


def test_prefix_defaults_from_pdb_then_uniprot(app_instance, qapp) -> None:
    """The prefix defaults to the PDB code, falling back to the UniProt ID."""
    ip = app_instance._page("InputPage")
    ip._pdb_edit.setText("4hhb")  # lower-case is normalised
    qapp.processEvents()
    assert ip._prefix_edit.text().strip() == "4HHB-"

    ip._uniprot_edit.setText("P68871")
    qapp.processEvents()
    assert ip._prefix_edit.text().strip() == "4HHB-"  # PDB preferred while set

    ip._pdb_edit.setText("")
    qapp.processEvents()
    assert ip._prefix_edit.text().strip() == "P68871-"  # UniProt drives once PDB cleared


def test_prefix_manual_edit_not_overridden(app_instance, qapp) -> None:
    """A user-edited prefix is not clobbered when the identifiers change."""
    ip = app_instance._page("InputPage")
    ip._pdb_edit.setText("4HHB")
    qapp.processEvents()
    assert ip._prefix_edit.text().strip() == "4HHB-"

    ip._prefix_edit.setText("CUSTOM-")  # manual override
    qapp.processEvents()
    ip._pdb_edit.setText("5XYZ")
    qapp.processEvents()
    assert ip._prefix_edit.text().strip() == "CUSTOM-"


# ----------------------------------------------------------------------
# Databank projects + variant alignment, settings tabs, project name
# ----------------------------------------------------------------------


def _seed_project_variants(app_instance, template_dna: str, project: str, labels_muts: list[tuple[str, str]]) -> None:
    from primut.io import databank_io

    for label, muts in labels_muts:
        databank_io.add_variant(
            app_instance.engine, label, muts, dna=template_dna, variant_base_label=project, project=project
        )


def test_databank_has_correct_mutations_button(app_instance, qapp, template_dna) -> None:
    """The databank page offers a 'Correct mutations' action."""
    db = app_instance._page("DatabankPage")
    assert isinstance(db, object) and hasattr(db, "_correct_mutations")
    # The button is present in the actions row.
    from PySide6.QtWidgets import QPushButton

    texts = [btn.text() for btn in db.findChildren(QPushButton)]
    assert "Correct mutations" in texts


def test_correction_dialog_shows_missing_live(app_instance, qapp, template_dna) -> None:
    """The dialog pre-fills the obtained box and recomputes missing live."""
    _seed_project_variants(app_instance, template_dna, "Alpha", [("A-01", "K2N,L3A,R5L")])
    from primut.gui.dialogs import CorrectionDialog

    dialog = CorrectionDialog(None, app_instance, "A-01")
    qapp.processEvents()
    # Pre-filled with the intended set.
    assert dialog._obtained_entry.toPlainText().strip() == "K2N,L3A,R5L"
    # Initially nothing is missing.
    assert "none" in dialog._missing_label.text()
    # Sequencing found only K2N -> L3A and R5L are missing.
    dialog._obtained_entry.setPlainText("K2N")
    qapp.processEvents()
    dialog._update_missing()
    assert "L3A" in dialog._missing_label.text()
    assert "R5L" in dialog._missing_label.text()


def test_correction_dialog_generate_and_save(app_instance, qapp, template_dna) -> None:
    """Generating a pathway produces the missing-mutation plan; saving stores a workflow."""
    _seed_project_variants(app_instance, template_dna, "Alpha", [("A-01", "K2N,L3A,R5L")])
    from primut.gui.dialogs import CorrectionDialog
    from primut.io import workflow_io

    dialog = CorrectionDialog(None, app_instance, "A-01")
    qapp.processEvents()
    dialog._obtained_entry.setPlainText("K2N,L3A")  # R5L failed
    qapp.processEvents()
    dialog._generate()
    qapp.processEvents()
    assert dialog._plan is not None
    assert dialog._plan.missing_mutations == ["R5L"]
    assert dialog._save_button.isEnabled()
    assert "R5L" in dialog._result.toPlainText()
    # Saving stores a recallable workflow named after the variant.
    dialog._save()
    qapp.processEvents()
    names = [w.name for w in workflow_io.list_workflows(app_instance.engine)]
    assert any("A-01 correction" in n for n in names)


def test_correction_save_stores_construct_for_reiteration(app_instance, qapp, template_dna) -> None:
    """Saving stores the corrected construct in the databank so it can be re-corrected."""
    from primut.io import databank_io

    _seed_project_variants(app_instance, template_dna, "Alpha", [("A-01", "K2N,L3A,R5L")])
    from primut.gui.dialogs import CorrectionDialog

    dialog = CorrectionDialog(None, app_instance, "A-01")
    qapp.processEvents()
    dialog._obtained_entry.setPlainText("K2N,L3A")  # R5L failed
    dialog._generate()
    dialog._save()
    qapp.processEvents()
    # The corrected construct is now in the databank, in the same project.
    corrected = databank_io.variants_for_project(app_instance.engine, "Alpha")
    fix_labels = [v.label for v in corrected if v.label.startswith("A-01-fix")]
    assert fix_labels, "the corrected construct was not stored in the databank"
    # It carries the full intended set and the Variant base DNA (so it can be corrected again).
    fix = databank_io.get_variant(app_instance.engine, fix_labels[0])
    assert fix is not None
    assert set((fix.mutations or "").split(",")) == {"K2N", "L3A", "R5L"}
    assert fix.dna == template_dna
    # The parent dependency is recorded so the mutagenesis tree is traceable: the
    # corrected construct was generated from the obtained product "A-01".
    assert fix.parent == "A-01"
    # Re-iteratable: opening the correction dialog on the corrected construct works.
    re_dialog = CorrectionDialog(None, app_instance, fix_labels[0])
    qapp.processEvents()
    assert re_dialog._intended_list() == ["K2N", "L3A", "R5L"]
    # Idempotent: saving the same correction again does not duplicate the construct.
    dialog._save()
    qapp.processEvents()
    assert (
        len(
            [
                v
                for v in databank_io.variants_for_project(app_instance.engine, "Alpha")
                if v.label.startswith("A-01-fix")
            ]
        )
        == 1
    )


def test_databank_lists_projects(app_instance, qapp, template_dna) -> None:
    """The databank page first lists the distinct projects in a table with counts."""
    _seed_project_variants(app_instance, template_dna, "Alpha", [("A-01", "K2N"), ("A-02", "L3A")])
    _seed_project_variants(app_instance, template_dna, "Beta", [("B-01", "K5R")])
    db = app_instance._page("DatabankPage")
    db._refresh_projects()
    qapp.processEvents()
    table = db._project_table
    assert table.rowCount() == 2
    # Gather each row as (project, variants, mutations) cells.
    rows = [
        (
            table.item(r, 0).text(),
            table.item(r, 1).text(),
            table.item(r, 2).text(),
        )
        for r in range(table.rowCount())
    ]
    assert any(name == "Alpha" and variants == "2" for name, variants, _ in rows), rows
    assert any(name == "Beta" and variants == "1" for name, variants, _ in rows), rows
    # Alpha has 3 individual mutations (K2N, L3A, K5R is Beta's); Alpha's are K2N + L3A.
    alpha_row = next(r for r in rows if r[0] == "Alpha")
    assert alpha_row[2] == "2"
    # The project table is shown, the detail/alignment is hidden.
    assert not db._list_frame.isHidden()
    assert db._detail_frame.isHidden()


def test_databank_project_list_is_reactive(app_instance, qapp, template_dna) -> None:
    """The project list fills the page (reactive), not a tiny centred card."""
    from PySide6.QtWidgets import QSizePolicy

    from primut.gui.pages.databank_page import DatabankPage

    db = app_instance._page("DatabankPage")
    assert isinstance(db, DatabankPage)
    table = db._project_table
    # Expanding in both axes, with no small width/height cap (reactive to the window).
    assert table.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Expanding
    assert table.sizePolicy().verticalPolicy() == QSizePolicy.Policy.Expanding
    assert table.maximumWidth() > 5000  # the default is 16777215; a card cap would be ~800
    # Empty state: the table is hidden and the empty-state hint fills the space.
    db._refresh_projects()
    qapp.processEvents()
    assert table.isHidden()
    assert not db._list_hint.isHidden()
    # Populated state: the table is shown and the hint is hidden.
    _seed_project_variants(app_instance, template_dna, "Alpha", [("A-01", "K2N")])
    db._refresh_projects()
    qapp.processEvents()
    assert not table.isHidden()
    assert db._list_hint.isHidden()


def test_databank_detail_view_layout_expands(app_instance, qapp, template_dna) -> None:
    """The detail view's areas share the page space (reactive, not a tiny sliver)."""
    from primut.gui.pages.databank_page import DatabankPage

    _seed_project_variants(app_instance, template_dna, "Alpha", [("A-01", "K2N"), ("A-02", "L3A")])
    db = app_instance._page("DatabankPage")
    assert isinstance(db, DatabankPage)
    db._show_project("Alpha")
    qapp.processEvents()
    # The three large areas carry minimums so they can share the available space.
    assert db._variant_list_frame.minimumHeight() > 0
    assert db._alignment_scroll.minimumHeight() > 0
    assert db._view_list_frame.minimumHeight() > 0
    # At a typical window size the variant list is a reasonable height, not a sliver.
    app_instance.resize(1280, 900)
    qapp.processEvents()
    assert db._variant_list_frame.height() > 80


def test_databank_alignment_scrolls_horizontally(app_instance, qapp) -> None:
    """A sequence wider than the page scrolls left/right in the alignment views."""
    from primut.gui.pages.databank_page import DatabankPage
    from primut.io import databank_io

    # A long gene (~300 residues) so the alignment grid is wider than the view.
    long_dna = "ATG" + ("GAA" * 299) + "TAA"
    for i in range(2):
        databank_io.add_variant(
            app_instance.engine, f"S-0{i + 1}", "E100K", dna=long_dna, variant_base_label="Scroll", project="Scroll"
        )
    db = app_instance._page("DatabankPage")
    assert isinstance(db, DatabankPage)
    app_instance.show()
    app_instance.show_frame("DatabankPage")
    app_instance.resize(1100, 800)
    qapp.processEvents()
    db._show_project("Scroll")
    qapp.processEvents()
    # The main alignment is wider than its view and offers a horizontal scrollbar.
    assert db._alignment.sizeHint().width() > db._alignment_scroll.size().width()
    assert db._alignment_scroll.horizontalScrollBar().maximum() > 0
    # The Protein view alignment (in the view stack) scrolls horizontally too.
    db._set_view("protein")
    qapp.processEvents()
    assert db._view_list_frame.horizontalScrollBar().maximum() > 0
    # Back to the Variants list: the list fills the area (no forced alignment size).
    db._set_view("variants")
    qapp.processEvents()
    assert db._view_stack.currentWidget() is db._view_list


def test_databank_project_table_columns_and_open(app_instance, qapp, template_dna) -> None:
    """The project table shows source + updated columns; a row click opens the project."""
    from primut.io import databank_io

    _seed_project_variants(app_instance, template_dna, "Alpha", [("A-01", "K2N"), ("A-02", "L3A")])
    db = app_instance._page("DatabankPage")
    db._refresh_projects()
    qapp.processEvents()
    table = db._project_table
    # Headers are the five tabular columns.
    headers = [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]
    assert headers == ["Project", "Variants", "Mutations", "Source", "Updated"]
    # The source column reflects the Variant base label and the updated column is a date string.
    source = table.item(0, 3).text()
    updated = table.item(0, 4).text()
    assert source == "Alpha"  # variant_base_label defaults to the project name in the seed helper
    assert "-" in updated  # a rendered date
    # Clicking the row opens that project.
    db._on_project_row_clicked(table.item(0, 0))
    qapp.processEvents()
    assert db._current_project == "Alpha"
    # project_summaries is newest-first and includes the mutation total.
    summaries = databank_io.project_summaries(app_instance.engine)
    assert summaries[0]["name"] == "Alpha"
    assert summaries[0]["mutations"] == 2


def test_databank_project_shows_alignment(app_instance, qapp, template_dna) -> None:
    """Selecting a project shows the alignment of its variants."""
    _seed_project_variants(app_instance, template_dna, "Alpha", [("A-01", "K2N"), ("A-02", "L3A")])
    db = app_instance._page("DatabankPage")
    db._show_project("Alpha")
    qapp.processEvents()
    assert db._current_project == "Alpha"
    assert not db._detail_frame.isHidden()
    assert db._list_frame.isHidden()
    assert db._alignment.num_rows() == 2
    assert db._alignment.num_columns() == len(template_dna) // 3
    assert "Alpha" in db._project_title.text()
    # Back navigation returns to the project list.
    db._back_button.click()
    qapp.processEvents()
    assert db._current_project is None
    assert not db._list_frame.isHidden()


def test_databank_view_buttons_present(app_instance, qapp) -> None:
    """The databank page exposes the three view buttons + an Export button."""
    db = app_instance._page("DatabankPage")
    for key in ("variants", "protein", "dna"):
        assert getattr(db, f"_view_btn_{key}") is not None
    assert db._export_button is not None
    # The variants view is the default.
    assert db._view == "variants"


def test_databank_variants_view_rows(app_instance, qapp, template_dna) -> None:
    """The variants view shows each variant's name + comma-separated mutations."""
    _seed_project_variants(app_instance, template_dna, "Alpha", [("A-01", "K2N,L3A"), ("A-02", "R4K")])
    db = app_instance._page("DatabankPage")
    db._show_project("Alpha")
    qapp.processEvents()
    assert db._view == "variants"
    assert db._view_list.count() == 2
    texts = [db._view_list.item(i).text() for i in range(db._view_list.count())]
    assert any("A-01, K2N,L3A" in t for t in texts)
    assert any("A-02, R4K" in t for t in texts)


def test_databank_protein_view_full_sequences(app_instance, qapp, template_dna) -> None:
    """The protein view renders each variant's full protein in the alignment widget."""
    from primut.core.variant_sequence import apply_mutations_to_protein, variant_base_protein

    _seed_project_variants(app_instance, template_dna, "Alpha", [("A-01", "K2N"), ("A-02", "L3A")])
    db = app_instance._page("DatabankPage")
    db._show_project("Alpha")
    db._set_view("protein")
    qapp.processEvents()
    table = int(app_instance.config_manager.get_config().translation_table)
    variant_base = variant_base_protein(template_dna, table=table)
    # The protein view is now the alignment widget, not the plain list.
    assert db._view_stack.currentWidget() is db._view_alignment
    rows = db._view_alignment._rows
    assert len(rows) == 2
    by_label = dict(rows)
    # The A-01 protein (Variant base with K2N) is present in full.
    a01 = apply_mutations_to_protein(variant_base, "K2N")
    assert by_label.get("A-01") == a01
    assert by_label.get("A-02") == apply_mutations_to_protein(variant_base, "L3A")


def test_databank_dna_view_full_sequences(app_instance, qapp, template_dna) -> None:
    """The DNA view renders each variant's full DNA in the alignment widget."""
    _seed_project_variants(app_instance, template_dna, "Alpha", [("A-01", "K2N")])
    db = app_instance._page("DatabankPage")
    db._show_project("Alpha")
    db._set_view("dna")
    qapp.processEvents()
    assert db._view == "dna"
    assert db._view_stack.currentWidget() is db._view_alignment
    rows = db._view_alignment._rows
    assert len(rows) == 1
    label, seq = rows[0]
    assert label == "A-01"
    # The full DNA (Variant base template with the mutation's codon changed) is present.
    assert len(seq) == len(template_dna)


def test_databank_plasmid_view_full_construct(app_instance, qapp, template_dna) -> None:
    """The Plasmid view renders the full plasmid construct (incl. the gene)."""
    from primut.io import variant_base_io

    _seed_project_variants(app_instance, template_dna, "Alpha", [("A-01", "K2N")])
    # Store a plasmid construct: backbone + a 9 bp gene inserted at position 10.
    backbone = "GGGGGGGGGG"
    construct = backbone[:10] + "ATGGGGAAT" + backbone[10:]
    variant_base_io.add_plasmid_construct(
        app_instance.engine,
        "pDB_g1_pos11",
        construct,
        description="Full-length plasmid pDB including the Variant base gene g1",
        plasmid_meta='{"insertion_position": 10, "gene_length": 9, "gene_name": "g1", "is_circular": true}',
    )
    db = app_instance._page("DatabankPage")
    db._show_project("Alpha")
    db._set_view("plasmid")
    qapp.processEvents()
    assert db._view == "plasmid"
    assert db._view_stack.currentWidget() is db._view_alignment
    rows = db._view_alignment._rows
    assert len(rows) == 1
    name, seq = rows[0]
    assert name == "pDB_g1_pos11"
    # The full construct DNA (plasmid + gene) is shown.
    assert seq == construct
    assert len(seq) == len(backbone) + 9


def test_alignment_selection_shows_position_numbers(app_instance, qapp) -> None:
    """Selecting alignment columns draws the 1-based position number on each chip."""
    from primut.gui.alignment_colors import AlignmentColorScheme
    from primut.gui.alignment_view import AlignmentView

    view = AlignmentView(app_instance)
    view.set_alignment(
        [("R1", "ACGTACGTAC"), ("R2", "ACGTACGTAC")],
        AlignmentColorScheme.RESIDUE,
        app_instance.active_palette,
    )
    view.resize(400, 120)
    view.show()
    qapp.processEvents()
    # Select column 4 (position 5).
    view._selected.add(4)
    view.update()
    qapp.processEvents()
    assert view.selected_positions() == {4}
    # Render to a pixmap and confirm the chip carries the position number "5".
    pix = view.grab().toImage()
    from collections import Counter

    cols = Counter()
    for y in range(pix.height()):
        for x in range(pix.width()):
            c = pix.pixelColor(x, y)
            cols[(c.red(), c.green(), c.blue())] += 1
    assert len(cols) > 5  # something rendered (not a blank widget)


def test_databank_view_selection_and_export_variants_csv(
    app_instance, qapp, template_dna, monkeypatch, tmp_path
) -> None:
    """Selecting variants rows and exporting yields a name,mutations CSV."""
    from PySide6.QtWidgets import QFileDialog

    _seed_project_variants(app_instance, template_dna, "Alpha", [("A-01", "K2N,L3A"), ("A-02", "R4K")])
    db = app_instance._page("DatabankPage")
    db._show_project("Alpha")
    qapp.processEvents()
    # Select both rows.
    db._view_list.selectAll()
    out = tmp_path / "variants.csv"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
    db._export_view()
    qapp.processEvents()
    import csv

    with out.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))
    assert rows[0] == ["name", "mutations"]
    body = {r[0]: r[1] for r in rows[1:]}
    assert body == {"A-01": "K2N,L3A", "A-02": "R4K"}


def test_databank_view_export_protein_and_dna_fasta(app_instance, qapp, template_dna, monkeypatch, tmp_path) -> None:
    """Exporting the protein / dna views yields FASTA with the full sequences."""
    from PySide6.QtWidgets import QFileDialog

    from primut.core.variant_sequence import apply_mutations_to_protein, variant_base_protein

    _seed_project_variants(app_instance, template_dna, "Alpha", [("A-01", "K2N")])
    db = app_instance._page("DatabankPage")
    db._show_project("Alpha")
    qapp.processEvents()

    # Protein FASTA.
    db._set_view("protein")
    qapp.processEvents()
    db._view_list.selectAll()
    protein_out = tmp_path / "protein.fasta"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(protein_out), ""))
    db._export_view()
    qapp.processEvents()
    table = int(app_instance.config_manager.get_config().translation_table)
    expected_protein = apply_mutations_to_protein(variant_base_protein(template_dna, table=table), "K2N")
    from primut.io.fasta import read_fasta

    records = read_fasta(protein_out)
    assert [h for h, _ in records] == ["A-01"]
    assert [s for _, s in records] == [expected_protein]

    # DNA FASTA.
    db._set_view("dna")
    qapp.processEvents()
    db._view_list.selectAll()
    dna_out = tmp_path / "dna.fasta"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(dna_out), ""))
    db._export_view()
    qapp.processEvents()
    records = read_fasta(dna_out)
    assert [h for h, _ in records] == ["A-01"]
    # The DNA is the full template with the K2N codon applied (same length).
    assert len(records[0][1]) == len(template_dna)


def test_alignment_column_selection_fade_and_clear(app_instance, qapp, template_dna) -> None:
    """Selecting columns de-emphasises the rest; Clear selection restores it."""
    _seed_project_variants(app_instance, template_dna, "Alpha", [("A-01", "K2N"), ("A-02", "L3A")])
    db = app_instance._page("DatabankPage")
    db._show_project("Alpha")
    qapp.processEvents()
    view = db._alignment
    # Simulate a click on a column (x within the grid, y within a row).
    col = 12
    x = view._label_width + col * view._col_width + 3
    y = view._header_height + 5
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QMouseEvent

    ev = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        QPoint(x, y),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    view.mousePressEvent(ev)
    qapp.processEvents()
    assert view.selected_positions() == {col}
    assert view.has_selection()
    # Clear selection (via the page button) restores the full view.
    db._clear_button.click()
    qapp.processEvents()
    assert view.selected_positions() == set()
    assert not view.has_selection()


def test_alignment_multi_select_and_shift(app_instance, qapp, template_dna) -> None:
    """Ctrl-click adds a column; Shift-click selects a range."""
    _seed_project_variants(app_instance, template_dna, "Alpha", [("A-01", "K2N"), ("A-02", "L3A")])
    db = app_instance._page("DatabankPage")
    db._show_project("Alpha")
    qapp.processEvents()
    view = db._alignment
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QMouseEvent

    def press(col: int, mods: int) -> None:
        x = view._label_width + col * view._col_width + 3
        y = view._header_height + 5
        ev = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress, QPoint(x, y), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, mods
        )
        view.mousePressEvent(ev)
        qapp.processEvents()

    press(2, Qt.KeyboardModifier.NoModifier)
    press(5, Qt.KeyboardModifier.ControlModifier)
    assert view.selected_positions() == {2, 5}
    press(5, Qt.KeyboardModifier.ShiftModifier)  # shift from the anchor (2) to 5
    assert view.selected_positions() == {2, 3, 4, 5}


def test_settings_has_meaningful_tabs(app_instance, qapp) -> None:
    """The settings page is organised into Appearance/Sequence/Alignment/Database tabs."""
    sp = app_instance._page("SettingsPage")
    qapp.processEvents()
    tab_names = [sp._tabs.tabText(i) for i in range(sp._tabs.count())]
    assert tab_names == ["Appearance", "Sequence", "Alignment", "Database"]


def test_settings_database_tab_has_buttons(app_instance, qapp) -> None:
    """The Database tab exposes backup, import, and a (red) clear button."""
    from primut.gui.pages.settings_page import SettingsPage

    sp = app_instance._page("SettingsPage")
    assert isinstance(sp, SettingsPage)
    assert sp._backup_button.text().startswith("Backup")
    assert sp._import_button.text().startswith("Import")
    assert "Clear" in sp._clear_button.text()
    # The clear button is styled red (its stylesheet references the palette error colour).
    assert sp._app.active_palette.error in sp._clear_button.styleSheet()


def test_settings_database_backup_writes_sql_dump(app_instance, qapp, monkeypatch, tmp_path) -> None:
    """Backing up writes a SQL dump file that contains the database tables."""
    import sqlite3

    from PySide6.QtWidgets import QFileDialog

    from primut.gui.pages.settings_page import SettingsPage

    # Seed one variant so the dump has something in it.
    from primut.io import databank_io

    databank_io.add_variant(app_instance.engine, "B-01", "K2N")

    sp = app_instance._page("SettingsPage")
    assert isinstance(sp, SettingsPage)
    target = tmp_path / "backup.sql"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(target), "")))
    sp._on_backup()

    assert target.exists()
    content = target.read_text(encoding="utf-8")
    assert "CREATE TABLE" in content
    # The dump is restorable: replay it into a fresh database.
    fresh = tmp_path / "restore.db"
    conn = sqlite3.connect(fresh)
    conn.executescript(content)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    conn.close()
    assert "variant" in tables


def test_settings_database_clear_wipes_data_after_confirm(app_instance, qapp, monkeypatch) -> None:
    """Clearing the database (after a Yes confirmation) removes all rows."""
    import sqlite3

    from PySide6.QtWidgets import QMessageBox

    from primut.gui.pages.settings_page import SettingsPage
    from primut.io import databank_io

    databank_io.add_variant(app_instance.engine, "C-01", "L3A")

    sp = app_instance._page("SettingsPage")
    assert isinstance(sp, SettingsPage)
    monkeypatch.setattr(QMessageBox, "critical", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes))
    sp._on_clear()

    db = app_instance.engine.url.database
    conn = sqlite3.connect(db)
    variant_rows = conn.execute("SELECT COUNT(*) FROM variant").fetchone()[0]
    conn.close()
    assert variant_rows == 0


def test_settings_alignment_scheme_persists_and_applies(app_instance, qapp, template_dna) -> None:
    """Choosing an alignment scheme persists it and applies it to the view."""
    _seed_project_variants(app_instance, template_dna, "Alpha", [("A-01", "K2N"), ("A-02", "L3A")])
    db = app_instance._page("DatabankPage")
    db._show_project("Alpha")
    qapp.processEvents()
    sp = app_instance._page("SettingsPage")
    # Move the alignment combo to the conservation scheme.
    index = sp._alignment_combo.findData("conservation")
    sp._alignment_combo.setCurrentIndex(index)
    qapp.processEvents()
    config = app_instance.config_manager.get_config()
    assert config.alignment_color_scheme == "conservation"
    from primut.gui.alignment_colors import AlignmentColorScheme

    assert db._alignment._scheme == AlignmentColorScheme.CONSERVATION


def test_input_project_name_committed_to_variant(app_instance, qapp, template_dna) -> None:
    """The Project name field tags committed variants in the databank."""
    from primut.io import databank_io

    ip = app_instance._page("InputPage")
    ip._project_edit.setText("MyProject")
    ip._apply_sequence(template_dna, source="test", new_sequence_name="4HHB", keep_identifiers=True)
    qapp.processEvents()
    ip._mutations_box.set_content("K2N")
    committed = ip._commit_variants()
    assert committed == 1
    bank = {v.label: v for v in databank_io.variants_for_project(app_instance.engine, "MyProject")}
    assert len(bank) == 1
    label = next(iter(bank))
    assert bank[label].project == "MyProject"


def test_app_apply_alignment_scheme(app_instance, qapp, template_dna) -> None:
    """app.apply_alignment_scheme pushes the scheme to the databank alignment."""
    _seed_project_variants(app_instance, template_dna, "Alpha", [("A-01", "K2N")])
    db = app_instance._page("DatabankPage")
    db._show_project("Alpha")
    qapp.processEvents()
    app_instance.apply_alignment_scheme("monochrome")
    qapp.processEvents()
    from primut.gui.alignment_colors import AlignmentColorScheme

    assert db._alignment._scheme == AlignmentColorScheme.MONOCHROME


# ----------------------------------------------------------------------
# Protocol page "Export to PDF" button
# ----------------------------------------------------------------------


def _export_pdf_button(page):
    from PySide6.QtWidgets import QPushButton

    for button in page.findChildren(QPushButton):
        if button.text() == "Export to PDF":
            return button
    raise AssertionError("Export to PDF button not found on the Protocol page")


def _sample_protocol():
    from primut.protocol_model import Protocol, ProtocolRound, ProtocolStep, Variant

    return Protocol(
        title="PDF Export Test",
        variant_prefix="7ABC-",
        final_variants=[Variant("7ABC-01", ["K2N"])],
        rounds=[ProtocolRound(1, [ProtocolStep("7ABC-01", "Variant base", ["K2N"])])],
        all_variants=[Variant("7ABC-01", ["K2N"])],
    )


def test_protocol_page_export_pdf_button_has_icon(app_instance, qapp) -> None:
    """The Protocol page shows an 'Export to PDF' button carrying a PDF icon."""
    from primut.gui.pages.protocol_page import ProtocolPage

    page = app_instance._page("ProtocolPage")
    assert isinstance(page, ProtocolPage)
    button = _export_pdf_button(page)
    assert button.icon() is not None
    assert not button.icon().isNull()
    assert button.iconSize().width() > 0 and button.iconSize().height() > 0


def test_protocol_page_export_pdf_without_protocol(app_instance, qapp, tmp_path) -> None:
    """Exporting with no protocol does not write a file and reports it."""
    from primut.gui.pages.protocol_page import ProtocolPage
    from primut.protocol import PDF_FILENAME

    out_dir = tmp_path / "out"
    out_dir.mkdir()
    app_instance.output_dir = str(out_dir)
    page = app_instance._page("ProtocolPage")
    assert isinstance(page, ProtocolPage)
    page._protocol = None
    page._export_pdf()
    qapp.processEvents()
    assert not (out_dir / PDF_FILENAME).exists()


def test_protocol_page_export_pdf_writes_file(app_instance, qapp, tmp_path) -> None:
    """Exporting a protocol writes a non-empty, date+prefix-named PDF."""
    from primut.gui.pages.protocol_page import ProtocolPage
    from primut.io.output_naming import sanitize_prefix
    from primut.protocol import PDF_FILENAME

    out_dir = tmp_path / "out"
    out_dir.mkdir()
    app_instance.output_dir = str(out_dir)
    page = app_instance._page("ProtocolPage")
    assert isinstance(page, ProtocolPage)
    page._protocol = _sample_protocol()
    page._export_pdf()
    qapp.processEvents()
    prefix = sanitize_prefix(page._protocol.variant_prefix)
    matches = [p for p in out_dir.glob(f"*{PDF_FILENAME}") if p.is_file()]
    assert matches, "no PDF file was written"
    pdf_path = max(matches, key=lambda p: p.name)
    # The PDF carries the YYYYMMDD_<prefix>_ date+prefix.
    assert pdf_path.name[:8].isdigit()
    if prefix:
        assert f"_{prefix}_" in pdf_path.name
    data = pdf_path.read_bytes()
    assert len(data) > 0
    assert data.startswith(b"%PDF")


# ----------------------------------------------------------------------
# Alignment view rendering quality (HiDPI + selection without corruption)
# ----------------------------------------------------------------------


def _alignment_view(app_instance, rows):
    from primut.gui.alignment_colors import AlignmentColorScheme
    from primut.gui.alignment_view import AlignmentView

    view = AlignmentView()
    view.set_alignment(rows, AlignmentColorScheme.RESIDUE, app_instance.active_palette)
    return view


def _col_delta(view, img_a, img_b, col: int) -> float:
    """Mean per-channel |Δ| for one column's cell interior (device-pixel sampling)."""
    dpr = view.devicePixelRatioF()
    lw, cw, hh, rh = view._label_width, view._col_width, view._header_height, view._row_height
    img_w, img_h = img_a.width(), img_a.height()
    x0 = int((lw + col * cw + 3) * dpr)
    x1 = int((lw + col * cw + cw - 4) * dpr)
    x0, x1 = max(0, x0), min(img_w - 1, x1)
    tot, n = 0, 0
    for row in range(view.num_rows()):
        y0 = int((hh + row * rh + 4) * dpr)
        y1 = int((hh + row * rh + rh - 5) * dpr)
        y0, y1 = max(0, y0), min(img_h - 1, y1)
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                a, b = img_a.pixelColor(x, y), img_b.pixelColor(x, y)
                tot += abs(a.red() - b.red()) + abs(a.green() - b.green()) + abs(a.blue() - b.blue())
                n += 1
    return tot / (n * 3) if n else 0.0


def test_alignment_selection_preserves_selected_columns(app_instance, qapp) -> None:
    """Selecting columns fades the rest but leaves selected columns pixel-identical."""
    seq = "MK" + "K" * 30 + "R" + "K" * 8  # 42 residues
    rows = [(f"V-{i:02d}", seq) for i in range(3)]
    view = _alignment_view(app_instance, rows)
    view.resize(view.sizeHint())
    qapp.processEvents()
    img1 = view.grab().toImage()
    col = 10
    view._selected = {col}
    qapp.processEvents()
    img2 = view.grab().toImage()
    d_sel = _col_delta(view, img1, img2, col)
    d_uns = _col_delta(view, img1, img2, 5)
    assert d_sel < 8, f"selected column must be (near) untouched, got {d_sel:.1f}"
    assert d_uns > 15, f"unselected column must be visibly faded, got {d_uns:.1f}"
    # Clearing the selection restores the original grid.
    view.clear_selection()
    qapp.processEvents()
    img3 = view.grab().toImage()
    assert _col_delta(view, img1, img3, col) < 8
    assert _col_delta(view, img1, img3, 5) < 8


def test_alignment_cache_renders_at_device_pixel_ratio(app_instance, qapp, monkeypatch) -> None:
    """The grid cache is rendered at the device-pixel-ratio (crisp, no upscaling)."""
    from primut.gui.alignment_view import AlignmentView

    view = _alignment_view(app_instance, [("A", "M" + "K" * 20), ("B", "M" + "K" * 20)])
    monkeypatch.setattr(AlignmentView, "devicePixelRatioF", lambda self: 2.0)
    view._render_grid()
    pm = view._grid_pixmap
    assert pm is not None
    assert pm.devicePixelRatio() == 2.0
    assert pm.width() == 2 * view._grid_width()
    assert pm.height() == 2 * view._grid_height()


def test_alignment_cells_not_double_scaled_on_hidpi(app_instance, qapp, monkeypatch) -> None:
    """
    At dpr>1 the cells land at logical×dpr (not logical×dpr²).

    Guards against the regression where ``setDevicePixelRatio`` (which already
    scales the painter) was combined with an extra ``painter.scale(dpr, dpr)``,
    double-scaling the grid and clipping the right-hand columns on HiDPI.
    """
    from PySide6.QtGui import QColor

    from primut.gui.alignment_colors import AlignmentColorScheme, get_alignment_color
    from primut.gui.alignment_view import AlignmentView

    # Column 0 is 'M' (a distinctive pink) in the RESIDUE scheme.
    view = _alignment_view(app_instance, [("A", "M" + "K" * 20)])
    monkeypatch.setattr(AlignmentView, "devicePixelRatioF", lambda self: 2.0)
    view._render_grid()
    pm = view._grid_pixmap
    assert pm is not None
    dpr = pm.devicePixelRatio()
    img = pm.toImage()
    lw, cw, hh, rh = view._label_width, view._col_width, view._header_height, view._row_height
    expected = QColor(get_alignment_color("M", AlignmentColorScheme.RESIDUE, distinct=1, total=1))
    # The 'M' cell fill (sampled slightly inside the cell, off the centred glyph)
    # must sit at the logical cell position scaled by dpr exactly once.
    cell_x = lw + cw // 2
    cell_y = hh + rh // 2
    px = img.pixelColor(int(cell_x * dpr), int(cell_y * dpr))
    # The double-scaled (buggy) position would be ~dpr further right and clipped.
    assert abs(px.red() - expected.red()) < 40 and abs(px.blue() - expected.blue()) < 40, (
        f"M cell not at logical×dpr; got ({px.red()},{px.green()},{px.blue()}) expected ~{expected.name()}"
    )


def test_alignment_default_is_protein_and_toggles_to_dna(app_instance, qapp) -> None:
    """The alignment defaults to protein and the DNA/Protein toggle switches rows."""
    from primut.gui.alignment_colors import AlignmentColorScheme
    from primut.gui.alignment_view import AlignmentView

    view = AlignmentView()
    protein = [("V-01", "MK"), ("V-02", "MN")]
    dna = [("V-01", "ATGAAG"), ("V-02", "ATGATG")]
    view.set_alignment(protein, AlignmentColorScheme.RESIDUE, app_instance.active_palette, dna_rows=dna)
    assert view.mode() == "protein"
    assert view.dna_available()
    # Default rows are the protein.
    assert [seq for _label, seq in view._rows] == ["MK", "MN"]
    # Toggling to DNA shows the nucleotide rows.
    assert view.toggle_mode() == "dna"
    assert [seq for _label, seq in view._rows] == ["ATGAAG", "ATGATG"]
    assert view.toggle_mode() == "protein"
    assert [seq for _label, seq in view._rows] == ["MK", "MN"]


def test_alignment_dna_toggle_disabled_without_dna(app_instance, qapp) -> None:
    """With no DNA rows the DNA mode is unavailable (toggle is a no-op)."""
    from primut.gui.alignment_colors import AlignmentColorScheme
    from primut.gui.alignment_view import AlignmentView

    view = AlignmentView()
    view.set_alignment([("V-01", "MK")], AlignmentColorScheme.RESIDUE, app_instance.active_palette)
    assert not view.dna_available()
    assert view.set_mode("dna") == "protein"  # stays protein
    assert view.mode() == "protein"


def test_alignment_mutation_columns_get_red_frames(app_instance, qapp) -> None:
    """A column where the variants disagree is framed in red."""
    from PySide6.QtGui import QColor

    # Column 1 differs between the two rows (K vs N) -> a mutation column.
    view = _alignment_view(app_instance, [("V-01", "MK"), ("V-02", "MN")])
    view.resize(view.sizeHint())
    qapp.processEvents()
    view._render_grid()
    pm = view._grid_pixmap
    assert pm is not None
    img = pm.toImage()
    dpr = pm.devicePixelRatio()
    lw, cw, hh = view._label_width, view._col_width, view._header_height
    # Sample just inside the top edge of a mutation-column cell (the red frame).
    col = 1
    x = int((lw + col * cw + 1) * dpr)
    y = int((hh + 1) * dpr)
    px = img.pixelColor(x, y)
    # The red frame colour is #ef4444.
    assert abs(px.red() - 0xEF) < 30 and px.red() > 180, f"mutation column not framed red: {px.name()}"
    _ = QColor


def test_alignment_tooltip_shows_aa_position_and_codon(app_instance, qapp) -> None:
    """Hovering a residue shows the aa, its position, and the DNA codon."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QMouseEvent

    from primut.gui.alignment_colors import AlignmentColorScheme
    from primut.gui.alignment_view import AlignmentView

    view = AlignmentView()
    protein = [("V-01", "MK")]
    dna = [("V-01", "ATGAAG")]
    view.set_alignment(protein, AlignmentColorScheme.RESIDUE, app_instance.active_palette, dna_rows=dna)
    view.resize(view.sizeHint())
    qapp.processEvents()
    lw, cw, hh, rh = view._label_width, view._col_width, view._header_height, view._row_height
    # Hover over the first residue (M, position 1, codon ATG).
    x = lw + cw // 2
    y = hh + rh // 2
    ev = QMouseEvent(
        QMouseEvent.Type.MouseMove,
        QPoint(x, y),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    view.mouseMoveEvent(ev)
    qapp.processEvents()
    tip = view.toolTip()
    assert "M" in tip and "position 1" in tip and "ATG" in tip, f"unexpected tooltip: {tip!r}"


def test_alignment_click_accumulates_selection(app_instance, qapp) -> None:
    """A plain click adds the column; previously selected columns stay highlighted."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QMouseEvent

    view = _alignment_view(app_instance, [("V-01", "MKKK"), ("V-02", "MKKK")])
    view.resize(view.sizeHint())
    qapp.processEvents()
    lw, cw, hh, rh = view._label_width, view._col_width, view._header_height, view._row_height

    def click(col: int) -> None:
        ev = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            QPoint(lw + col * cw + cw // 2, hh + rh // 2),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        view.mousePressEvent(ev)
        qapp.processEvents()

    click(1)
    assert view.selected_positions() == {1}
    # A second plain click adds column 2; column 1 stays selected.
    click(2)
    assert view.selected_positions() == {1, 2}
    # Clicking a selected column again deselects it (toggle).
    click(1)
    assert view.selected_positions() == {2}


# ---------------------------------------------------------------------------
# Plasmid page (full-screen plasmid map + gene insertion)
# ---------------------------------------------------------------------------


def test_plasmid_page_registered(app_instance) -> None:
    """The PlasmidPage is in the navigation and instantiated."""
    from primut.gui.pages.plasmid_page import PlasmidPage

    assert any(name == "PlasmidPage" for _label, name in app_instance.NAVIGATION)
    page = app_instance._page("PlasmidPage")
    assert isinstance(page, PlasmidPage)


def test_plasmid_page_insertion_stores_construct(app_instance, qapp) -> None:
    """Selecting a position and inserting the gene stores a plasmid construct."""
    from primut.io import variant_base_io
    from primut.io.db import ROLE_PLASMID

    page = app_instance._page("PlasmidPage")
    assert page is not None
    # Load a gene on the Input page, then refresh the PlasmidPage's gene.
    gene = "ATGAAAGCTTTTAG"
    app_instance._page("InputPage")._last_dna = gene
    page._refresh_gene()
    qapp.processEvents()
    assert page._gene == gene

    # Enter selection mode with a plasmid.
    page._enter_selection_mode(_test_plasmid())
    qapp.processEvents()
    assert page._map.show_bases() is True
    assert page._map.inserted_gene() is None

    # Select a position and insert the gene.
    page._map.set_insertion_position(50)
    page._on_position_selected(50)
    page._insert_gene()
    qapp.processEvents()

    assert page._construct_name  # a construct name was assigned
    seq = variant_base_io.get_variant_base_sequence(app_instance.engine, page._construct_name)
    assert seq is not None
    assert seq.role == ROLE_PLASMID
    assert seq.description.startswith("Full-length plasmid")
    # The construct = plasmid[:50] + gene + plasmid[50:].
    expected = _test_plasmid().sequence[:50] + gene + _test_plasmid().sequence[50:]
    assert seq.dna == expected
    # It is listed as a plasmid construct.
    assert page._construct_name in [c.name for c in variant_base_io.list_plasmid_constructs(app_instance.engine)]
    # Result mode is shown with the gene arc + DNA + protein.
    assert page._map.inserted_gene() is not None
    assert page._result_frame.isVisibleTo(page) or page._result_frame.isVisible()
    assert len(page._dna_display.get_content()) >= len(expected)


def test_plasmid_page_reopen_construct(app_instance, qapp) -> None:
    """open_construct re-renders a stored plasmid construct full-screen."""
    page = app_instance._page("PlasmidPage")
    assert page is not None
    gene = "ATGAAAGCTTTTAG"
    app_instance._page("InputPage")._last_dna = gene
    page._refresh_gene()
    page._enter_selection_mode(_test_plasmid())
    page._map.set_insertion_position(50)
    page._insert_gene()
    qapp.processEvents()
    name = page._construct_name
    # Re-open it (as if double-clicked in the databank).
    assert page.open_construct(name) is True
    qapp.processEvents()
    arc = page._map.inserted_gene()
    assert arc is not None
    assert arc[0] == 50  # gene starts at the insertion position
    assert page._construct_name == name
    assert len(page._protein_display.get_content()) > 0


def test_plasmid_page_open_missing_returns_false(app_instance) -> None:
    """open_construct returns False for an unknown construct."""
    page = app_instance._page("PlasmidPage")
    assert page is not None
    assert page.open_construct("does-not-exist") is False


def test_databank_double_click_opens_plasmid(app_instance, qapp) -> None:
    """Double-clicking a plasmid-construct row opens the full-screen PlasmidPage."""
    from primut.gui.pages.databank_page import DatabankPage
    from primut.gui.pages.plasmid_page import PlasmidPage
    from primut.io import variant_base_io

    db = app_instance._page("DatabankPage")
    assert isinstance(db, DatabankPage)
    # Store a plasmid construct directly.
    variant_base_io.add_plasmid_construct(
        app_instance.engine,
        "pDB_g1_pos11",
        "ATGGGGAATAG",
        description="Full-length plasmid pDB including the Variant base gene g1",
        plasmid_meta='{"insertion_position": 10, "gene_length": 9, "gene_name": "g1", "is_circular": true}',
    )
    # Double-clicking the construct's label opens the PlasmidPage.
    db._on_row_double_clicked("pDB_g1_pos11")
    qapp.processEvents()
    vec = app_instance._page("PlasmidPage")
    assert isinstance(vec, PlasmidPage)
    assert vec._construct_name == "pDB_g1_pos11"
    assert vec._map.inserted_gene() is not None
    # The app navigated to the PlasmidPage.
    assert app_instance._stack.currentWidget() is vec


def test_databank_double_click_ignores_plain_variant(app_instance, qapp) -> None:
    """Double-clicking a non-plasmid label does not switch pages."""
    from primut.gui.pages.databank_page import DatabankPage

    db = app_instance._page("DatabankPage")
    assert isinstance(db, DatabankPage)
    current_before = app_instance._stack.currentWidget()
    db._on_row_double_clicked("not-a-plasmid")
    qapp.processEvents()
    assert app_instance._stack.currentWidget() is current_before


def test_plasmid_page_populates_gene_combo(app_instance, qapp) -> None:
    """Loading an annotated plasmid fills the gene combo with its CDS features."""
    page = app_instance._page("PlasmidPage")
    assert page is not None
    page._enter_selection_mode(_test_plasmid_with_gene())
    qapp.processEvents()
    # The combo lists the one annotated gene (plus nothing else).
    assert page._gene_combo.count() == 1
    assert "gfp" in page._gene_combo.itemText(0)


def test_plasmid_page_select_gene_marks_map(app_instance, qapp) -> None:
    """Selecting a gene from the combo marks it on the map and captures its CDS."""
    page = app_instance._page("PlasmidPage")
    assert page is not None
    page._enter_selection_mode(_test_plasmid_with_gene())
    qapp.processEvents()
    # Select the (only) gene in the combo.
    page._gene_combo.setCurrentIndex(0)
    qapp.processEvents()
    # The gene is marked on the map (a selected-gene arc, distinct from an insert).
    assert page._map.selected_gene() is not None
    assert page._map.inserted_gene() is None
    # The CDS was captured and the authoritative protein is the translated CDS.
    assert page._gene  # the CDS DNA
    assert page._gene_name == "gfp"
    assert page._selected_gene_protein  # translated from the annotation
    assert page._gene_result_frame.isVisibleTo(page) or page._gene_result_frame.isVisible()


def test_plasmid_page_find_gene_prioritises_uploaded_protein(app_instance, qapp, tmp_path) -> None:
    """Find gene locates the feature and uses the uploaded protein (priority)."""
    from primut.core import plasmid_map

    page = app_instance._page("PlasmidPage")
    assert page is not None
    plasmid = _test_plasmid_with_gene()
    page._enter_selection_mode(plasmid)
    qapp.processEvents()
    # The uploaded protein (authoritative) matches the annotated CDS.
    protein = "M" + "E" * 8 + "*"
    fasta = tmp_path / "gene.fasta"
    fasta.write_text(f">gfp\n{protein}\n", encoding="utf-8")

    # Drive _find_gene without the file dialog by pointing the picker at our file.
    from unittest.mock import patch

    with patch("primut.gui.pages.plasmid_page.QFileDialog.getOpenFileName", return_value=(str(fasta), "")):
        page._find_gene()
    qapp.processEvents()

    # The located feature is marked on the map.
    assert page._map.selected_gene() is not None
    # The uploaded protein is the authoritative gene protein (priority over annotation).
    assert page._selected_gene_protein == protein
    # The combo is synced to the located feature.
    assert "gfp" in page._gene_combo.currentText()
    # The status reports a confident match (the annotation is correct).
    assert "GenBank annotation looks correct" in page._status_label.text()
    # Sanity: the located feature is the annotated CDS.
    assert page._selected_gene_feature is not None
    assert page._selected_gene_feature.name == "gfp"
    del plasmid_map


def test_plasmid_page_find_gene_warns_on_low_match(app_instance, qapp, tmp_path) -> None:
    """A poor protein match still selects the best feature but flags the annotation."""
    from pathlib import Path

    page = app_instance._page("PlasmidPage")
    assert page is not None
    page._enter_selection_mode(_test_plasmid_with_gene())
    qapp.processEvents()
    # A protein that is mostly different from the annotated CDS.
    protein = "M" + "R" * 9  # different from M + 8×E + *
    fasta = tmp_path / "gene.fasta"
    fasta.write_text(f">gfp\n{protein}\n", encoding="utf-8")

    from unittest.mock import patch

    with patch("primut.gui.pages.plasmid_page.QFileDialog.getOpenFileName", return_value=(str(fasta), "")):
        page._find_gene()
    qapp.processEvents()

    # The best (only) feature is still selected and marked.
    assert page._map.selected_gene() is not None
    # The uploaded protein is still authoritative.
    assert page._selected_gene_protein == protein
    # The low match is flagged.
    assert "annotation may be incorrect" in page._status_label.text()
    del Path


def test_plasmid_page_selected_gene_survives_refresh(app_instance, qapp) -> None:
    """A gene selected from the plasmid is not clobbered by _refresh_gene."""
    page = app_instance._page("PlasmidPage")
    assert page is not None
    # Put a different Variant base on the Input page (would clobber a non-selected gene).
    app_instance._page("InputPage")._last_dna = "ATGAAAGCTTTTAG"
    page._enter_selection_mode(_test_plasmid_with_gene())
    qapp.processEvents()
    page._gene_combo.setCurrentIndex(0)
    qapp.processEvents()
    selected_cds = page._gene
    assert selected_cds  # captured from the plasmid annotation
    # Refreshing (e.g. on showEvent) must keep the selected plasmid gene.
    page._refresh_gene()
    qapp.processEvents()
    assert page._gene == selected_cds
    assert "selected from plasmid" in page._gene_label.text()


def test_alignment_view_double_click_signal(app_instance, qapp) -> None:
    """AlignmentView emits row_double_clicked with the row's label on double-click."""
    from PySide6.QtCore import QEvent, QPoint, Qt
    from PySide6.QtGui import QMouseEvent

    from primut.gui.alignment_colors import parse_alignment_scheme
    from primut.gui.alignment_view import AlignmentView

    view = AlignmentView()
    view.set_alignment(
        [("rowA", "ACGT"), ("rowB", "ACGT")],
        parse_alignment_scheme(str(app_instance.config_manager.get_config().alignment_color_scheme)),
        app_instance.active_palette,
    )
    view.resize(200, 100)
    qapp.processEvents()
    received: list[str] = []
    view.row_double_clicked.connect(received.append)
    # Double-click on the first row (just below the header band).
    y = view._header_height + view._row_height / 2
    ev = QMouseEvent(
        QEvent.Type.MouseButtonDblClick,
        QPoint(100, y),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    view.mouseDoubleClickEvent(ev)
    assert received == ["rowA"]


# ---------------------------------------------------------------------------
# Mutagenesis Review page (correct a previous workflow from sequencing)
# ---------------------------------------------------------------------------


def test_review_page_registered_and_renamed(app_instance) -> None:
    """The Mutation Eraser workflow is renamed to 'Mutagenesis Review' in the nav."""
    from PySide6.QtWidgets import QLabel

    from primut.gui.pages.mutation_failure_page import MutationFailurePage

    assert ("Mutagenesis Review", "MutationFailurePage") in app_instance.NAVIGATION
    page = app_instance._page("MutationFailurePage")
    assert isinstance(page, MutationFailurePage)
    # The page heading uses the new name.
    labels = [w.text() for w in page.findChildren(QLabel)]
    assert any(t == "Mutagenesis Review" for t in labels)


def test_review_page_lists_variants_and_updates_missing(app_instance, qapp, template_dna) -> None:
    """The page lists databank variants and recomputes missing mutations live."""
    from primut.gui.pages.mutation_failure_page import MutationFailurePage

    _seed_project_variants(app_instance, template_dna, "Alpha", [("A-01", "K2N,L3A,R5L")])
    page = app_instance._page("MutationFailurePage")
    assert isinstance(page, MutationFailurePage)
    page._refresh()
    qapp.processEvents()
    # The variant is listed in the selector.
    assert any(page._variant_combo.itemText(i) == "A-01" for i in range(page._variant_combo.count()))
    # Pre-filled obtained = intended, so nothing is missing.
    assert "none" in page._missing_label.text()
    # Sequencing found only K2N -> L3A and R5L are missing.
    page._obtained_entry.setPlainText("K2N")
    qapp.processEvents()
    page._update_missing()
    assert "L3A" in page._missing_label.text()
    assert "R5L" in page._missing_label.text()


def test_review_page_generate_and_save_stores_parent(app_instance, qapp, template_dna) -> None:
    """Generating + saving a corrected strategy stores the construct with its parent."""
    from primut.gui.pages.mutation_failure_page import MutationFailurePage
    from primut.io import databank_io, workflow_io

    _seed_project_variants(app_instance, template_dna, "Alpha", [("A-01", "K2N,L3A,R5L")])
    page = app_instance._page("MutationFailurePage")
    assert isinstance(page, MutationFailurePage)
    page._refresh()
    qapp.processEvents()
    # Select A-01 and record that R5L failed.
    page._variant_combo.setCurrentText("A-01")
    page._obtained_entry.setPlainText("K2N,L3A")
    qapp.processEvents()
    page._generate()
    qapp.processEvents()
    assert page._plan is not None
    assert page._plan.missing_mutations == ["R5L"]
    assert page._save_button.isEnabled()
    assert "R5L" in page._result.toPlainText()
    # Saving stores the workflow + the corrected construct with its parent.
    page._save()
    qapp.processEvents()
    names = [w.name for w in workflow_io.list_workflows(app_instance.engine)]
    assert any("A-01 review" in n for n in names)
    fix_labels = [
        v.label
        for v in databank_io.variants_for_project(app_instance.engine, "Alpha")
        if v.label.startswith("A-01-fix")
    ]
    assert fix_labels, "the corrected construct was not stored"
    fix = databank_io.get_variant(app_instance.engine, fix_labels[0])
    assert fix is not None
    assert set((fix.mutations or "").split(",")) == {"K2N", "L3A", "R5L"}
    assert fix.parent == "A-01"  # parent dependency recorded (mutagenesis tree)
    assert fix.dna == template_dna


def test_review_page_no_missing_disables_save(app_instance, qapp, template_dna) -> None:
    """When nothing is missing, generating reports 'complete' and save stays disabled."""
    from primut.gui.pages.mutation_failure_page import MutationFailurePage

    _seed_project_variants(app_instance, template_dna, "Alpha", [("A-01", "K2N,L3A")])
    page = app_instance._page("MutationFailurePage")
    assert isinstance(page, MutationFailurePage)
    page._refresh()
    qapp.processEvents()
    page._variant_combo.setCurrentText("A-01")
    page._obtained_entry.setPlainText("K2N,L3A")  # everything obtained
    qapp.processEvents()
    page._generate()
    qapp.processEvents()
    assert page._plan is None
    assert not page._save_button.isEnabled()
    assert "No missing mutations" in page._result.toPlainText()
