"""Settings page: tabbed configuration for appearance, sequence, and alignment."""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QLabel,
    QMessageBox,
    QPushButton,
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
    - **Database** — back up the SQLite database to a SQL dump, import a dump /
      database file over the current one, or clear the whole database (with a
      confirmation).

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
        self._tabs.addTab(self._build_database_tab(), "Database")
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

        flank_title = QLabel("Plasmid flank for gene insertion (bp)")
        flank_title.setStyleSheet(f"color: {palette.fg};")
        tab_layout.addWidget(flank_title)
        flank_hint = QLabel(
            "Length of the plasmid DNA used as the 5′ tail of the first and last "
            "primers when a target gene is inserted into a plasmid. 30 bp matches the default "
            "CDS flank; increase it for stronger junction anchoring."
        )
        flank_hint.setWordWrap(True)
        flank_hint.setStyleSheet(f"color: {palette.fg_secondary};")
        tab_layout.addWidget(flank_hint)
        self._flank_spin = QSpinBox()
        self._flank_spin.setRange(15, 100)
        self._flank_spin.setSingleStep(5)
        config = self._app.config_manager.get_config()
        self._flank_spin.setValue(int(config.plasmid_flank_bases))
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

    def _build_database_tab(self) -> QWidget:
        """Build the Database tab (backup, import, and clear the SQLite database)."""
        tab = QWidget()
        tab_layout = QVBoxLayout(tab)
        tab_layout.setContentsMargins(8, 8, 8, 8)
        tab_layout.setSpacing(10)
        palette = self._app.active_palette

        intro = QLabel(
            "Manage PriMut's SQLite database. Back it up to a SQL dump, import a dump "
            "or database file over the current one, or clear the whole database. "
            "Importing and clearing are irreversible for the current data."
        )
        intro.setWordWrap(True)
        intro.setStyleSheet(f"color: {palette.fg_secondary};")
        tab_layout.addWidget(intro)

        db_path = self._db_path()
        path_label = QLabel(f"Database file:\n{db_path}" if db_path else "Database file: (in-memory)")
        path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        path_label.setStyleSheet(f"color: {palette.fg_secondary};")
        tab_layout.addWidget(path_label)

        # Backup row: button + resulting-file label.
        backup_row = QGridLayout()
        backup_row.setSpacing(8)
        self._backup_button = QPushButton("Backup database…")
        self._backup_button.setToolTip("Write the whole database to a SQL dump file.")
        backup_row.addWidget(self._backup_button, 0, 0)
        self._backup_result = QLabel("")
        self._backup_result.setWordWrap(True)
        self._backup_result.setStyleSheet(f"color: {palette.fg_secondary};")
        backup_row.addWidget(self._backup_result, 0, 1)
        backup_row.setColumnStretch(1, 1)
        tab_layout.addLayout(backup_row)

        # Import row.
        self._import_button = QPushButton("Import database…")
        self._import_button.setToolTip("Replace the current database with the contents of a SQL dump or SQLite file.")
        tab_layout.addWidget(self._import_button)

        # Clear row: a red, warning-marked destructive button.
        clear_row = QGridLayout()
        clear_row.setSpacing(8)
        self._clear_button = QPushButton("⚠  Clear database")
        self._clear_button.setToolTip("Delete ALL data (variants, sequences, workflows) from the database.")
        clear_row.addWidget(self._clear_button, 0, 0)
        self._clear_result = QLabel("")
        self._clear_result.setWordWrap(True)
        self._clear_result.setStyleSheet(f"color: {palette.error};")
        clear_row.addWidget(self._clear_result, 0, 1)
        clear_row.setColumnStretch(1, 1)
        tab_layout.addLayout(clear_row)

        self._backup_button.clicked.connect(self._on_backup)
        self._import_button.clicked.connect(self._on_import)
        self._clear_button.clicked.connect(self._on_clear)
        tab_layout.addStretch(1)

        # Red destructive styling for the clear button.
        self._clear_button.setStyleSheet(
            "QPushButton { background-color: "
            f"{palette.error}; color: #ffffff; font-weight: bold; border: 1px solid {palette.error}; "
            "border-radius: 4px; padding: 6px 12px; }"
            f"QPushButton:hover {{ background-color: {self._darker(palette.error)}; }}"
            "QPushButton:pressed { background-color: #991b1b; }"
        )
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
        Persist the plasmid-flank length for gene-insertion primer design.

        :param value: the new flank length in bp.
        """
        config = self._app.config_manager.get_config()
        config.plasmid_flank_bases = int(value)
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

    # ------------------------------------------------------------------
    # Database tab helpers
    # ------------------------------------------------------------------

    def _db_path(self) -> str:
        """
        Return the absolute path of the SQLite database file the app is using.

        :return: the database file path, or ``""`` for an in-memory database.
        """
        db = self._app.engine.url.database
        return str(db) if db else ""

    @staticmethod
    def _darker(hex_color: str) -> str:
        """
        Return a darkened variant of a ``#rrggbb`` colour (for hover states).

        :param hex_color: a six-digit hexadecimal colour.
        :return: the darkened colour as a ``#rrggbb`` string.
        """
        hex_color = hex_color.lstrip("#")
        if len(hex_color) != 6:
            return hex_color
        r, g, b = (int(hex_color[i : i + 2], 16) for i in (0, 2, 4))
        r, g, b = (int(c * 0.75) for c in (r, g, b))
        return f"#{r:02x}{g:02x}{b:02x}"

    def _on_backup(self) -> None:
        """Write the whole database to a user-chosen SQL dump file."""
        db = self._db_path()
        if not db:
            QMessageBox.warning(self, "Backup", "No database file to back up (in-memory database).")
            return
        default = f"primut_backup_{datetime.now():%Y%m%d_%H%M%S}.sql"
        path, _ = QFileDialog.getSaveFileName(self, "Backup database", default, "SQL dump (*.sql);;All files (*)")
        if not path:
            return
        try:
            with sqlite3.connect(db) as source, open(path, "w", encoding="utf-8") as handle:
                for line in source.iterdump():
                    handle.write(line + "\n")
        except (sqlite3.Error, OSError) as exc:
            QMessageBox.critical(self, "Backup failed", f"Could not write the backup:\n{exc}")
            return
        self._backup_result.setText(f"Backed up to {path}")
        self._backup_result.setStyleSheet(f"color: {self._app.active_palette.success};")
        self._app.status(f"Database backed up to {path}")

    def _on_import(self) -> None:
        """Replace the current database with a chosen SQL dump or SQLite file."""
        db = self._db_path()
        if not db:
            QMessageBox.warning(self, "Import", "No database file to import into (in-memory database).")
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Import database", "", "SQL dump (*.sql);;SQLite database (*.db *.sqlite);;All files (*)"
        )
        if not path:
            return
        confirm = QMessageBox.question(
            self,
            "Import database",
            f"Replace the current database contents with {path}?\n\n"
            "All current data will be lost. This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        try:
            self._app.engine.dispose()
            with sqlite3.connect(db) as target, open(path, encoding="utf-8") as handle:
                script = handle.read()
            target.executescript(script)  # executing the chosen SQL dump is the point
        except (sqlite3.Error, OSError) as exc:
            QMessageBox.critical(self, "Import failed", f"Could not import the database:\n{exc}")
            return
        self._app.engine.dispose()
        self._backup_result.setText(f"Imported {path}")
        self._backup_result.setStyleSheet(f"color: {self._app.active_palette.success};")
        self._app.status(f"Database imported from {path}")

    def _on_clear(self) -> None:
        """
        Wipe every row from the database after a confirmation.

        The schema (tables) is preserved; only the data is removed.
        """
        db = self._db_path()
        if not db:
            QMessageBox.warning(self, "Clear database", "No database file to clear (in-memory database).")
            return
        confirm = QMessageBox.critical(
            self,
            "Clear database",
            "This will permanently delete ALL data from the PriMut database "
            "(variants, saved sequences, and workflows).\n\n"
            "Consider making a backup first.\n\nAre you sure you want to continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        try:
            self._app.engine.dispose()
            with sqlite3.connect(db) as conn:
                tables = [
                    row[0]
                    for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                    if not row[0].startswith("sqlite_")
                ]
                safe = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
                for table in tables:
                    if safe.match(table):
                        conn.execute(f'DELETE FROM "{table}"')  # noqa: S608  # table name validated above
        except (sqlite3.Error, OSError) as exc:
            QMessageBox.critical(self, "Clear failed", f"Could not clear the database:\n{exc}")
            return
        self._app.engine.dispose()
        self._clear_result.setText("Database cleared.")
        self._app.status("Database cleared.")
