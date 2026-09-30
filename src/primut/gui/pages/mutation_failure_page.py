"""
Mutagenesis Review page (Qt).

Corrects a previously-planned mutagenesis workflow after real sequencing has
revealed that one or more target mutations were not inserted. The user selects a
previously-planned variant, records the mutations that sequencing actually
**obtained**, and the page generates a corrected mutagenesis strategy that:

- re-adjusts the original plan (only the missing mutations are introduced), and
- re-uses what is already available (existing databank constructs are treated as
  existing templates, so the build order does not redo work that already exists).

The corrected constructs are stored back in the databank **with their parent
dependency** (the template each was mutated from), so the mutagenesis tree is
traceable: how each construct was generated and where it branches.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QWidget,
)

from primut.gui.widgets import ScrollableFrame

if TYPE_CHECKING:
    from primut.gui.app import MutagenesisApp


class MutationFailurePage(ScrollableFrame):
    """Mutagenesis Review: correct a previously-planned workflow from sequencing results."""

    def __init__(self, parent: QWidget, app: MutagenesisApp) -> None:
        """
        Create the Mutagenesis Review page.

        :param parent: the parent container (unused; kept for API symmetry).
        :param app: the main application.
        """
        super().__init__(parent)
        del parent
        self._app = app
        self._plan: Any = None  # a core CorrectionPlan once generated
        self._variant_base_dna: str = ""
        self._build()
        self._refresh()

    def _build(self) -> None:
        """Build the Mutagenesis Review widgets."""
        layout = self.layout()
        palette = self._app.active_palette

        heading = QLabel("Mutagenesis Review")
        heading.setProperty("role", "heading")
        heading.setStyleSheet(f"color: {palette.fg};")
        layout.addWidget(heading, alignment=Qt.AlignmentFlag.AlignLeft)

        intro = QLabel(
            "After sequencing a constructed variant, if one or more target mutations were not "
            "inserted, record the mutations that were actually obtained. PriMut re-adjusts the "
            "original plan and re-uses what is already available to design a corrected strategy."
        )
        intro.setWordWrap(True)
        intro.setStyleSheet(f"color: {palette.fg_secondary};")
        layout.addWidget(intro, alignment=Qt.AlignmentFlag.AlignLeft)

        # Variant selector.
        select_row = QWidget()
        select_layout = QHBoxLayout(select_row)
        select_layout.setContentsMargins(0, 0, 0, 0)
        select_label = QLabel("Variant to review:")
        select_label.setStyleSheet(f"color: {palette.fg};")
        select_layout.addWidget(select_label)
        self._variant_combo = QComboBox()
        self._variant_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self._variant_combo.currentIndexChanged.connect(self._on_variant_changed)
        select_layout.addWidget(self._variant_combo, 1)
        layout.addWidget(select_row)

        # Intended mutations (read-only, from the databank).
        self._intended_label = QLabel("Intended mutations:  —")
        self._intended_label.setWordWrap(True)
        self._intended_label.setStyleSheet(f"color: {palette.fg_secondary};")
        layout.addWidget(self._intended_label, alignment=Qt.AlignmentFlag.AlignLeft)

        # Obtained mutations entry.
        obtained_caption = QLabel("Obtained mutations (confirmed by sequencing):")
        obtained_caption.setStyleSheet(f"color: {palette.fg};")
        layout.addWidget(obtained_caption, alignment=Qt.AlignmentFlag.AlignLeft)
        self._obtained_entry = QPlainTextEdit()
        self._obtained_entry.setPlaceholderText("Comma-separated, e.g. K2N,L3A")
        self._obtained_entry.setFixedHeight(64)
        self._obtained_entry.textChanged.connect(self._update_missing)
        layout.addWidget(self._obtained_entry)

        # Missing mutations summary.
        self._missing_label = QLabel("Missing mutations:  —")
        self._missing_label.setWordWrap(True)
        layout.addWidget(self._missing_label, alignment=Qt.AlignmentFlag.AlignLeft)

        # Actions.
        actions = QWidget()
        actions_layout = QHBoxLayout(actions)
        actions_layout.setContentsMargins(0, 0, 0, 0)
        generate = QPushButton("Generate corrected strategy")
        generate.clicked.connect(self._generate)
        self._save_button = QPushButton("Save corrected constructs")
        self._save_button.setEnabled(False)
        self._save_button.clicked.connect(self._save)
        actions_layout.addWidget(generate)
        actions_layout.addWidget(self._save_button)
        actions_layout.addStretch(1)
        layout.addWidget(actions)

        # Result (scrollable so long protocols fit).
        self._result = QPlainTextEdit()
        self._result.setReadOnly(True)
        self._result.setPlaceholderText("The corrected mutagenesis strategy will appear here.")
        result_scroll = QScrollArea()
        result_scroll.setWidget(self._result)
        result_scroll.setWidgetResizable(True)
        layout.addWidget(result_scroll, 1)

        self._status_label = QLabel("")
        self._status_label.setWordWrap(True)
        self._status_label.setStyleSheet(f"color: {palette.fg};")
        layout.addWidget(self._status_label, alignment=Qt.AlignmentFlag.AlignLeft)

    # ------------------------------------------------------------------
    # Data loading
    # ------------------------------------------------------------------

    def _refresh(self) -> None:
        """List databank variants in the selector (variants that have mutations)."""
        from primut.io import databank_io

        variants = [v for v in databank_io.search_variants(self._app.engine, "") if v.mutations.strip()]
        self._variant_combo.blockSignals(True)
        self._variant_combo.clear()
        for variant in sorted(variants, key=lambda v: v.label):
            self._variant_combo.addItem(variant.label)
        self._variant_combo.blockSignals(False)
        if self._variant_combo.count() == 0:
            self._intended_label.setText("Intended mutations:  (no variants with mutations in the databank)")
            self._status_label.setText("Add a variant with mutations to the databank to review it.")
            return
        # Load the first variant (signals were blocked during population).
        self._variant_combo.setCurrentIndex(0)
        self._load_variant(0)
        self.update()

    def _current_label(self) -> str:
        """Return the label of the selected variant (or ``""``)."""
        index = self._variant_combo.currentIndex()
        if index < 0:
            return ""
        return self._variant_combo.itemText(index)

    def _load_variant(self, index: int) -> None:
        """Load the selected variant's intended mutations and pre-fill the obtained entry."""
        from primut.io import databank_io

        label = self._variant_combo.itemText(index)
        variant = databank_io.get_variant(self._app.engine, label)
        if variant is None:
            return
        intended = (variant.mutations or "").strip()
        self._variant_base_dna = variant.dna or ""
        self._intended_label.setText(f"Intended mutations:  {intended if intended else '(none)'}")
        self._obtained_entry.blockSignals(True)
        self._obtained_entry.setPlainText(intended)  # pre-fill with the intended set
        self._obtained_entry.blockSignals(False)
        self._plan = None
        self._result.setPlainText("")
        self._result.setPlaceholderText("The corrected mutagenesis strategy will appear here.")
        self._update_missing()

    def _intended_list(self) -> list[str]:
        """Return the selected variant's intended mutations (uppercase, stripped)."""
        from primut.io import databank_io

        label = self._current_label()
        if not label:
            return []
        variant = databank_io.get_variant(self._app.engine, label)
        intended = (variant.mutations or "").strip() if variant is not None else ""
        return [m.strip().upper() for m in intended.split(",") if m.strip()]

    def _obtained_list(self) -> list[str]:
        """Return the obtained mutations entered by the user (uppercase, stripped)."""
        return [m.strip().upper() for m in self._obtained_entry.toPlainText().split(",") if m.strip()]

    def _update_missing(self) -> None:
        """Recompute and display the missing mutations (intended − obtained)."""
        from primut.core.correction import missing_mutations

        missing = missing_mutations(self._intended_list(), self._obtained_list())
        if missing:
            self._missing_label.setText(f"Missing mutations:  {', '.join(missing)}")
            self._missing_label.setStyleSheet("color: #f59e0b; font-weight: bold;")
        else:
            self._missing_label.setText("Missing mutations:  none — the product is complete")
            self._missing_label.setStyleSheet("color: #22c55e;")

    # ------------------------------------------------------------------
    # Generate + save
    # ------------------------------------------------------------------

    def _generate(self) -> None:
        """Run the correction plan and display the corrected strategy."""
        from primut.core.correction import missing_mutations, plan_correction

        label = self._current_label()
        if not label:
            self._result.setPlainText("Select a variant to review first.")
            return
        intended = self._intended_list()
        obtained = self._obtained_list()
        if not self._variant_base_dna:
            self._result.setPlainText("No DNA template is stored for this variant, so a strategy cannot be designed.")
            return
        if not intended:
            self._result.setPlainText("This variant has no intended mutations to correct.")
            return
        if not missing_mutations(intended, obtained):
            self._result.setPlainText("No missing mutations — the product already carries every intended mutation.")
            self._plan = None
            self._save_button_enabled(False)
            self._status_label.setText("Nothing to correct: the obtained product matches the intended target.")
            return
        plan = plan_correction(label, intended, obtained, self._variant_base_dna)
        self._plan = plan
        self._result.setPlainText(_render_review_summary(plan))
        self._save_button_enabled(True)
        self._status_label.setText(f"Corrected strategy generated for {label}.")

    def _save_button_enabled(self, enabled: bool) -> None:
        """Enable/disable the save button."""
        self._save_button.setEnabled(enabled)

    def _on_variant_changed(self, index: int) -> None:
        """Load the variant for the newly selected combo index."""
        self._load_variant(index)

    def _save(self) -> None:
        """Save the corrected constructs in the databank with their parent dependency."""
        from primut.core.correction import correction_constructs, correction_parent_map
        from primut.io import databank_io, workflow_io
        from primut.protocol_html import render_html

        if self._plan is None or self._plan.protocol is None:
            return
        plan = self._plan
        label = self._current_label()
        engine = self._app.engine
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        name = workflow_io.unique_workflow_name(engine, f"{label} review {stamp}")
        workflow_io.save_workflow(
            engine,
            name=name,
            dna=plan.template_dna,
            mutations=",".join(plan.missing_mutations),
            variant_prefix=f"{label}-fix-",
            protocol=plan.protocol,
            html=render_html(plan.protocol),
        )

        variant = databank_io.get_variant(engine, label)
        project = variant.project if variant is not None else None
        variant_base_label = variant.variant_base_label if variant is not None else None
        parent_map = correction_parent_map(plan)
        stored: list[str] = []
        for construct_label, mutations in correction_constructs(plan):
            parent = parent_map.get(construct_label)
            if databank_io.get_variant(engine, construct_label) is None:
                databank_io.add_variant(
                    engine,
                    construct_label,
                    ",".join(mutations),
                    dna=self._variant_base_dna or None,
                    variant_base_label=variant_base_label,
                    project=project,
                    parent=parent,
                )
            elif parent is not None:
                databank_io.update_variant(engine, construct_label, parent=parent)
            stored.append(construct_label)
        stored_note = (
            f"\nStored {len(stored)} corrected construct(s) in the databank: {', '.join(stored)}" if stored else ""
        )
        self._result.appendPlainText(f"\nSaved as workflow: {name}{stored_note}")
        self._status_label.setText(
            f"Corrected strategy for {label} saved. Parent dependencies recorded for traceability."
        )


def _render_review_summary(plan: Any) -> str:
    """
    Render a human-readable summary of a corrected mutagenesis strategy.

    :param plan: a :class:`primut.core.correction.CorrectionPlan`.
    :return: a multi-line text description of the re-adjusted plan and primers.
    """
    lines: list[str] = []
    lines.append(f"Mutagenesis review for {plan.intended_label}")
    lines.append(f"  Intended:   {', '.join(plan.intended_mutations) or '(none)'}")
    lines.append(f"  Obtained:   {', '.join(plan.obtained_mutations) or '(none)'}")
    lines.append(f"  Missing:    {', '.join(plan.missing_mutations) or '(none)'}")
    lines.append("")
    if plan.protocol is not None:
        lines.append("Re-adjusted pathway (re-using existing constructs where available):")
        for round_ in plan.protocol.rounds:
            for step in round_.steps:
                added = ", ".join(step.mutations_added)
                lines.append(f"  {step.parent_variant}  ->  {step.new_variant}   (+{added})")
        lines.append("")
    lines.append(
        f"Primers for the missing mutations (designed against the obtained product, {len(plan.template_dna)} bp):"
    )
    for ps in plan.primer_sets:
        lines.append(f"  [{ps.set_id}]  covers {', '.join(ps.mutations)}")
        lines.append(f"    F  {ps.forward_primer}   (Tm {ps.forward_tm:.1f})")
        lines.append(f"    R  {ps.reverse_primer}   (Tm {ps.reverse_tm:.1f})")
    return "\n".join(lines)
