"""Tests for gene-insertion primer design (plasmid flanks for first/last primers)."""

from __future__ import annotations

from primut.core.primer_design import PrimerGenerator


def _gene_and_flanks() -> tuple[str, str, str]:
    """Return a 60 bp gene CDS and 30 bp plasmid flanks (all DNA)."""
    gene = "ATG" + "GAA" * 18 + "TAA"  # M + 18 E + stop = 60 bp
    upstream = "A" * 30
    downstream = "T" * 30
    return gene, upstream, downstream


def test_insertion_no_mutations_returns_junction_pair() -> None:
    """Without mutations, a single junction primer pair is returned."""
    gene, upstream, downstream = _gene_and_flanks()
    gen = PrimerGenerator()
    sets = gen.generate_insertion_primers(gene, upstream, downstream)
    assert len(sets) == 1
    ps = sets[0]
    # Forward = upstream plasmid tail + gene start (5'->3' on the top strand).
    assert ps.forward_primer.startswith(upstream)
    assert ps.forward_primer.endswith(gene[:15])
    # Reverse = RC(downstream plasmid tail + gene end).
    from primut.core.sequence import reverse_complement

    assert ps.reverse_primer == reverse_complement(downstream + gene[-15:])
    # The primers carry real plasmid DNA (the flanks are A's and T's).
    assert "A" * 10 in ps.forward_primer
    assert "A" * 10 in ps.reverse_primer  # RC of T's is A's


def test_insertion_with_mutations_extends_into_plasmid() -> None:
    """With mutations near the gene ends, the junction primers use the plasmid flanks."""
    gene, upstream, downstream = _gene_and_flanks()
    gen = PrimerGenerator()
    # Mutations at codon 2 (near the start) and codon 19 (near the end) form two
    # separate groups; the upstream group's reverse primer reaches the upstream
    # plasmid flank and the downstream group's forward primer reaches the
    # downstream plasmid flank.
    sets = gen.generate_insertion_primers(gene, upstream, downstream, mutations=["E2K", "E19K"])
    assert len(sets) >= 2
    first = sets[0]  # upstream-most group (codon 2)
    last = sets[-1]  # downstream-most group (codon 19)
    # The upstream group's reverse primer is the RC of the A-rich upstream flank
    # (so it carries T's).
    assert "T" * 8 in first.reverse_primer
    # The downstream group's forward primer extends into the T-rich downstream flank.
    assert "T" * 8 in last.forward_primer
    # All primers are non-empty DNA.
    for ps in sets:
        assert set(ps.forward_primer) <= set("ACGT")
        assert set(ps.reverse_primer) <= set("ACGT")


def test_insertion_requires_gene() -> None:
    """An empty gene raises ValueError."""
    gen = PrimerGenerator()
    try:
        gen.generate_insertion_primers("", "A" * 30, "T" * 30)
    except ValueError:
        return
    raise AssertionError("expected ValueError for an empty gene")


def test_insertion_dna_only_no_protein_input() -> None:
    """The generator accepts only DNA strings (no amino-acid input path)."""
    gene, upstream, downstream = _gene_and_flanks()
    gen = PrimerGenerator()
    sets = gen.generate_insertion_primers(gene, upstream, downstream)
    ps = sets[0]
    # Everything reported is nucleotide-based.
    assert set(ps.forward_primer) <= set("ACGT")
    assert set(ps.reverse_primer) <= set("ACGT")
    assert set(ps.overlap_sequence) <= set("ACGT")
