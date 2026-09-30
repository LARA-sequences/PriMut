"""Tests for primut.io.db."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy.engine import Engine
from sqlmodel import select

from primut.io.db import Variant, WildtypeSequence, get_engine, get_session


class TestEngine:
    def test_creates_file(self, tmp_path: Path) -> None:
        path = tmp_path / "sub" / "test.db"
        engine = get_engine(path)
        assert path.exists()
        assert isinstance(engine, Engine)

    def test_creates_tables(self, engine: Engine) -> None:
        with get_session(engine) as session:
            # Tables exist if we can query them.
            rows = session.exec(select(Variant)).all()
            assert rows == []

    def test_default_path_parent(self, tmp_path: Path) -> None:
        # get_engine with a nested path creates the parent directory.
        path = tmp_path / "deep" / "nested" / "test.db"
        get_engine(path)
        assert path.parent.exists()


class TestModels:
    def test_variant_fields(self, engine: Engine) -> None:
        with get_session(engine) as session:
            variant = Variant(label="v1", mutations="A1B", dna="ATGAAATAG", wt_label="wt1")
            session.add(variant)
            session.flush()
            assert variant.label == "v1"
            assert variant.created_at is not None

    def test_variant_parent_field(self, engine: Engine) -> None:
        """The Variant table stores the parent dependency (mutagenesis tree)."""
        with get_session(engine) as session:
            variant = Variant(label="V-01-fix-01", mutations="K2N,L3A,R5L", parent="V-01")
            session.add(variant)
            session.flush()
            assert variant.parent == "V-01"
        with get_session(engine) as session:
            fetched = session.exec(select(Variant).where(Variant.label == "V-01-fix-01")).first()
            assert fetched is not None
            assert fetched.parent == "V-01"

    def test_wt_fields(self, engine: Engine) -> None:
        with get_session(engine) as session:
            wt = WildtypeSequence(name="wt1", dna="ATGAAATAG", protein="MK*")
            session.add(wt)
            session.flush()
            assert wt.name == "wt1"
            assert wt.protein == "MK*"

    def test_wt_role_and_description_fields(self, engine: Engine) -> None:
        """The DNA sequence table carries role, description, and plasmid_meta."""
        with get_session(engine) as session:
            wt = WildtypeSequence(
                name="pTEST_gene1",
                dna="ATGGGGAATAG",
                role="plasmid",
                description="Full-length plasmid pTEST including the WT gene gene1",
                plasmid_meta='{"insertion_position": 20}',
            )
            session.add(wt)
            session.flush()
            assert wt.role == "plasmid"
            assert wt.description.startswith("Full-length plasmid")
            assert wt.plasmid_meta == '{"insertion_position": 20}'


class TestGetSession:
    def test_commits_on_success(self, engine: Engine) -> None:
        with get_session(engine) as session:
            session.add(Variant(label="committed", mutations="A1B"))
        with get_session(engine) as session:
            assert session.exec(select(Variant).where(Variant.label == "committed")).first() is not None

    def test_rolls_back_on_error(self, engine: Engine) -> None:
        from sqlmodel import select as _select

        try:
            with get_session(engine) as session:
                session.add(Variant(label="rolled_back", mutations="A1B"))
                raise RuntimeError("forced failure")
        except RuntimeError:
            pass
        with get_session(engine) as session:
            assert session.exec(_select(Variant).where(Variant.label == "rolled_back")).first() is None
