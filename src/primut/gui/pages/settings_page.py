"""Settings page: tabbed configuration for appearance, sequence, and alignment."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QLabel,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from primut.gui.theme import (
    ColorScheme,
    colorblind_safe,
    get_all_schemes,
    get_palette,
    scheme_display_name,
    validate_palette,
)
from primut.gui.widgets import ScrollableFrame

if TYPE_CHECKING:
    from primut.gui.app import MutagenesisApp


class SettingsPage(ScrollableFrame):
    """
    Settings page, organised into meaningful tabs.

    - **Appearance** — the application colour scheme, with a validated palette preview.
    - **Sequence** — the per-residue colour scheme for the sequence view and the
      DNA→protein translation (genetic-code) table.
    - **Alignment** — the colour scheme used by the variant alignment view.

    Colourblind-safe schemes are flagged and validated.
    """

    def __init__(self, parent: QWidget, app: MutagenesisApp) -> None:
        """
        Create the settings page.

        :param parent: the parent container (unused; kept for API symmetry).
        :param app: the main application.
        """
        super().__init__(parent)
        del parent
        self._app = app
        self._build()

    def _build(self) -> None:
        """Build the tabbed settings widgets."""
        from PySide6.QtWidgets import QTabWidget

        layout = self.layout()
        palette = self._app.active_palette

        title = QLabel("Settings")
        title.setProperty("role", "heading")
        title.setStyleSheet(f"color: {palette.fg};")
        layout.addWidget(title, alignment=Qt.AlignmentFlag.AlignLeft)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_appearance_tab(), "Appearance")
        self._tabs.addTab(self._build_sequence_tab(), "Sequence")
        self._tabs.addTab(self._build_alignment_tab(), "Alignment")
        layout.addWidget(self._tabs)
        layout.addStretch(1)

    # ------------------------------------------------------------------
    # Tabs
    # ------------------------------------------------------------------

    def _build_appearance_tab(self) -> QWidget:
        """Build the Appearance tab (colour scheme + palette preview)."""
        tab = QWidget()
        tab_layout = QVBoxLayout(tab)
        tab_layout.setContentsMargins(8, 8, 8, 8)
        palette = self._app.active_palette

        scheme_label = QLabel("Colour scheme")
        scheme_label.setStyleSheet(f"color: {palette.fg};")
        tab_layout.addWidget(scheme_label)

        self._scheme_combo = QComboBox()
        for scheme in get_all_schemes():
            suffix = "  (colourblind-safe)" if colorblind_safe(scheme) else ""
            self._scheme_combo.addItem(scheme_display_name(scheme) + suffix, scheme.value)
        current_index = self._scheme_combo.findData(self._app.color_scheme.value)
        self._scheme_combo.setCurrentIndex(current_index if current_index >= 0 else 0)
        self._scheme_combo.currentIndexChanged.connect(self._on_scheme_changed)
        tab_layout.addWidget(self._scheme_combo)

        self._validation_label = QLabel("")
        self._validation_label.setWordWrap(True)
        self._validation_label.setStyleSheet(f"color: {palette.fg};")
        tab_layout.addWidget(self._validation_label)

        # Palette preview: swatches with their role labels (not colour alone).
        preview_row = QWidget()
        preview_layout = QGridLayout(preview_row)
        preview_layout.setContentsMargins(0, 8, 0, 0)
        roles = [
            ("Accent", "accent"),
            ("Success", "success"),
            ("Warning", "warning"),
            ("Error", "error"),
            ("Modified", "modified"),
            ("Repair", "repair"),
        ]
        from primut.gui.theme import scale_factor

        s = scale_factor()
        for i, (role_name, attr) in enumerate(roles):
            swatch = QFrame()
            color = getattr(get_palette(self._app.color_scheme), attr)
            swatch.setFixedHeight(round(28 * s))
            swatch_style = f"QFrame {{ background: {color}; border: 1px solid {palette.border}; border-radius: 4px; }}"
            swatch.setStyleSheet(swatch_style)
            preview_layout.addWidget(swatch, 0, i)
            role_label = QLabel(role_name)
            role_label.setStyleSheet(f"color: {palette.fg_secondary}; font-size: {max(9, round(10 * s))}px;")
            role_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            preview_layout.addWidget(role_label, 1, i)
        tab_layout.addWidget(preview_row)
        tab_layout.addStretch(1)
        return tab

    def _build_sequence_tab(self) -> QWidget:
        """Build the Sequence tab (residue colours + translation table)."""
        tab = QWidget()
        tab_layout = QVBoxLayout(tab)
        tab_layout.setContentsMargins(8, 8, 8, 8)
        palette = self._app.active_palette

        residue_title = QLabel("Sequence residue colours")
        residue_title.setStyleSheet(f"color: {palette.fg};")
        tab_layout.addWidget(residue_title)
        residue_hint = QLabel(
            "Colours each amino acid / base in the sequence view. Colourblind-safe "
            "schemes keep residues distinguishable under CVD simulation; every box also "
            "shows its one-letter code, so no information relies on colour alone."
        )
        residue_hint.setWordWrap(True)
        residue_hint.setStyleSheet(f"color: {palette.fg_secondary};")
        tab_layout.addWidget(residue_hint)

        from primut.gui.residue_colors import (
            all_residue_schemes,
            residue_scheme_display_name,
            residue_scheme_is_cvd_safe,
        )

        self._residue_combo = QComboBox()
        for residue_scheme in all_residue_schemes():
            suffix = "  (colourblind-safe)" if residue_scheme_is_cvd_safe(residue_scheme) else ""
            self._residue_combo.addItem(residue_scheme_display_name(residue_scheme) + suffix, residue_scheme.value)
        config = self._app.config_manager.get_config()
        residue_index = self._residue_combo.findData(config.residue_color_scheme)
        self._residue_combo.setCurrentIndex(residue_index if residue_index >= 0 else 0)
        self._residue_combo.currentIndexChanged.connect(self._on_residue_scheme_changed)
        tab_layout.addWidget(self._residue_combo)

        table_title = QLabel("DNA → protein translation table")
        table_title.setStyleSheet(f"color: {palette.fg};")
        tab_layout.addWidget(table_title)
        table_hint = QLabel(
            "Used when a DNA/RNA sequence is uploaded, pasted, or fetched and is automatically converted to protein."
        )
        table_hint.setWordWrap(True)
        table_hint.setStyleSheet(f"color: {palette.fg_secondary};")
        tab_layout.addWidget(table_hint)

        from primut.core.sequence import GENETIC_CODE_TABLES

        self._table_combo = QComboBox()
        for label, table_no in GENETIC_CODE_TABLES.items():
            self._table_combo.addItem(label, table_no)
        config = self._app.config_manager.get_config()
        table_index = self._table_combo.findData(int(config.translation_table))
        self._table_combo.setCurrentIndex(table_index if table_index >= 0 else 0)
        self._table_combo.currentIndexChanged.connect(self._on_table_changed)
        tab_layout.addWidget(self._table_combo)

        flank_title = QLabel("Vector flank for gene insertion (bp)")
        flank_title.setStyleSheet(f"color: {palette.fg};")
        tab_layout.addWidget(flank_title)
        flank_hint = QLabel(
            "Length of the vector (plasmid) DNA used as the 5′ tail of the first and last "
            "primers when a target gene is inserted into a vector. 30 bp matches the default "
            "CDS flank; increase it for stronger junction anchoring."
        )
        flank_hint.setWordWrap(True)
        flank_hint.setStyleSheet(f"color: {palette.fg_secondary};")
        tab_layout.addWidget(flank_hint)
        self._flank_spin = QSpinBox()
        self._flank_spin.setRange(15, 100)
        self._flank_spin.setSingleStep(5)
        config = self._app.config_manager.get_config()
        self._flank_spin.setValue(int(config.vector_flank_bases))
        self._flank_spin.valueChanged.connect(self._on_flank_changed)
        tab_layout.addWidget(self._flank_spin)
        tab_layout.addStretch(1)
        return tab

    def _build_alignment_tab(self) -> QWidget:
        """Build the Alignment tab (variant alignment colour scheme)."""
        tab = QWidget()
        tab_layout = QVBoxLayout(tab)
        tab_layout.setContentsMargins(8, 8, 8, 8)
        palette = self._app.active_palette

        align_title = QLabel("Variant alignment colours")
        align_title.setStyleSheet(f"color: {palette.fg};")
        tab_layout.addWidget(align_title)
        align_hint = QLabel(
            "Colours each cell of the variant alignment shown on the Variant Databank "
            "page. “Conservation” colours a column by how variable it is across the "
            "aligned variants; the other schemes colour each residue. The one-letter "
            "code is always shown, so no information relies on colour alone."
        )
        align_hint.setWordWrap(True)
        align_hint.setStyleSheet(f"color: {palette.fg_secondary};")
        tab_layout.addWidget(align_hint)

        from primut.gui.alignment_colors import (
            alignment_scheme_display_name,
            alignment_scheme_is_cvd_safe,
            all_alignment_schemes,
        )

        self._alignment_combo = QComboBox()
        for scheme in all_alignment_schemes():
            suffix = "  (colourblind-safe)" if alignment_scheme_is_cvd_safe(scheme) else ""
            self._alignment_combo.addItem(alignment_scheme_display_name(scheme) + suffix, scheme.value)
        config = self._app.config_manager.get_config()
        index = self._alignment_combo.findData(config.alignment_color_scheme)
        self._alignment_combo.setCurrentIndex(index if index >= 0 else 0)
        self._alignment_combo.currentIndexChanged.connect(self._on_alignment_scheme_changed)
        tab_layout.addWidget(self._alignment_combo)
        tab_layout.addStretch(1)
        return tab

    # ------------------------------------------------------------------
    # Handlers
    # ------------------------------------------------------------------

    def _on_scheme_changed(self, index: int) -> None:
        """
        Respond to a scheme selection.

        :param index: the combo-box index.
        """
        value = self._scheme_combo.itemData(index)
        scheme = ColorScheme(value)
        self._app.apply_color_scheme(scheme)
        issues = validate_palette(get_palette(scheme))
        if colorblind_safe(scheme):
            if issues:
                text = "Colourblind-safe palette. Issues: " + "; ".join(issues)
            else:
                text = "Colourblind-safe palette. Validated: colours remain distinguishable."
            self._validation_label.setText(text)
        else:
            self._validation_label.setText("General-purpose palette.")

    def _on_table_changed(self, index: int) -> None:
        """
        Persist the selected genetic-code table to the configuration.

        :param index: the combo-box index.
        """
        table_no = int(self._table_combo.itemData(index))
        config = self._app.config_manager.get_config()
        config.translation_table = table_no
        self._app.config_manager.save_config(config)

    def _on_flank_changed(self, value: int) -> None:
        """
        Persist the vector-flank length for gene-insertion primer design.

        :param value: the new flank length in bp.
        """
        config = self._app.config_manager.get_config()
        config.vector_flank_bases = int(value)
        self._app.config_manager.save_config(config)

    def _on_residue_scheme_changed(self, index: int) -> None:
        """
        Persist the selected residue colour scheme to the configuration.

        :param index: the combo-box index.
        """
        value = self._residue_combo.itemData(index)
        config = self._app.config_manager.get_config()
        config.residue_color_scheme = str(value)
        self._app.config_manager.save_config(config)
        # Live-update any open sequence view.
        from primut.gui.pages.input_page import InputPage

        input_page = self._app._page("InputPage")
        if isinstance(input_page, InputPage):
            input_page._sequence_view.set_scheme(str(value))

    def _on_alignment_scheme_changed(self, index: int) -> None:
        """
        Persist the selected alignment colour scheme and apply it live.

        :param index: the combo-box index.
        """
        value = self._alignment_combo.itemData(index)
        config = self._app.config_manager.get_config()
        config.alignment_color_scheme = str(value)
        self._app.config_manager.save_config(config)
        self._app.apply_alignment_scheme(str(value))
