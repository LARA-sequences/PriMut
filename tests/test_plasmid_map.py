"""Tests for the plasmid map model and flanking-DNA extraction."""

from __future__ import annotations

from pathlib import Path

import pytest

from primut.core import plasmid_map as pm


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
    p = pm.parse_plasmid(genbank_file)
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
    path.write_text(">myplasmid\nATGCATGCATGCATGCATGC\n", encoding="utf-8")
    p = pm.parse_plasmid(path)
    assert p.sequence == "ATGCATGCATGCATGCATGC"
    assert p.features == []


def test_parse_rejects_empty_file(tmp_path: Path) -> None:
    """An empty file raises ValueError."""
    path = tmp_path / "empty.gb"
    path.write_text("", encoding="utf-8")
    with pytest.raises(ValueError):
        pm.parse_plasmid(path)


def test_flanking_linear() -> None:
    """Linear flanking does not wrap around."""
    p = pm.Plasmid(name="lin", sequence="ACGTACGTACGT", is_circular=False)
    # Insert at 0-based position 5; upstream = the 3 bp before it (idx 2,3,4).
    up, down = pm.flanking_sequence(p, insertion_position=5, upstream=3, downstream=3)
    assert up == "GTA"  # seq[2:5]
    assert down == "CGT"  # seq[5:8]


def test_flanking_circular_wraps() -> None:
    """Circular flanking wraps around the origin (non-periodic sequence)."""
    seq = "ATGCATGCAAAA"  # 12 bp, A(0)T(1)G(2)C(3)A(4)T(5)G(6)C(7)A(8)A(9)A(10)A(11)
    p = pm.Plasmid(name="circ", sequence=seq, is_circular=True)
    # Insert at 0-based position 3: upstream = idx 0,1,2; downstream = idx 3,4,5.
    up, down = pm.flanking_sequence(p, insertion_position=3, upstream=3, downstream=3)
    assert up == "ATG"  # seq[0:3]
    assert down == "CAT"  # seq[3:6]
    # Insert near the end so the downstream flank wraps around the origin.
    up2, down2 = pm.flanking_sequence(p, insertion_position=11, upstream=3, downstream=3)
    assert up2 == "AAA"  # seq[8:11]
    assert down2 == "AAT"  # seq[11] + seq[0:2] (wraps around the origin)


def test_flanking_position_wraps_negative_and_overlong() -> None:
    """Insertion positions are wrapped modulo the length."""
    p = pm.Plasmid(name="c", sequence="ACGTACGTAC", is_circular=True)
    a = pm.flanking_sequence(p, insertion_position=8, upstream=2, downstream=2)  # 8 % 10 = 8
    b = pm.flanking_sequence(p, insertion_position=18, upstream=2, downstream=2)  # 18 % 10 = 8
    c = pm.flanking_sequence(p, insertion_position=-2, upstream=2, downstream=2)  # -2 % 10 = 8
    assert a == b == c


def test_build_insertion_template() -> None:
    """The template is upstream_plasmid + gene + downstream_plasmid."""
    p = pm.Plasmid(name="v", sequence="A" * 100, is_circular=True)
    gene = "ATGAAATAA"  # 9 bp: ATG + AAA + TAA
    template = pm.build_insertion_template(gene, p, insertion_position=50, upstream=30, downstream=30)
    assert template == "A" * 30 + gene + "A" * 30
    assert len(template) == 69


def test_build_insertion_template_uses_real_flanks() -> None:
    """The flanks come from the actual plasmid sequence around the site."""
    seq = "ACGT" * 50  # 200 bp
    p = pm.Plasmid(name="v", sequence=seq, is_circular=True)
    gene = "ATGAAATAA"
    template = pm.build_insertion_template(gene, p, insertion_position=10, upstream=6, downstream=6)
    upstream_flank = seq[4:10]  # 6 bp ending at position 10
    downstream_flank = seq[10:16]
    assert template == upstream_flank + gene + downstream_flank


def _gene_plasmid() -> pm.Plasmid:
    """A small circular plasmid with one known CDS whose translation is verifiable."""
    # CDS = ATG + 8×GAA + TAA = 30 bp → protein M + 8×E + '*' (cds=False keeps the stop).
    cds = "ATG" + "GAA" * 8 + "TAA"
    assert len(cds) == 30
    backbone = "ACGTACGTACGTACGTACGT" * 6  # 120 bp
    # Splice the CDS into the backbone at 0-based 30 (replacing 30 bp).
    seq = backbone[:30] + cds + backbone[30 + 30 :]
    feature = pm.PlasmidFeature(name="gfp", start=30, end=30 + 30, feature_type="CDS", strand=1, location="31..60")
    return pm.Plasmid(name="P1", sequence=seq, is_circular=True, features=[feature])


def test_gene_features_returns_cds_and_gene() -> None:
    """gene_features returns CDS/gene/mRNA features and excludes others."""
    p = _gene_plasmid()
    p.features.append(
        pm.PlasmidFeature(name="prom", start=5, end=15, feature_type="promoter", strand=1, location="6..15")
    )
    genes = pm.gene_features(p)
    assert [f.name for f in genes] == ["gfp"]  # only the CDS, not the promoter


def test_feature_cds_and_translate_feature() -> None:
    """feature_cds slices the CDS and translate_feature yields the expected protein."""
    p = _gene_plasmid()
    feature = p.features[0]
    cds = pm.feature_cds(p, feature)
    assert cds == "ATG" + "GAA" * 8 + "TAA"
    protein = pm.translate_feature(p, feature, table=11)
    # cds=False keeps the stop codon as '*'.
    assert protein == "M" + "E" * 8 + "*"
    assert len(protein) == 10


def test_feature_cds_reverse_strand() -> None:
    """feature_cds is strand-agnostic; translate_feature reverse-complements the minus strand."""
    p = _gene_plasmid()
    plus = p.features[0]
    minus = pm.PlasmidFeature(
        name="gfp_rc", start=plus.start, end=plus.end, feature_type="CDS", strand=-1, location="rc"
    )
    p.features.append(minus)
    from primut.core.sequence import reverse_complement, translate_dna_to_protein

    # feature_cds returns the same slice regardless of strand (the RC is applied later).
    assert pm.feature_cds(p, minus) == pm.feature_cds(p, plus)
    # translate_feature reverse-complements the minus strand before translating.
    expected = translate_dna_to_protein(reverse_complement(pm.feature_cds(p, plus)), table=11)
    assert pm.translate_feature(p, minus, table=11) == expected


def test_find_gene_in_plasmid_matches_best_feature() -> None:
    """find_gene_in_plasmid returns the feature whose CDS best matches the protein."""
    p = _gene_plasmid()
    # A second, different CDS further along (a different protein).
    other_cds = "ATG" + "AAA" * 8 + "TAA"  # M + 8×K + stop (different from the first)
    start = 66
    p.sequence = p.sequence[:start] + other_cds + p.sequence[start + 30 :]
    other = pm.PlasmidFeature(name="other", start=start, end=start + 30, feature_type="CDS", strand=1, location="x")
    p.features.append(other)

    # Query with the first feature's protein → it should be the best match.
    first_protein = "M" + "E" * 8 + "*"
    feature, identity = pm.find_gene_in_plasmid(p, first_protein, table=11)
    assert feature is not None
    assert feature.name == "gfp"
    assert identity > 0.9  # near-perfect match
    # Query with the second feature's protein → that one wins.
    second_protein = "M" + "K" * 8 + "*"
    feature2, identity2 = pm.find_gene_in_plasmid(p, second_protein, table=11)
    assert feature2 is not None
    assert feature2.name == "other"
    assert identity2 > 0.9


def test_find_gene_in_plasmid_no_genes_returns_none() -> None:
    """No gene features → (None, 0.0)."""
    p = pm.Plasmid(name="empty", sequence="ACGTACGT", is_circular=True)
    assert pm.find_gene_in_plasmid(p, "MKTLP", table=11) == (None, 0.0)


def test_find_gene_in_plasmid_empty_protein_returns_none() -> None:
    """An empty protein → (None, 0.0)."""
    p = _gene_plasmid()
    assert pm.find_gene_in_plasmid(p, "", table=11) == (None, 0.0)
