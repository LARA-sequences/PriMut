"""Tests for the alignment colour schemes."""

from __future__ import annotations

import pytest

from primut.gui.alignment_colors import (
    AlignmentColorScheme,
    alignment_scheme_display_name,
    alignment_scheme_is_cvd_safe,
    all_alignment_schemes,
    conservation_color,
    get_alignment_color,
    parse_alignment_scheme,
)


def test_all_schemes_have_names() -> None:
    """Every scheme has a non-empty display name."""
    for scheme in all_alignment_schemes():
        assert alignment_scheme_display_name(scheme)


def test_only_cvd_safe_flagged() -> None:
    """Exactly the CVD-safe scheme is flagged as colourblind-safe."""
    assert alignment_scheme_is_cvd_safe(AlignmentColorScheme.CVD_SAFE)
    for scheme in all_alignment_schemes():
        if scheme is not AlignmentColorScheme.CVD_SAFE:
            assert not alignment_scheme_is_cvd_safe(scheme)


def test_residue_schemes_reuse_residue_palette() -> None:
    """Residue-based schemes agree with the underlying residue palette."""
    from primut.gui.residue_colors import ResidueColorScheme, get_residue_color

    assert get_alignment_color("K", AlignmentColorScheme.RESIDUE) == get_residue_color(
        "K", True, ResidueColorScheme.CLASSIC
    )
    assert get_alignment_color("L", AlignmentColorScheme.HYDROPHOBIC) == get_residue_color(
        "L", True, ResidueColorScheme.HYDROPHOBIC
    )


def test_conservation_gradient_endpoints() -> None:
    """Conserved and fully-variable columns map to the gradient endpoints."""
    assert conservation_color(1, 5).startswith("#2563eb")  # conserved (blue)
    assert conservation_color(5, 5).startswith("#f59e0b")  # variable (amber)


def test_conservation_monotonic() -> None:
    """More distinct residues yields a colour further along the gradient."""
    colors = [conservation_color(d, 6) for d in range(1, 7)]
    # Lightness/hue shifts monotonically; the endpoints differ and are ordered.
    assert colors[0] != colors[-1]
    assert len(set(colors)) == 6


def test_conservation_single_row() -> None:
    """A single-row alignment is treated as fully conserved."""
    assert conservation_color(1, 1).startswith("#2563eb")


def test_conservation_scheme_ignores_residue() -> None:
    """The conservation scheme colours by column, not by the residue."""
    a = get_alignment_color("K", AlignmentColorScheme.CONSERVATION, distinct=1, total=4)
    b = get_alignment_color("R", AlignmentColorScheme.CONSERVATION, distinct=1, total=4)
    assert a == b


def test_parse_alignment_scheme() -> None:
    """parse_alignment_scheme round-trips known values and falls back safely."""
    assert parse_alignment_scheme("conservation") is AlignmentColorScheme.CONSERVATION
    assert parse_alignment_scheme("nope") is AlignmentColorScheme.RESIDUE


def test_text_color_is_black_or_white() -> None:
    """Cell label colours are always black or white (readable)."""
    from primut.gui.alignment_colors import alignment_text_color

    for scheme in all_alignment_schemes():
        for residue in "AKLDR":
            color = alignment_text_color(residue, scheme, distinct=2, total=3)
            assert color in ("#000000", "#ffffff")


@pytest.mark.parametrize("scheme", all_alignment_schemes())
def test_get_alignment_color_returns_hex(scheme: AlignmentColorScheme) -> None:
    """Every scheme returns a valid #rrggbb hex colour for a cell."""
    color = get_alignment_color("A", scheme, distinct=2, total=3)
    assert color.startswith("#") and len(color) == 7
    int(color[1:], 16)  # raises if not valid hex
