"""
Vector / plasmid map model and flanking-DNA extraction.

The target gene is inserted into a circular vector (plasmid) at a user-selected
position. The FIRST and LAST primers of the design span the gene↔vector
junctions, so they need real *flanking* vector DNA (the sequence immediately
upstream and downstream of the insertion site). This module parses a plasmid
map (GenBank/EMBL/FASTA) with Biopython and extracts that flanking DNA, keeping
the **DNA sequence as the single source of truth** — no amino-acid sequence is
ever derived or used for primer design.

The parsing is delegated to Biopython (``Bio.SeqIO``), which is a well-tested,
battle-tested parser for sequence file formats. The circular arithmetic
(wrap-around flank extraction) and the template builder are pure, dependency-free
logic so they are easy to unit-test.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: File extensions accepted as a vector/plasmid map.
SUPPORTED_MAP_EXTENSIONS = (".gb", ".gbk", ".genbank", ".embl", ".fasta", ".fa", ".fna")

#: Default length (bp) of the vector flank used for the first/last primers.
DEFAULT_VECTOR_FLANK_BASES = 30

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
    """A single annotated feature on the vector (a gene, CDS, promoter, …)."""

    name: str
    start: int  # 0-based, inclusive
    end: int  # 0-based, exclusive
    feature_type: str
    strand: int  # 1, -1, or 0 (unstranded)
    location: str  # human-readable location (e.g. "100..250")


@dataclass
class Plasmid:
    """A parsed vector/plasmid: a (usually circular) DNA sequence + features."""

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
    name = record.id or record.name or "vector"
    return Plasmid(name=name, sequence=sequence, is_circular=is_circular, features=features)


def parse_plasmid(path: Path | str) -> Plasmid:
    """
    Parse a plasmid/vector map file (GenBank, EMBL, or FASTA) into a :class:`Plasmid`.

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
    upstream: int = DEFAULT_VECTOR_FLANK_BASES,
    downstream: int = DEFAULT_VECTOR_FLANK_BASES,
) -> tuple[str, str]:
    """
    Extract the vector flanking DNA around an insertion position.

    The insertion position is a 0-based position on the (circular) vector where
    the gene will be inserted. The **upstream** flank is the DNA immediately
    *before* the insertion position (the 5′ side of the forward junction), and
    the **downstream** flank is the DNA immediately *after* it (the 3′ side of
    the reverse junction).

    :param plasmid: the parsed vector.
    :param insertion_position: 0-based insertion position on the vector.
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
    upstream: int = DEFAULT_VECTOR_FLANK_BASES,
    downstream: int = DEFAULT_VECTOR_FLANK_BASES,
) -> str:
    """
    Build the primer-design template: ``upstream_vector + gene + downstream_vector``.

    The gene CDS is placed at the insertion position, flanked by the real vector
    DNA. The resulting template follows the generator's convention
    (``flank + CDS + stop + flank``), so the FIRST primer extends into the
    upstream vector and the LAST primer extends into the downstream vector.

    :param gene_cds: the target gene CDS (DNA, including start and stop codons).
    :param plasmid: the parsed vector.
    :param insertion_position: 0-based insertion position on the vector.
    :param upstream: upstream vector flank length in bp.
    :param downstream: downstream vector flank length in bp.
    :return: the combined template DNA string.
    """
    gene = gene_cds.upper().strip()
    upstream_flank, downstream_flank = flanking_sequence(plasmid, insertion_position, upstream, downstream)
    return upstream_flank + gene + downstream_flank
