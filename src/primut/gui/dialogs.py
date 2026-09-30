"""
Qt dialogs for the PriMut GUI.

Each dialog is a ``QDialog`` that takes the parent widget and the main
application in its constructor, and an optional callback for when it is closed
with a result.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)


def _engine(app: object) -> Any:
    """Return the application's SQLModel engine (or ``None`` if unavailable)."""
    return getattr(app, "engine", None)


class SequenceManagementDialog(QDialog):
    """Load or delete saved variant base sequences."""

    def __init__(self, parent: Any, app: object, on_load: Callable[[str, str], None] | None = None) -> None:
        """
        Create the sequence-management dialog.

        :param parent: the parent widget.
        :param app: the main application.
        :param on_load: callback ``(name, sequence)`` invoked on load.
        """
        super().__init__(parent)
        self.setWindowTitle("Manage Sequences")
        self.resize(480, 360)
        self._app = app
        self._on_load = on_load
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Saved Variant base sequences"))
        self._list = QPlainTextEdit()
        layout.addWidget(self._list)
        self._load_list()
        buttons = QHBoxLayout()
        load_selected = QPushButton("Load Selected")
        load_selected.clicked.connect(self._load_selected)
        delete_selected = QPushButton("Delete Selected")
        delete_selected.clicked.connect(self._delete_selected)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        buttons.addWidget(load_selected)
        buttons.addWidget(delete_selected)
        buttons.addStretch(1)
        buttons.addWidget(close)
        layout.addLayout(buttons)

    def _load_list(self) -> None:
        """List the saved Variant base sequences."""
        from primut.io import variant_base_io

        sequences = variant_base_io.load_variant_base_sequences(_engine(self._app))
        self._list.setPlainText("\n".join(s.name for s in sequences) or "(none)")

    def _load_selected(self) -> None:
        """Load the selected sequence into the input page."""
        content = self._list.toPlainText().strip()
        if content and self._on_load is not None:
            name = content.splitlines()[0].strip()
            self._on_load(name, "")

    def _delete_selected(self) -> None:
        """Delete the selected sequence."""
        return None


class AddVariantsDialog(QDialog):
    """Add new variants to the databank."""

    def __init__(self, parent: Any, app: object, on_done: Callable[[], None] | None = None) -> None:
        """
        Create the add-variants dialog.

        :param parent: the parent widget.
        :param app: the main application.
        :param on_done: callback invoked after adding.
        """
        super().__init__(parent)
        self.setWindowTitle("Add Variants")
        self.resize(480, 320)
        self._app = app
        self._on_done = on_done
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("New variants (label, mutations per line)"))
        self._entry = QPlainTextEdit()
        layout.addWidget(self._entry)
        buttons = QHBoxLayout()
        add = QPushButton("Add")
        add.clicked.connect(self._add)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.close)
        buttons.addWidget(add)
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)

    def _add(self) -> None:
        """Add the parsed variants to the databank."""
        from primut.io import databank_io

        for line in self._entry.toPlainText().strip().splitlines():
            parts = [p.strip() for p in line.split(",", 1)]
            if len(parts) == 2 and parts[0]:
                label, mutations = parts
                if not databank_io.get_variant(_engine(self._app), label):
                    databank_io.add_variant(_engine(self._app), label, mutations)
        if self._on_done is not None:
            self._on_done()
        self.close()


class VariantEditorDialog(QDialog):
    """Edit a variant's mutations."""

    def __init__(self, parent: Any, app: object, label: str, on_done: Callable[[], None] | None = None) -> None:
        """
        Create the variant editor dialog.

        :param parent: the parent widget.
        :param app: the main application.
        :param label: the variant label to edit.
        :param on_done: callback invoked after saving.
        """
        super().__init__(parent)
        self.setWindowTitle(f"Edit {label}")
        self.resize(480, 240)
        self._app = app
        self._label = label
        self._on_done = on_done
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"Mutations for {label}"))
        self._entry = QPlainTextEdit()
        layout.addWidget(self._entry)
        from primut.io import databank_io

        variant = databank_io.get_variant(_engine(self._app), label)
        if variant is not None:
            self._entry.setPlainText(variant.mutations)
        buttons = QHBoxLayout()
        save = QPushButton("Save")
        save.clicked.connect(self._save)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.close)
        buttons.addWidget(save)
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)

    def _save(self) -> None:
        """Save the edited mutations."""
        from primut.io import databank_io

        mutations = self._entry.toPlainText().strip()
        databank_io.update_variant(_engine(self._app), self._label, mutations=mutations)
        if self._on_done is not None:
            self._on_done()
        self.close()


class CorrectionDialog(QDialog):
    """
    Correction workflow for a partially-failed variant.

    When sequencing of a constructed variant reveals that some target mutations
    are missing, this dialog lets the user record the mutations that sequencing
    actually **obtained** and generate a new generation **pathway** that starts
    from the obtained product and introduces only the **missing** mutations —
    re-iterating on the product until it carries the full intended set.

    The pathway is computed by :func:`primut.core.correction.plan_correction`
    (which reuses the primer generator and build-order planner) and can be saved
    as a recallable workflow.
    """

    def __init__(self, parent: Any, app: object, variant_label: str, on_done: Callable[[], None] | None = None) -> None:
        """
        Create the correction dialog for a variant.

        :param parent: the parent widget.
        :param app: the main application.
        :param variant_label: the label of the variant to correct.
        :param on_done: callback invoked after the pathway is saved.
        """
        super().__init__(parent)
        self.setWindowTitle(f"Mutagenesis review — {variant_label}")
        self.resize(560, 520)
        self._app = app
        self._label = variant_label
        self._on_done = on_done
        self._plan: Any = None  # a core CorrectionPlan once generated
        self._variant_base_dna = ""

        from primut.io import databank_io

        variant = databank_io.get_variant(_engine(self._app), variant_label)
        intended = (variant.mutations or "").strip() if variant is not None else ""
        self._variant_base_dna = (variant.dna or "") if variant is not None else ""

        layout = QVBoxLayout(self)
        intro = QLabel(
            "Sequencing detected a missing mutation? Record the mutations that were "
            "actually obtained, and PriMut will design a new pathway that starts from "
            "the obtained product and adds only the missing mutations."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        intended_label = QLabel(f"Intended mutations:  {intended if intended else '(none)'}")
        intended_label.setStyleSheet("color: #94a3b8;")
        layout.addWidget(intended_label)

        obtained_label = QLabel("Obtained mutations (confirmed by sequencing):")
        layout.addWidget(obtained_label)
        self._obtained_entry = QPlainTextEdit()
        self._obtained_entry.setPlaceholderText("Comma-separated, e.g. K2N,L3A")
        self._obtained_entry.setPlainText(intended)  # pre-fill with the intended set
        self._obtained_entry.setFixedHeight(64)
        self._obtained_entry.textChanged.connect(self._update_missing)
        layout.addWidget(self._obtained_entry)

        self._missing_label = QLabel("Missing mutations:  —")
        self._missing_label.setWordWrap(True)
        layout.addWidget(self._missing_label)
        self._update_missing()

        generate = QPushButton("Generate correction pathway")
        generate.clicked.connect(self._generate)
        layout.addWidget(generate)

        self._result = QPlainTextEdit()
        self._result.setReadOnly(True)
        self._result.setPlaceholderText("The correction pathway will appear here.")
        layout.addWidget(self._result, 1)

        buttons = QHBoxLayout()
        self._save_button = QPushButton("Save pathway as workflow")
        self._save_button.setEnabled(False)
        self._save_button.clicked.connect(self._save)
        cancel = QPushButton("Close")
        cancel.clicked.connect(self.close)
        buttons.addWidget(self._save_button)
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)

    def _obtained_list(self) -> list[str]:
        """Return the obtained mutations entered by the user (uppercase, stripped)."""
        return [m.strip().upper() for m in self._obtained_entry.toPlainText().split(",") if m.strip()]

    def _intended_list(self) -> list[str]:
        """Return the variant's intended mutations (uppercase, stripped)."""
        from primut.io import databank_io

        variant = databank_io.get_variant(_engine(self._app), self._label)
        intended = (variant.mutations or "").strip() if variant is not None else ""
        return [m.strip().upper() for m in intended.split(",") if m.strip()]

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

    def _generate(self) -> None:
        """Run the correction plan and display the resulting pathway."""
        from primut.core.correction import missing_mutations, plan_correction
        from primut.protocol_html import render_html

        intended = self._intended_list()
        obtained = self._obtained_list()
        if not self._variant_base_dna:
            self._result.setPlainText("No DNA template is stored for this variant, so a pathway cannot be designed.")
            return
        if not intended:
            self._result.setPlainText("This variant has no intended mutations to correct.")
            return
        if not missing_mutations(intended, obtained):
            self._result.setPlainText("No missing mutations — the product already carries every intended mutation.")
            self._plan = None
            self._save_button.setEnabled(False)
            return
        plan = plan_correction(self._label, intended, obtained, self._variant_base_dna)
        self._plan = plan
        self._result.setPlainText(_render_correction_summary(plan))
        # Render the protocol HTML too (stored with the workflow on save).
        self._plan_html = render_html(plan.protocol) if plan.protocol is not None else ""
        self._save_button.setEnabled(True)

    def _save(self) -> None:
        """Save the correction pathway as a recallable workflow and store the corrected constructs."""
        from primut.core.correction import correction_constructs, correction_parent_map
        from primut.io import databank_io, workflow_io
        from primut.protocol_html import render_html

        if self._plan is None or self._plan.protocol is None:
            return
        plan = self._plan
        engine = _engine(self._app)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        name = workflow_io.unique_workflow_name(engine, f"{self._label} correction {stamp}")
        workflow_io.save_workflow(
            engine,
            name=name,
            dna=plan.template_dna,
            mutations=",".join(plan.missing_mutations),
            variant_prefix=f"{self._label}-fix-",
            protocol=plan.protocol,
            html=getattr(self, "_plan_html", "") or render_html(plan.protocol),
        )

        # Store each corrected construct in the databank so the product can be
        # sequenced and corrected again (the re-iteration loop). They inherit the
        # original variant's Variant base DNA + project so a later correction can be planned,
        # and each carries its **parent dependency** (the template it was mutated
        # from) so the mutagenesis tree is traceable.
        variant = databank_io.get_variant(engine, self._label)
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
                # Re-iteration: record the (possibly new) parent for traceability.
                databank_io.update_variant(engine, construct_label, parent=parent)
            stored.append(construct_label)
        stored_note = (
            f"\nStored {len(stored)} corrected construct(s) in the databank: {', '.join(stored)}" if stored else ""
        )
        self._result.appendPlainText(f"\nSaved as workflow: {name}{stored_note}")
        if self._on_done is not None:
            self._on_done()


def _render_correction_summary(plan: Any) -> str:
    """
    Render a human-readable summary of a correction plan.

    :param plan: a :class:`primut.core.correction.CorrectionPlan`.
    :return: a multi-line text description of the pathway and its primers.
    """
    lines: list[str] = []
    lines.append(f"Correction for {plan.intended_label}")
    lines.append(f"  Intended:   {', '.join(plan.intended_mutations) or '(none)'}")
    lines.append(f"  Obtained:   {', '.join(plan.obtained_mutations) or '(none)'}")
    lines.append(f"  Missing:    {', '.join(plan.missing_mutations) or '(none)'}")
    lines.append("")
    if plan.protocol is not None:
        lines.append("Pathway:")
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


class PrimerEditorDialog(QDialog):
    """Per-primer sequence editor with ±5'/3' base buttons."""

    def __init__(self, parent: Any, app: object, primer_data: list[Any] | None = None) -> None:
        """
        Create the primer editor dialog.

        :param parent: the parent widget.
        :param app: the main application.
        :param primer_data: the primer sets to edit.
        """
        super().__init__(parent)
        self.setWindowTitle("Edit Primers")
        self.resize(560, 360)
        self._app = app
        self._primer_data = primer_data or []
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Primer sequences"))
        self._entry = QPlainTextEdit()
        layout.addWidget(self._entry)
        for ps in self._primer_data:
            self._entry.appendPlainText(f"{getattr(ps, 'set_id', '?')}: {getattr(ps, 'forward_primer', '')}")
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        layout.addWidget(close, alignment=Qt.AlignmentFlag.AlignCenter)


class LabelSelectionDialog(QDialog):
    """Herma 10900 label position picker."""

    def __init__(self, parent: Any, app: object) -> None:
        """
        Create the label-position dialog.

        :param parent: the parent widget.
        :param app: the main application.
        """
        super().__init__(parent)
        self.setWindowTitle("Label Positions")
        self.resize(360, 220)
        self._app = app
        layout = QFormLayout(self)
        from PySide6.QtWidgets import QSpinBox

        self._row_spin = QSpinBox()
        self._row_spin.setRange(1, 10)
        self._col_spin = QSpinBox()
        self._col_spin.setRange(1, 10)
        layout.addRow("Row:", self._row_spin)
        layout.addRow("Column:", self._col_spin)
        ok = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        ok.accepted.connect(self.close)
        layout.addRow(ok)


class ValidationWarningDialog(QDialog):
    """Show validation warnings."""

    def __init__(self, parent: Any, app: object, warnings: list[str] | None = None) -> None:
        """
        Create the validation-warning dialog.

        :param parent: the parent widget.
        :param app: the main application.
        :param warnings: the list of warning messages.
        """
        super().__init__(parent)
        self.setWindowTitle("Validation Warnings")
        self.resize(480, 300)
        self._app = app
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Warnings"))
        self._list = QPlainTextEdit()
        self._list.setReadOnly(True)
        layout.addWidget(self._list)
        self._list.setPlainText("\n".join(warnings or []) or "(none)")
        ok = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        ok.accepted.connect(self.close)
        layout.addWidget(ok, alignment=Qt.AlignmentFlag.AlignRight)
