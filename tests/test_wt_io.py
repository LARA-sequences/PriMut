"""Tests for primut.io.wt_io."""

from __future__ import annotations

from sqlalchemy.engine import Engine

from primut.io import wt_io


class TestWtIo:
    def test_add_and_load(self, engine: Engine) -> None:
        wt_io.add_wt_sequence(engine, "wt1", "ATGAAATAG", "MK*")
        sequences = wt_io.load_wt_sequences(engine)
        assert len(sequences) == 1
        assert sequences[0].name == "wt1"
        assert sequences[0].protein == "MK*"

    def test_get(self, engine: Engine) -> None:
        wt_io.add_wt_sequence(engine, "wt1", "ATGAAATAG")
        seq = wt_io.get_wt_sequence(engine, "wt1")
        assert seq is not None
        assert seq.dna == "ATGAAATAG"
        assert wt_io.get_wt_sequence(engine, "missing") is None

    def test_update(self, engine: Engine) -> None:
        wt_io.add_wt_sequence(engine, "wt1", "ATGAAATAG", "MK*")
        updated = wt_io.update_wt_sequence(engine, "wt1", dna="ATGGAA")
        assert updated is not None
        assert updated.dna == "ATGGAA"
        assert wt_io.update_wt_sequence(engine, "missing", dna="X") is None

    def test_delete(self, engine: Engine) -> None:
        wt_io.add_wt_sequence(engine, "wt1", "ATGAAATAG")
        assert wt_io.delete_wt_sequence(engine, "wt1") is True
        assert wt_io.delete_wt_sequence(engine, "wt1") is False
        assert wt_io.load_wt_sequences(engine) == []

    def test_undo(self, engine: Engine) -> None:
        wt_io.add_wt_sequence(engine, "wt1", "ATGAAATAG", "MK*")
        wt_io.push_undo(engine, {"wt1": ("ATGAAATAG", "MK*"), "wt2": ("ATGGAA", "MA")})
        state = wt_io.apply_undo(engine)
        assert state is not None
        assert len(wt_io.load_wt_sequences(engine)) == 2

    def test_undo_empty(self, engine: Engine) -> None:
        assert wt_io.apply_undo(engine) is None

    def test_add_plasmid_construct(self, engine: Engine) -> None:
        wt_io.add_plasmid_construct(
            engine,
            "pTEST_gene1_pos21",
            "ATGGGGCCCTAATAA",
            description="Full-length plasmid pTEST including the WT gene gene1",
            plasmid_meta='{"insertion_position": 20, "gene_length": 9}',
        )
        seq = wt_io.get_wt_sequence(engine, "pTEST_gene1_pos21")
        assert seq is not None
        assert seq.role == "plasmid"
        assert seq.description.startswith("Full-length plasmid")
        assert "insertion_position" in seq.plasmid_meta

    def test_list_plasmid_constructs(self, engine: Engine) -> None:
        # A plain WT sequence (not a plasmid) must not appear in the list.
        wt_io.add_wt_sequence(engine, "wt1", "ATGAAATAG")
        wt_io.add_plasmid_construct(engine, "pA_g1", "ATGGGGAATAG", description="v1")
        wt_io.add_plasmid_construct(engine, "pB_g2", "ATGGGGAATAG", description="v2")
        constructs = wt_io.list_plasmid_constructs(engine)
        names = [c.name for c in constructs]
        assert names == ["pA_g1", "pB_g2"]
        assert all(c.role == "plasmid" for c in constructs)

    def test_default_role_is_wildtype(self, engine: Engine) -> None:
        wt_io.add_wt_sequence(engine, "wt1", "ATGAAATAG")
        seq = wt_io.get_wt_sequence(engine, "wt1")
        assert seq is not None
        assert seq.role == "wildtype"
        assert seq.description == ""
        assert seq.plasmid_meta == ""
