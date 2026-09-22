"""Tests for building variant protein sequences from a WT template + mutations."""

from __future__ import annotations

from primut.core.variant_sequence import FLANK_SIZE_BASES, apply_mutations_to_protein, variant_protein, wt_protein


def test_wt_protein_length(template_dna: str) -> None:
    """The WT protein length equals the number of codons in the template."""
    protein = wt_protein(template_dna)
    assert len(protein) == len(template_dna) // 3


def test_wt_protein_starts_with_flank_then_methionine(template_dna: str) -> None:
    """The CDS start (Methionine) sits at the flank offset in the full protein."""
    protein = wt_protein(template_dna)
    flank_codons = FLANK_SIZE_BASES // 3
    assert protein[flank_codons] == "M"


def test_apply_mutations_changes_single_residue(template_dna: str) -> None:
    """A single mutation changes exactly the targeted coding position."""
    protein = wt_protein(template_dna)
    flank_codons = FLANK_SIZE_BASES // 3
    # Coding position 2 is the second CDS codon (AAG -> K).
    assert protein[flank_codons + 1] == "K"
    mutated = apply_mutations_to_protein(protein, "K2N")
    assert mutated[flank_codons + 1] == "N"
    # Everything else is unchanged.
    assert mutated.count("N") == protein.count("N") + 1
    assert len(mutated) == len(protein)


def test_apply_mutations_multiple(template_dna: str) -> None:
    """Multiple comma-separated mutations all apply."""
    protein = wt_protein(template_dna)
    flank_codons = FLANK_SIZE_BASES // 3
    mutated = apply_mutations_to_protein(protein, "K2N,L3A")
    assert mutated[flank_codons + 1] == "N"  # K2N
    assert mutated[flank_codons + 2] == "A"  # L3A


def test_apply_mutations_ignores_out_of_range(template_dna: str) -> None:
    """A mutation beyond the protein is ignored (sequence unchanged)."""
    protein = wt_protein(template_dna)
    mutated = apply_mutations_to_protein(protein, "K999N")
    assert mutated == protein


def test_apply_mutations_ignores_invalid(template_dna: str) -> None:
    """Unparseable mutations are ignored without raising."""
    protein = wt_protein(template_dna)
    mutated = apply_mutations_to_protein(protein, "garbage,K2N")
    flank_codons = FLANK_SIZE_BASES // 3
    assert mutated[flank_codons + 1] == "N"


def test_variant_protein_roundtrip(template_dna: str) -> None:
    """variant_protein(dna, "") equals the WT protein (no mutations)."""
    assert variant_protein(template_dna, "") == wt_protein(template_dna)


def test_variant_protein_with_mutation(template_dna: str) -> None:
    """variant_protein applies the mutations on top of the WT translation."""
    flank_codons = FLANK_SIZE_BASES // 3
    variant = variant_protein(template_dna, "K2N")
    assert variant[flank_codons + 1] == "N"
    assert len(variant) == len(wt_protein(template_dna))
