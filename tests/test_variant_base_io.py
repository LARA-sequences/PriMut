"""Tests for primut.io.variant_base_io."""

from __future__ import annotations

from sqlalchemy.engine import Engine

from primut.io import variant_base_io


class TestVariantBaseIo:
    def test_add_and_load(self, engine: Engine) -> None:
        variant_base_io.add_variant_base_sequence(engine, "wt1", "ATGAAATAG", "MK*")
        sequences = variant_base_io.load_variant_base_sequences(engine)
        assert len(sequences) == 1
        assert sequences[0].name == "wt1"
        assert sequences[0].protein == "MK*"

    def test_get(self, engine: Engine) -> None:
        variant_base_io.add_variant_base_sequence(engine, "wt1", "ATGAAATAG")
        seq = variant_base_io.get_variant_base_sequence(engine, "wt1")
        assert seq is not None
        assert seq.dna == "ATGAAATAG"
        assert variant_base_io.get_variant_base_sequence(engine, "missing") is None

    def test_update(self, engine: Engine) -> None:
        variant_base_io.add_variant_base_sequence(engine, "wt1", "ATGAAATAG", "MK*")
        updated = variant_base_io.update_variant_base_sequence(engine, "wt1", dna="ATGGAA")
        assert updated is not None
        assert updated.dna == "ATGGAA"
        assert variant_base_io.update_variant_base_sequence(engine, "missing", dna="X") is None

    def test_delete(self, engine: Engine) -> None:
        variant_base_io.add_variant_base_sequence(engine, "wt1", "ATGAAATAG")
        assert variant_base_io.delete_variant_base_sequence(engine, "wt1") is True
        assert variant_base_io.delete_variant_base_sequence(engine, "wt1") is False
        assert variant_base_io.load_variant_base_sequences(engine) == []

    def test_undo(self, engine: Engine) -> None:
        variant_base_io.add_variant_base_sequence(engine, "wt1", "ATGAAATAG", "MK*")
        variant_base_io.push_undo(engine, {"wt1": ("ATGAAATAG", "MK*"), "wt2": ("ATGGAA", "MA")})
        state = variant_base_io.apply_undo(engine)
        assert state is not None
        assert len(variant_base_io.load_variant_base_sequences(engine)) == 2

    def test_undo_empty(self, engine: Engine) -> None:
        assert variant_base_io.apply_undo(engine) is None

    def test_add_plasmid_construct(self, engine: Engine) -> None:
        variant_base_io.add_plasmid_construct(
            engine,
            "pTEST_gene1_pos21",
            "ATGGGGCCCTAATAA",
            description="Full-length plasmid pTEST including the Variant base gene gene1",
            plasmid_meta='{"insertion_position": 20, "gene_length": 9}',
        )
        seq = variant_base_io.get_variant_base_sequence(engine, "pTEST_gene1_pos21")
        assert seq is not None
        assert seq.role == "plasmid"
        assert seq.description.startswith("Full-length plasmid")
        assert "insertion_position" in seq.plasmid_meta

    def test_list_plasmid_constructs(self, engine: Engine) -> None:
        # A plain Variant base sequence (not a plasmid) must not appear in the list.
        variant_base_io.add_variant_base_sequence(engine, "wt1", "ATGAAATAG")
        variant_base_io.add_plasmid_construct(engine, "pA_g1", "ATGGGGAATAG", description="v1")
        variant_base_io.add_plasmid_construct(engine, "pB_g2", "ATGGGGAATAG", description="v2")
        constructs = variant_base_io.list_plasmid_constructs(engine)
        names = [c.name for c in constructs]
        assert names == ["pA_g1", "pB_g2"]
        assert all(c.role == "plasmid" for c in constructs)

    def test_default_role_is_variant_base(self, engine: Engine) -> None:
        variant_base_io.add_variant_base_sequence(engine, "wt1", "ATGAAATAG")
        seq = variant_base_io.get_variant_base_sequence(engine, "wt1")
        assert seq is not None
        assert seq.role == "variant_base"
        assert seq.description == ""
        assert seq.plasmid_meta == ""
