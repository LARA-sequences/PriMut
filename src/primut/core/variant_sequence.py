"""
Build variant protein sequences from a variant base sequence and a mutation list.

Pure logic — no I/O or GUI. Used by the Variant Databank alignment view to
derive each variant's sequence (all variants share the same variant base and differ
only by point mutations, so they are trivially aligned column-for-column).
"""

from __future__ import annotations

from primut.core.mutation import parse_mutation
from primut.core.sequence import translate_dna_to_protein

#: Flanking region size (in nucleotides) upstream and downstream of the CDS,
#: per the template convention (30 bp each side = 10 codons).
FLANK_SIZE_BASES = 30


def variant_base_protein(dna: str, table: int = 11) -> str:
    """
    Translate a variant base DNA template to its protein sequence.

    :param dna: the full template (flanks + CDS + stop).
    :param table: the Biopython genetic-code table number.
    :return: the one-letter Variant base protein sequence.
    """
    return translate_dna_to_protein(dna, table=table)


def apply_mutations_to_protein(
    variant_base_protein: str, mutations: str, flank_size_bases: int = FLANK_SIZE_BASES
) -> str:
    """
    Return ``variant_base_protein`` with the given mutations applied.

    Mutation positions are 1-based coding positions; they are mapped onto the
    full-length protein (which includes the translated flanks) using the flank
    offset. Mutations whose position falls outside the protein, or that cannot
    be parsed, are ignored.

    :param variant_base_protein: the variant base protein sequence.
    :param mutations: comma-separated mutation string (e.g. ``"K2N,L3A"``).
    :param flank_size_bases: flank size in nucleotides (defaults to 30).
    :return: the variant protein sequence (same length as ``variant_base_protein``).
    """
    flank_codons = flank_size_bases // 3
    chars = list(variant_base_protein)
    for raw in (m.strip() for m in mutations.split(",") if m.strip()):
        try:
            _original, position, new_aa = parse_mutation(raw)
        except ValueError:
            continue
        index = position - 1 + flank_codons
        if 0 <= index < len(chars):
            chars[index] = new_aa
    return "".join(chars)


def variant_protein(dna: str, mutations: str, table: int = 11) -> str:
    """
    Return the variant protein for a Variant base DNA template and a mutation string.

    :param dna: the full Variant base template (flanks + CDS + stop).
    :param mutations: comma-separated mutation string.
    :param table: the Biopython genetic-code table number.
    :return: the variant protein sequence.
    """
    return apply_mutations_to_protein(variant_base_protein(dna, table=table), mutations)
