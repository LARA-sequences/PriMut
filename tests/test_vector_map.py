"""Tests for the vector/plasmid map model and flanking-DNA extraction."""

from __future__ import annotations

from pathlib import Path

import pytest

from primut.core import vector_map as vm


@pytest.fixture
def genbank_file(tmp_path: Path) -> Path:
    """Write a valid circular GenBank plasmid (generated via Biopython)."""
    from Bio import SeqIO
    from Bio.Seq import Seq
    from Bio.SeqFeature import FeatureLocation, SeqFeature
    from Bio.SeqRecord import SeqRecord

    # A 600 bp sequence (long enough to contain the features below).
    seq = (
        "AAGCTTGAATTCGAGCTCGAGCTCGAGCCCGGGTACCGATGGCTCGAGTACGGTACCCGATCGATGAT"
        "AATCGAGCTCGAGCCCGGGTACCGATGGCTCGAGTACGGTACCCGATCGATGATAATCGAGCTCGAGC"
        "CCGGGTACCGATGGCTCGAGTACGGTACCCGATCGATGAATCGAGCTCGAGCCCGGGTACCGATGGC"
        "TCGAGTACGGTACCCGATCGATGAATCGAGCTCGAGCCCGGGTACCGATGGCTCGAGTACGGTACCC"
        "GATGGCTCGAGTACGGTACCCGATCGATGAATCGAGCTCGAGCCCGGGTACCGATGGCTCGAGTACG"
        "GTACCCGATCGATGAATCGAGCTCGAGCCCGGGTACCGATGGCTCGAGTACGGTACCCGATCGATGA"
        "ATCGAGCTCGAGCCCGGGTACCGATGGCTCGAGTACGGTACCCGATCGATGAATCGAGCTCGAGCCC"
    ).upper()[:600]
    record = SeqRecord(Seq(seq), id="TESTVEC", name="TESTVEC")
    record.annotations["molecule_type"] = "DNA"
    record.annotations["topology"] = "circular"
    record.features.append(SeqFeature(FeatureLocation(99, 299), type="gene", qualifiers={"gene": ["lacZ"]}))
    record.features.append(
        SeqFeature(
            FeatureLocation(399, 499),
            type="CDS",
            qualifiers={"gene": ["ampR"], "product": ["beta-lactamase"]},
        )
    )
    path = tmp_path / "testvec.gb"
    with open(path, "w") as handle:
        SeqIO.write(record, handle, "genbank")
    return path


def test_parse_genbank_reads_sequence_and_features(genbank_file: Path) -> None:
    """A GenBank file yields the circular sequence and its features."""
    p = vm.parse_plasmid(genbank_file)
    assert p.is_circular
    assert p.length > 0
    assert set(p.sequence) <= set("ACGT")
    types = {f.feature_type for f in p.features}
    assert "gene" in types
    # The lacZ gene is on 100..300 (1-based) → 0-based 99..299.
    genes = [f for f in p.features if f.name == "lacZ"]
    assert genes and genes[0].start == 99 and genes[0].end == 299


def test_parse_fasta_has_no_features(tmp_path: Path) -> None:
    """A FASTA file provides the sequence but no features."""
    path = tmp_path / "v.fasta"
    path.write_text(">myvector\nATGCATGCATGCATGCATGC\n", encoding="utf-8")
    p = vm.parse_plasmid(path)
    assert p.sequence == "ATGCATGCATGCATGCATGC"
    assert p.features == []


def test_parse_rejects_empty_file(tmp_path: Path) -> None:
    """An empty file raises ValueError."""
    path = tmp_path / "empty.gb"
    path.write_text("", encoding="utf-8")
    with pytest.raises(ValueError):
        vm.parse_plasmid(path)


def test_flanking_linear() -> None:
    """Linear flanking does not wrap around."""
    p = vm.Plasmid(name="lin", sequence="ACGTACGTACGT", is_circular=False)
    # Insert at 0-based position 5; upstream = the 3 bp before it (idx 2,3,4).
    up, down = vm.flanking_sequence(p, insertion_position=5, upstream=3, downstream=3)
    assert up == "GTA"  # seq[2:5]
    assert down == "CGT"  # seq[5:8]


def test_flanking_circular_wraps() -> None:
    """Circular flanking wraps around the origin (non-periodic sequence)."""
    seq = "ATGCATGCAAAA"  # 12 bp, A(0)T(1)G(2)C(3)A(4)T(5)G(6)C(7)A(8)A(9)A(10)A(11)
    p = vm.Plasmid(name="circ", sequence=seq, is_circular=True)
    # Insert at 0-based position 3: upstream = idx 0,1,2; downstream = idx 3,4,5.
    up, down = vm.flanking_sequence(p, insertion_position=3, upstream=3, downstream=3)
    assert up == "ATG"  # seq[0:3]
    assert down == "CAT"  # seq[3:6]
    # Insert near the end so the downstream flank wraps around the origin.
    up2, down2 = vm.flanking_sequence(p, insertion_position=11, upstream=3, downstream=3)
    assert up2 == "AAA"  # seq[8:11]
    assert down2 == "AAT"  # seq[11] + seq[0:2] (wraps around the origin)


def test_flanking_position_wraps_negative_and_overlong() -> None:
    """Insertion positions are wrapped modulo the length."""
    p = vm.Plasmid(name="c", sequence="ACGTACGTAC", is_circular=True)
    a = vm.flanking_sequence(p, insertion_position=8, upstream=2, downstream=2)  # 8 % 10 = 8
    b = vm.flanking_sequence(p, insertion_position=18, upstream=2, downstream=2)  # 18 % 10 = 8
    c = vm.flanking_sequence(p, insertion_position=-2, upstream=2, downstream=2)  # -2 % 10 = 8
    assert a == b == c


def test_build_insertion_template() -> None:
    """The template is upstream_vector + gene + downstream_vector."""
    p = vm.Plasmid(name="v", sequence="A" * 100, is_circular=True)
    gene = "ATGAAATAA"  # 9 bp: ATG + AAA + TAA
    template = vm.build_insertion_template(gene, p, insertion_position=50, upstream=30, downstream=30)
    assert template == "A" * 30 + gene + "A" * 30
    assert len(template) == 69


def test_build_insertion_template_uses_real_flanks() -> None:
    """The flanks come from the actual vector sequence around the site."""
    seq = "ACGT" * 50  # 200 bp
    p = vm.Plasmid(name="v", sequence=seq, is_circular=True)
    gene = "ATGAAATAA"
    template = vm.build_insertion_template(gene, p, insertion_position=10, upstream=6, downstream=6)
    upstream_flank = seq[4:10]  # 6 bp ending at position 10
    downstream_flank = seq[10:16]
    assert template == upstream_flank + gene + downstream_flank
