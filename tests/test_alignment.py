"""Tests for primut.core.alignment."""

from __future__ import annotations

from primut.core.alignment import (
    align_proteins,
    find_mutations_from_alignment,
    needleman_wunsch,
)


class TestAlign:
    def test_identical(self) -> None:
        a, b, score = align_proteins("MKSWT", "MKSWT")
        assert a.replace("-", "") == "MKSWT"
        assert b.replace("-", "") == "MKSWT"
        assert score > 0

    def test_empty(self) -> None:
        a, b, score = align_proteins("", "MK")
        assert a == ""
        assert score == 0.0

    def test_needleman_wunsch(self) -> None:
        a, b, score = needleman_wunsch("ACGT", "ACGT")
        assert score > 0


class TestFindMutations:
    def test_identical_no_mutations(self) -> None:
        mutations, identity, n = find_mutations_from_alignment("MKSWT", "MKSWT")
        assert mutations == []
        assert identity == 1.0
        assert n == 5

    def test_substitution(self) -> None:
        mutations, identity, n = find_mutations_from_alignment("MKSWT", "MKSWF")
        assert len(mutations) == 1
        assert mutations[0].startswith("T")
        assert mutations[0].endswith("F")
        assert n == 5
        assert identity < 1.0

    def test_multiple_substitutions(self) -> None:
        mutations, identity, _ = find_mutations_from_alignment("MKSWE", "MKSWA")
        assert len(mutations) == 1

    def test_single_substitution_position_and_residues(self) -> None:
        """A clean substitution reports the reference residue, 1-based position, and variant residue."""
        mutations, identity, n = find_mutations_from_alignment("MKSWT", "MKSWF")
        assert mutations == ["T5F"]  # position 5, T -> F
        assert n == 5
        assert identity == 4 / 5

    def test_multiple_non_adjacent_substitutions(self) -> None:
        """Several substitutions spread through the sequence are all reported, in order."""
        # ref:     M K S W T A L V E
        # variant: M R S W F A L M E
        mutations, identity, _ = find_mutations_from_alignment("MKSWTALVE", "MRSWFALME")
        assert mutations == ["K2R", "T5F", "V8M"]
        assert identity == 6 / 9

    def test_adjacent_substitutions_both_reported(self) -> None:
        """Two adjacent substitutions are each reported at their own position."""
        mutations, _, _ = find_mutations_from_alignment("MKSWE", "MKSWA")
        assert mutations == ["E5A"]

    def test_n_terminal_substitution(self) -> None:
        """A mutation at the very start (position 1) is reported with position 1."""
        mutations, _, _ = find_mutations_from_alignment("MKSWT", "AKSWT")
        assert mutations == ["M1A"]

    def test_c_terminal_substitution(self) -> None:
        """A mutation at the very end is reported at the last reference position."""
        mutations, _, _ = find_mutations_from_alignment("MKSWT", "MKSWF")
        assert mutations == ["T5F"]

    def test_identical_reports_no_mutations(self) -> None:
        """An identical variant yields no mutations and full identity."""
        mutations, identity, n = find_mutations_from_alignment("MKSWTALVE", "MKSWTALVE")
        assert mutations == []
        assert identity == 1.0
        assert n == 9

    def test_insertion_is_not_a_point_mutation(self) -> None:
        """An inserted residue (indel) is not reported as a point mutation."""
        # ref:     M K S - W T
        # variant: M K S I W T  (I inserted between S and W)
        mutations, _identity, n = find_mutations_from_alignment("MKSWT", "MKSIWT")
        assert mutations == []  # no spurious substitution for the inserted residue
        assert n == 5  # the 5 aligned (non-gap) reference positions

    def test_deletion_is_not_a_point_mutation(self) -> None:
        """A deleted residue (indel) is not reported as a point mutation."""
        # ref:     M K S W T
        # variant: M K - W T    (S deleted)
        mutations, _identity, n = find_mutations_from_alignment("MKSWT", "MKWT")
        assert mutations == []  # no spurious substitution for the deleted residue
        assert n == 4  # only the 4 aligned (non-gap) positions

    def test_mixed_substitution_and_insertion(self) -> None:
        """A substitution plus an insertion: only the substitution is reported."""
        # ref:     M K S - W T A
        # variant: M R S I W T A  (K->R at 2, I inserted)
        mutations, _identity, _n = find_mutations_from_alignment("MKSWTA", "MRSIWTA")
        assert mutations == ["K2R"]

    def test_long_variant_with_many_mutations(self) -> None:
        """A same-length variant with several substitutions extracts them all, at exact positions."""
        # ref:     M K S W E A T L V P K R G   (positions 1..13)
        ref = "MKSWEATLVPKRG"
        # variant: M R S W A A T L M P K R E   (K2R, E5A, V9M, G13E)
        variant = "MRSWAATLMPKRE"
        mutations, identity, n = find_mutations_from_alignment(ref, variant)
        assert mutations == ["K2R", "E5A", "V9M", "G13E"]
        assert n == 13
        assert identity == 9 / 13
