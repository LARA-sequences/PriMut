"""Tests for the correction workflow (partially-failed mutagenesis re-iteration)."""

from __future__ import annotations

from primut.core.correction import (
    CorrectionPlan,
    correction_constructs,
    correction_parent_map,
    missing_mutations,
    plan_correction,
)
from primut.core.mutation import apply_mutations, parse_mutation


def test_missing_mutations_set_difference() -> None:
    """Missing = intended - obtained, sorted by position."""
    assert missing_mutations(["K2N", "L3A", "R5L"], ["K2N"]) == ["L3A", "R5L"]
    # Order of input does not matter; result is position-sorted.
    assert missing_mutations(["R5L", "K2N", "L3A"], ["L3A"]) == ["K2N", "R5L"]


def test_missing_mutations_none_when_all_obtained() -> None:
    """If every intended mutation is obtained, nothing is missing."""
    assert missing_mutations(["K2N", "L3A"], ["K2N", "L3A"]) == []
    assert missing_mutations("K2N,L3A", "K2N,L3A") == []


def test_missing_mutations_accepts_comma_strings() -> None:
    """Both arguments may be comma-joined strings (as stored in the databank)."""
    assert missing_mutations("K2N,L3A,R5L", "K2N,L3A") == ["R5L"]


def test_no_correction_when_all_mutations_obtained(template_dna: str) -> None:
    """A fully-succeeded product needs no correction pathway."""
    plan = plan_correction("V-01", ["K2N", "L3A"], ["K2N", "L3A"], template_dna)
    assert isinstance(plan, CorrectionPlan)
    assert plan.needs_correction is False
    assert plan.missing_mutations == []
    assert plan.primer_sets == []
    assert plan.protocol is None
    assert plan.intended_mutations == ["K2N", "L3A"]
    assert plan.obtained_mutations == ["K2N", "L3A"]


def test_correction_detects_missing_and_designs_primers(template_dna: str) -> None:
    """A missing mutation triggers a correction with primers for it only."""
    plan = plan_correction("V-01", ["K2N", "L3A", "R5L"], ["K2N", "L3A"], template_dna)
    assert plan.needs_correction is True
    assert plan.missing_mutations == ["R5L"]
    # The template is the obtained product: Variant base with K2N + L3A applied.
    obtained_template = apply_mutations(
        template_dna, [parse_mutation("K2N"), parse_mutation("L3A")], flank_size_codons=10
    )
    assert plan.template_dna == obtained_template
    # Primers are designed for the single missing mutation.
    assert len(plan.primer_sets) >= 1
    flat = {m for ps in plan.primer_sets for m in ps.mutations}
    assert flat == {"R5L"}
    # The correction protocol exists and leads from the obtained to the intended.
    assert plan.protocol is not None
    assert any("R5L" in m for v in plan.protocol.final_variants for m in v.mutations)


def test_correction_protocol_starts_from_obtained(template_dna: str) -> None:
    """The correction pathway starts from the obtained product and adds the missing mutation."""
    plan = plan_correction("V-01", ["K2N", "L3A", "R5L"], ["K2N", "L3A"], template_dna)
    assert plan.protocol is not None
    # The obtained product (label "V-01") is the parent of the correction step.
    parents = {s.parent_variant for r in plan.protocol.rounds for s in r.steps}
    assert "V-01" in parents
    # At least one step adds the missing mutation.
    all_added = [m for r in plan.protocol.rounds for s in r.steps for m in s.mutations_added]
    assert "R5L" in all_added
    # The final construct carries the full intended set.
    final_muts = {m for v in plan.protocol.final_variants for m in v.mutations}
    assert final_muts == {"K2N", "L3A", "R5L"}


def test_correction_with_no_obtained_mutations(template_dna: str) -> None:
    """If sequencing found nothing, the correction re-builds the whole target."""
    plan = plan_correction("V-01", ["K2N", "L3A"], [], template_dna)
    assert plan.needs_correction is True
    assert plan.missing_mutations == ["K2N", "L3A"]
    # With no obtained mutations the template is the Variant base itself.
    assert plan.template_dna == template_dna
    assert plan.protocol is not None


def test_correction_multiple_missing(template_dna: str) -> None:
    """Several missing mutations are all captured and ordered by position."""
    plan = plan_correction("V-01", ["K2N", "L3A", "R5L", "V6F"], ["L3A"], template_dna)
    assert plan.needs_correction is True
    assert plan.missing_mutations == ["K2N", "R5L", "V6F"]
    flat = {m for ps in plan.primer_sets for m in ps.mutations}
    assert flat == {"K2N", "R5L", "V6F"}


def test_correction_constructs_are_the_new_products(template_dna: str) -> None:
    """correction_constructs returns the corrected products (not the base template)."""
    plan = plan_correction("V-01", ["K2N", "L3A", "R5L"], ["K2N", "L3A"], template_dna)
    constructs = correction_constructs(plan)
    labels = [label for label, _muts in constructs]
    # The corrected product is returned; the obtained base ("V-01") is not.
    assert labels
    assert "V-01" not in labels
    # Each construct carries the full intended set (the correction target).
    for _label, muts in constructs:
        assert set(muts) == {"K2N", "L3A", "R5L"}


def test_correction_constructs_empty_without_protocol() -> None:
    """A no-correction plan (no protocol) yields no constructs to store."""
    plan = plan_correction("V-01", ["K2N"], ["K2N"], "ATGAAATAG")
    assert correction_constructs(plan) == []


def test_correction_parent_map_records_tree(template_dna: str) -> None:
    """correction_parent_map maps each new construct to the parent it came from."""
    plan = plan_correction("V-01", ["K2N", "L3A", "R5L"], ["K2N", "L3A"], template_dna)
    parent_map = correction_parent_map(plan)
    assert parent_map  # non-empty when a correction is needed
    # Every parent is a known existing label: the obtained product "V-01" or an
    # earlier correction step (a key in the map).
    existing = {"V-01"} | set(parent_map)
    for _construct, parent in parent_map.items():
        assert parent in existing, f"parent {parent!r} not a known template"
    # The root of the tree is the obtained product (V-01) — at least one construct
    # is generated directly from it.
    assert "V-01" in parent_map.values()


def test_correction_parent_map_empty_without_protocol() -> None:
    """A no-correction plan has no parent dependencies to record."""
    plan = plan_correction("V-01", ["K2N"], ["K2N"], "ATGAAATAG")
    assert correction_parent_map(plan) == {}
