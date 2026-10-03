"""
Plasmid map model and flanking-DNA extraction.

The target gene is inserted into a circular plasmid at a user-selected position.
The FIRST and LAST primers of the design span the gene↔plasmid junctions, so they
need real *flanking* plasmid DNA (the sequence immediately upstream and downstream
of the insertion site). This module parses a plasmid map (GenBank/EMBL/FASTA) with
Biopython and extracts that flanking DNA, keeping the **DNA sequence as the single
source of truth** — no amino-acid sequence is ever derived or used for primer design.

The parsing is delegated to Biopython (``Bio.SeqIO``), which is a well-tested,
battle-tested parser for sequence file formats. The circular arithmetic
(wrap-around flank extraction) and the template builder are pure, dependency-free
logic so they are easy to unit-test.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: File extensions accepted as a plasmid map.
SUPPORTED_MAP_EXTENSIONS = (".gb", ".gbk", ".genbank", ".embl", ".fasta", ".fa", ".fna")

#: Default length (bp) of the plasmid flank used for the first/last primers.
DEFAULT_PLASMID_FLANK_BASES = 30

#: Feature types worth drawing on the map (in priority order).
FEATURE_TYPE_ORDER = (
    "CDS",
    "gene",
    "promoter",
    "replication_origin",
    "mRNA",
    "mature",
    "primer_bind",
    "polyA_signal",
    "regulatory",
)


@dataclass(frozen=True)
class PlasmidFeature:
    """A single annotated feature on the plasmid (a gene, CDS, promoter, …)."""

    name: str
    start: int  # 0-based, inclusive
    end: int  # 0-based, exclusive
    feature_type: str
    strand: int  # 1, -1, or 0 (unstranded)
    location: str  # human-readable location (e.g. "100..250")


@dataclass
class Plasmid:
    """A parsed plasmid: a (usually circular) DNA sequence + features."""

    name: str
    sequence: str
    is_circular: bool = True
    features: list[PlasmidFeature] = field(default_factory=list)

    @property
    def length(self) -> int:
        """Return the sequence length in nucleotides."""
        return len(self.sequence)

    def residue(self, position: int) -> str:
        """
        Return the nucleotide at a 0-based (circular) position.

        :param position: the 0-based position (may be negative or ≥ length for a
            circular map; it is wrapped).
        :return: the single nucleotide at that position.
        """
        if self.length == 0:
            return ""
        return self.sequence[position % self.length]


def _feature_name(feature: Any) -> str:
    """
    Return a display name for a BioSeq feature.

    Prefers a ``gene`` qualifier, then ``product``/``label``, then the feature
    type itself.

    :param feature: a ``Bio.SeqRecord`` feature.
    :return: a short human-readable name.
    """
    for key in ("gene", "label", "product"):
        values = feature.qualifiers.get(key)
        if values:
            return str(values[0])
    return feature.type


def _feature_strand(feature: Any) -> int:
    """
    Return the strand of a BioSeq feature (1, -1, or 0).

    :param feature: a ``Bio.SeqRecord`` feature.
    :return: the strand as an int.
    """
    strand = getattr(feature.location, "strand", None)
    if strand in (1, -1):
        return int(strand)
    return 0


def _feature_bounds(feature: Any) -> tuple[int, int]:
    """
    Return the (start, end) 0-based bounds of a feature, resolving part locations.

    :param feature: a ``Bio.SeqRecord`` feature.
    :return: ``(start, end)`` with ``start`` inclusive and ``end`` exclusive.
    """
    loc = feature.location
    # ``loc.start`` / ``loc.end`` are Biopython position objects (``ExactPosition``
    # is an ``int`` subclass), so ``int()`` yields the 0-based coordinate directly.
    start = int(loc.start)
    end = int(loc.end)
    return start, end


def _format_for_extension(suffix: str) -> str:
    """
    Map a file extension to a Biopython ``SeqIO`` format name.

    :param suffix: the file suffix (e.g. ``".gbk"``).
    :return: the SeqIO format (``"genbank"``, ``"embl"``, or ``"fasta"``).
    """
    suffix = suffix.lower()
    if suffix in (".gb", ".gbk", ".genbank"):
        return "genbank"
    if suffix == ".embl":
        return "embl"
    return "fasta"


def plasmid_from_record(record: Any) -> Plasmid:
    """
    Build a :class:`Plasmid` from a Biopython ``SeqRecord``.

    :param record: a ``Bio.SeqRecord`` (from ``Bio.SeqIO.parse``).
    :return: the parsed :class:`Plasmid`.
    """
    sequence = str(record.seq).upper()
    is_circular = "circular" in str(record.annotations.get("topology", "")).lower()
    features: list[PlasmidFeature] = []
    for feature in record.features:
        start, end = _feature_bounds(feature)
        if end <= start:
            continue
        name = _feature_name(feature)
        features.append(
            PlasmidFeature(
                name=name,
                start=start,
                end=end,
                feature_type=feature.type,
                strand=_feature_strand(feature),
                location=str(feature.location),
            )
        )
    name = record.id or record.name or "plasmid"
    return Plasmid(name=name, sequence=sequence, is_circular=is_circular, features=features)


def parse_plasmid(path: Path | str) -> Plasmid:
    """
    Parse a plasmid map file (GenBank, EMBL, or FASTA) into a :class:`Plasmid`.

    GenBank and EMBL files carry feature annotations (genes, CDS, promoters, …);
    a plain FASTA has no features but still supplies the sequence.

    :param path: the path to the map file.
    :return: the parsed :class:`Plasmid`.
    :raises ValueError: if no sequence record can be read from the file.
    """
    from Bio import SeqIO

    path = Path(path)
    fmt = _format_for_extension(path.suffix)
    records = list(SeqIO.parse(path, fmt))
    if not records:
        raise ValueError(f"No sequence record found in {path.name!r}.")
    # Use the longest record (a GenBank file usually has one).
    record = max(records, key=lambda r: len(r.seq))
    return plasmid_from_record(record)


#: Feature types that denote a protein-coding gene (candidates for "the gene").
_GENE_FEATURE_TYPES = ("CDS", "gene", "mRNA")


def gene_features(plasmid: Plasmid) -> list[PlasmidFeature]:
    """
    Return the protein-coding gene features of a plasmid, in map order.

    These are the ``CDS`` / ``gene`` / ``mRNA`` annotations — the candidates for
    the "gene of interest" the user is locating on the map.

    :param plasmid: the parsed plasmid.
    :return: the gene features (possibly empty).
    """
    return [f for f in plasmid.features if f.feature_type in _GENE_FEATURE_TYPES]


def translate_feature(plasmid: Plasmid, feature: PlasmidFeature, table: int = 11) -> str:
    """
    Translate a gene feature's CDS to a one-letter protein sequence.

    The feature's bounds are sliced from the plasmid sequence (with circular
    wrap-around), the strand is honoured (the reverse complement is used for the
    minus strand), and the result is translated with the given genetic-code table.

    :param plasmid: the parsed plasmid (source of the sequence).
    :param feature: the gene feature to translate.
    :param table: the Biopython genetic-code table number (default 11, standard).
    :return: the one-letter protein sequence (may be empty or raise on bad input).
    """
    from primut.core.sequence import reverse_complement, translate_dna_to_protein

    cds = feature_cds(plasmid, feature)
    if feature.strand == -1:
        cds = reverse_complement(cds)
    if not cds:
        return ""
    return translate_dna_to_protein(cds, table=table)


def feature_cds(plasmid: Plasmid, feature: PlasmidFeature) -> str:
    """
    Return the nucleotide CDS of a feature (5′→3′ on its strand), with circular wrap.

    :param plasmid: the parsed plasmid.
    :param feature: the feature to slice.
    :return: the CDS substring (empty if the bounds are invalid).
    """
    n = plasmid.length
    if n == 0 or feature.end <= feature.start:
        return ""
    if not plasmid.is_circular:
        start = max(0, min(feature.start, n))
        end = max(0, min(feature.end, n))
        return plasmid.sequence[start:end]
    start = feature.start % n
    end = feature.end % n
    if end > start:
        return plasmid.sequence[start:end]
    # Wraps around the origin.
    return plasmid.sequence[start:] + plasmid.sequence[:end]


def find_gene_in_plasmid(plasmid: Plasmid, protein: str, table: int = 11) -> tuple[PlasmidFeature | None, float]:
    """
    Locate the gene in a plasmid that best matches a protein sequence.

    Each protein-coding gene feature (``CDS``/``gene``/``mRNA``) is translated and
    aligned against ``protein``; the feature with the highest identity is returned
    together with that identity. This both *finds* the gene on the map and *checks*
    whether the GenBank annotation is correct (a low identity against the best
    feature signals a possible annotation error).

    :param plasmid: the parsed plasmid.
    :param protein: the reference protein sequence (one-letter).
    :param table: the Biopython genetic-code table number (default 11, standard).
    :return: ``(best_feature, identity)`` where ``best_feature`` is ``None`` when
        there are no gene features or no protein to match, and ``identity`` is the
        best identity (0-1, 0 when no match).
    """
    from primut.core.alignment import align_proteins

    query = protein.strip().upper()
    if not query:
        return None, 0.0
    best_feature: PlasmidFeature | None = None
    best_identity = 0.0
    for feature in gene_features(plasmid):
        try:
            translated = translate_feature(plasmid, feature, table=table)
        except ValueError:
            continue
        if not translated:
            continue
        aligned_ref, aligned_variant, _score = align_proteins(translated, query)
        matched = 0
        n_aligned = 0
        for r, v in zip(aligned_ref, aligned_variant, strict=False):
            if r != "-" and v != "-":
                n_aligned += 1
                if r == v:
                    matched += 1
        identity = matched / n_aligned if n_aligned else 0.0
        if identity > best_identity:
            best_identity = identity
            best_feature = feature
    return best_feature, best_identity


def _wrap_slice(sequence: str, start: int, length: int, circular: bool) -> str:
    """
    Return ``length`` nucleotides from ``start`` (0-based) on a (circular) sequence.

    :param sequence: the full sequence.
    :param start: the 0-based start position (wrapped for circular).
    :param length: how many nucleotides to return.
    :param circular: whether to wrap around the end of the sequence.
    :return: the extracted substring (possibly shorter if the sequence is too short).
    """
    n = len(sequence)
    if n == 0 or length <= 0:
        return ""
    if not circular:
        start = max(0, min(start, n))
        return sequence[start : start + length]
    # Circular: walk forward, wrapping at the end.
    start = start % n
    if length <= n - start:
        return sequence[start : start + length]
    # Wraps around the origin.
    first = sequence[start:]
    remainder = length - len(first)
    return first + sequence[:remainder]


def flanking_sequence(
    plasmid: Plasmid,
    insertion_position: int,
    upstream: int = DEFAULT_PLASMID_FLANK_BASES,
    downstream: int = DEFAULT_PLASMID_FLANK_BASES,
) -> tuple[str, str]:
    """
    Extract the plasmid flanking DNA around an insertion position.

    The insertion position is a 0-based position on the (circular) plasmid where
    the gene will be inserted. The **upstream** flank is the DNA immediately
    *before* the insertion position (the 5′ side of the forward junction), and
    the **downstream** flank is the DNA immediately *after* it (the 3′ side of
    the reverse junction).

    :param plasmid: the parsed plasmid.
    :param insertion_position: 0-based insertion position on the plasmid.
    :param upstream: number of bp of flanking DNA upstream of the insertion site.
    :param downstream: number of bp of flanking DNA downstream of it.
    :return: ``(upstream_flank, downstream_flank)`` DNA strings.
    """
    if not plasmid.sequence:
        return "", ""
    pos = insertion_position % plasmid.length
    upstream_flank = _wrap_slice(plasmid.sequence, pos - upstream, upstream, plasmid.is_circular)
    downstream_flank = _wrap_slice(plasmid.sequence, pos, downstream, plasmid.is_circular)
    return upstream_flank, downstream_flank


def build_insertion_template(
    gene_cds: str,
    plasmid: Plasmid,
    insertion_position: int,
    upstream: int = DEFAULT_PLASMID_FLANK_BASES,
    downstream: int = DEFAULT_PLASMID_FLANK_BASES,
) -> str:
    """
    Build the primer-design template: ``upstream_plasmid + gene + downstream_plasmid``.

    The gene CDS is placed at the insertion position, flanked by the real plasmid
    DNA. The resulting template follows the generator's convention
    (``flank + CDS + stop + flank``), so the FIRST primer extends into the
    upstream plasmid and the LAST primer extends into the downstream plasmid.

    :param gene_cds: the target gene CDS (DNA, including start and stop codons).
    :param plasmid: the parsed plasmid.
    :param insertion_position: 0-based insertion position on the plasmid.
    :param upstream: upstream plasmid flank length in bp.
    :param downstream: downstream plasmid flank length in bp.
    :return: the combined template DNA string.
    """
    gene = gene_cds.upper().strip()
    upstream_flank, downstream_flank = flanking_sequence(plasmid, insertion_position, upstream, downstream)
    return upstream_flank + gene + downstream_flank


def flanks_around_feature(
    plasmid: Plasmid,
    feature: PlasmidFeature,
    upstream: int = DEFAULT_PLASMID_FLANK_BASES,
    downstream: int = DEFAULT_PLASMID_FLANK_BASES,
) -> tuple[str, str]:
    """
    Extract the plasmid flanking DNA around a *located* gene feature.

    Unlike :func:`flanking_sequence` (which computes flanks around a single
    insertion *point*), this computes the DNA immediately **before the feature's
    start** (the 5′ side of the gene) and immediately **after its end** (the 3′
    side). These are exactly the flanks the first/last primers anneal into when a
    mutation sits near an end of the gene.

    :param plasmid: the parsed plasmid (source of the sequence).
    :param feature: the located gene feature.
    :param upstream: number of bp of flanking DNA upstream of the feature start.
    :param downstream: number of bp of flanking DNA downstream of the feature end.
    :return: ``(upstream_flank, downstream_flank)`` DNA strings.
    """
    if not plasmid.sequence:
        return "", ""
    upstream_flank = _wrap_slice(plasmid.sequence, feature.start - upstream, upstream, plasmid.is_circular)
    downstream_flank = _wrap_slice(plasmid.sequence, feature.end, downstream, plasmid.is_circular)
    return upstream_flank, downstream_flank


def locate_gene_with_flanks(
    plasmid: Plasmid,
    protein: str,
    table: int = 11,
    upstream: int = DEFAULT_PLASMID_FLANK_BASES,
    downstream: int = DEFAULT_PLASMID_FLANK_BASES,
) -> tuple[PlasmidFeature | None, float, str, str, str]:
    """
    Locate the gene for ``protein`` on ``plasmid`` and return its CDS + flanks.

    This is the single entry point for the Mutation-extractor "locate on the
    plasmid" step: it finds the best-matching gene feature, returns the CDS (the
    DNA template for primer design) and the plasmid DNA immediately upstream /
    downstream of that feature (the flanks the first/last primers span). A high
    returned identity confirms the GenBank annotation matches the supplied variant
    base protein; a low one signals a possible annotation error.

    :param plasmid: the parsed plasmid.
    :param protein: the reference (variant base) protein sequence, one-letter.
    :param table: the Biopython genetic-code table number (default 11, standard).
    :param upstream: number of bp of upstream plasmid flank to return.
    :param downstream: number of bp of downstream plasmid flank to return.
    :return: ``(feature, identity, gene_cds, upstream_flank, downstream_flank)``;
        ``feature`` is ``None`` and the CDS/flanks empty when no gene matches.
    """
    feature, identity = find_gene_in_plasmid(plasmid, protein, table=table)
    if feature is None:
        return None, identity, "", "", ""
    gene_cds = feature_cds(plasmid, feature)
    upstream_flank, downstream_flank = flanks_around_feature(plasmid, feature, upstream, downstream)
    return feature, identity, gene_cds, upstream_flank, downstream_flank
