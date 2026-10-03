"""
Colour schemes for the variant alignment view.

Each cell (variant × position) is coloured either by the residue at that cell
(reusing the validated per-residue palettes from
:mod:`primut.gui.residue_colors`) or by the conservation of the column across
the aligned variants. The one-letter code is always drawn on the cell, so no
information is conveyed by colour alone.
"""

from __future__ import annotations

from enum import Enum

from primut.gui.residue_colors import ResidueColorScheme, get_residue_color


class AlignmentColorScheme(Enum):
    """Available colour schemes for the variant alignment view."""

    RESIDUE = "residue"
    HYDROPHOBIC = "hydrophobic"
    CVD_SAFE = "cvd_safe"
    CONSERVATION = "conservation"
    MONOCHROME = "monochrome"


#: The CVD-safe alignment colour schemes.
CVD_SAFE_ALIGNMENT_SCHEMES: frozenset[AlignmentColorScheme] = frozenset({AlignmentColorScheme.CVD_SAFE})

#: The residue scheme backing each residue-based alignment scheme.
_RESIDUE_BACKING: dict[AlignmentColorScheme, ResidueColorScheme] = {
    AlignmentColorScheme.RESIDUE: ResidueColorScheme.CLASSIC,
    AlignmentColorScheme.HYDROPHOBIC: ResidueColorScheme.HYDROPHOBIC,
    AlignmentColorScheme.CVD_SAFE: ResidueColorScheme.DEUTERANOPIA_SAFE,
    AlignmentColorScheme.MONOCHROME: ResidueColorScheme.MONOCHROME,
}

#: Conservation gradient endpoints: fully conserved → fully variable.
_CONSERVED_COLOR = (37, 99, 235)  # blue-600
_VARIABLE_COLOR = (245, 158, 11)  # amber-500


def conservation_color(distinct: int, total: int) -> str:
    """
    Return a colour for a column given how many distinct residues it holds.

    A fully conserved column (``distinct == 1``) is rendered at the conserved
    end of the gradient; a fully variable column (``distinct == total``) at the
    variable end.

    :param distinct: the number of distinct residues in the column.
    :param total: the number of aligned sequences (rows) in the column.
    :return: a ``#rrggbb`` hex colour.
    """
    if total <= 1:
        fraction = 0.0
    else:
        fraction = (distinct - 1) / (total - 1)
    fraction = min(1.0, max(0.0, fraction))
    r = round(_CONSERVED_COLOR[0] + (_VARIABLE_COLOR[0] - _CONSERVED_COLOR[0]) * fraction)
    g = round(_CONSERVED_COLOR[1] + (_VARIABLE_COLOR[1] - _CONSERVED_COLOR[1]) * fraction)
    b = round(_CONSERVED_COLOR[2] + (_VARIABLE_COLOR[2] - _CONSERVED_COLOR[2]) * fraction)
    return f"#{r:02x}{g:02x}{b:02x}"


def get_alignment_color(
    residue: str, scheme: AlignmentColorScheme, *, distinct: int = 1, total: int = 1, is_protein: bool = True
) -> str:
    """
    Return the colour for a single alignment cell.

    :param residue: the one-letter code in the cell.
    :param scheme: the alignment colour scheme.
    :param distinct: the number of distinct residues in the cell's column.
    :param total: the number of aligned sequences in the cell's column.
    :param is_protein: whether the residue is an amino-acid (``True``) or a
        nucleotide base (``False``); selects the protein vs. base palette.
    :return: a ``#rrggbb`` hex colour.
    """
    if scheme is AlignmentColorScheme.CONSERVATION:
        return conservation_color(distinct, total)
    backing = _RESIDUE_BACKING.get(scheme, ResidueColorScheme.CLASSIC)
    return get_residue_color(residue, is_protein, backing)


def alignment_text_color(
    residue: str, scheme: AlignmentColorScheme, *, distinct: int = 1, total: int = 1, is_protein: bool = True
) -> str:
    """
    Return a readable label colour (black/white) for a cell's one-letter code.

    :param residue: the one-letter code in the cell.
    :param scheme: the alignment colour scheme.
    :param distinct: the number of distinct residues in the cell's column.
    :param total: the number of aligned sequences in the cell's column.
    :param is_protein: whether the residue is an amino-acid or a nucleotide base.
    :return: ``"#000000"`` or ``"#ffffff"``.
    """
    from primut.gui.theme import _hex_to_luv

    bg = get_alignment_color(residue, scheme, distinct=distinct, total=total, is_protein=is_protein)
    lightness = _hex_to_luv(bg)[0]
    return "#000000" if lightness >= 60 else "#ffffff"


def all_alignment_schemes() -> list[AlignmentColorScheme]:
    """Return all available alignment colour schemes."""
    return list(AlignmentColorScheme)


def alignment_scheme_display_name(scheme: AlignmentColorScheme) -> str:
    """
    Return a human-readable display name for an alignment colour scheme.

    :param scheme: the scheme.
    :return: the display name.
    """
    names = {
        AlignmentColorScheme.RESIDUE: "Residue (classic)",
        AlignmentColorScheme.HYDROPHOBIC: "Hydrophobicity",
        AlignmentColorScheme.CVD_SAFE: "Colourblind-safe",
        AlignmentColorScheme.CONSERVATION: "Conservation",
        AlignmentColorScheme.MONOCHROME: "Monochrome",
    }
    return names.get(scheme, scheme.value)


def alignment_scheme_is_cvd_safe(scheme: AlignmentColorScheme) -> bool:
    """
    Return ``True`` if the alignment scheme is a colourblind-safe palette.

    :param scheme: the scheme.
    :return: whether it is CVD-safe.
    """
    return scheme in CVD_SAFE_ALIGNMENT_SCHEMES


def parse_alignment_scheme(value: str) -> AlignmentColorScheme:
    """
    Parse a scheme name into an :class:`AlignmentColorScheme`.

    :param value: a scheme value string.
    :return: the matching scheme, or :attr:`AlignmentColorScheme.RESIDUE` if unknown.
    """
    try:
        return AlignmentColorScheme(value)
    except ValueError:
        return AlignmentColorScheme.RESIDUE
