"""Tests for primut.io.db."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy.engine import Engine
from sqlmodel import select

from primut.io.db import Variant, VariantBaseSequence, get_engine, get_session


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
            variant = Variant(label="v1", mutations="A1B", dna="ATGAAATAG", variant_base_label="wt1")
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

    def test_variant_base_fields(self, engine: Engine) -> None:
        with get_session(engine) as session:
            variant_base = VariantBaseSequence(name="wt1", dna="ATGAAATAG", protein="MK*")
            session.add(variant_base)
            session.flush()
            assert variant_base.name == "wt1"
            assert variant_base.protein == "MK*"

    def test_variant_base_role_and_description_fields(self, engine: Engine) -> None:
        """The DNA sequence table carries role, description, and plasmid_meta."""
        with get_session(engine) as session:
            variant_base = VariantBaseSequence(
                name="pTEST_gene1",
                dna="ATGGGGAATAG",
                role="plasmid",
                description="Full-length plasmid pTEST including the Variant base gene gene1",
                plasmid_meta='{"insertion_position": 20}',
            )
            session.add(variant_base)
            session.flush()
            assert variant_base.role == "plasmid"
            assert variant_base.description.startswith("Full-length plasmid")
            assert variant_base.plasmid_meta == '{"insertion_position": 20}'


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


class TestVariantBaseTerminologyMigration:
    def test_old_schema_is_migrated(self, tmp_path: Path) -> None:
        """A pre-rename database (old table/column/role) is migrated on open."""
        import sqlite3

        # Build an OLD-schema DB: old table name, old wt_label column, old role value.
        db = tmp_path / "old.db"
        conn = sqlite3.connect(db)
        c = conn.cursor()
        c.execute(
            "CREATE TABLE wildtypesequence (id INTEGER PRIMARY KEY, created_at TIMESTAMP, "
            "modified_at TIMESTAMP, name VARCHAR, dna VARCHAR, protein VARCHAR, pdb_code VARCHAR, "
            "uniprot_accession VARCHAR, role VARCHAR, description VARCHAR, plasmid_meta VARCHAR)"
        )
        c.execute(
            "CREATE TABLE variant (id INTEGER PRIMARY KEY, created_at TIMESTAMP, modified_at TIMESTAMP, "
            "label VARCHAR UNIQUE, mutations VARCHAR, dna VARCHAR, wt_label VARCHAR, project VARCHAR, parent VARCHAR)"
        )
        c.execute("INSERT INTO wildtypesequence (name, dna, role) VALUES ('mywt', 'ATGAAATAG', 'wildtype')")
        c.execute("INSERT INTO variant (label, mutations, wt_label) VALUES ('mywt-01', 'K2N', 'mywt')")
        conn.commit()
        conn.close()

        engine = get_engine(db)  # runs the migration

        conn = sqlite3.connect(db)
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert "variantbasesequence" in tables and "wildtypesequence" not in tables
        assert conn.execute("SELECT role FROM variantbasesequence WHERE name='mywt'").fetchone()[0] == "variant_base"
        vcols = {r[1] for r in conn.execute("PRAGMA table_info(variant)").fetchall()}
        assert "variant_base_label" in vcols and "wt_label" not in vcols
        assert conn.execute("SELECT variant_base_label FROM variant WHERE label='mywt-01'").fetchone()[0] == "mywt"
        conn.close()

        from primut.io import variant_base_io

        seqs = variant_base_io.load_variant_base_sequences(engine)
        assert len(seqs) == 1 and seqs[0].role == "variant_base"

    def test_fresh_database_is_untouched(self, engine: Engine) -> None:
        """A fresh (already new-schema) database is unaffected by the migration."""
        tables = None
        import sqlite3

        path = str(engine.url.database)
        conn = sqlite3.connect(path)
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        conn.close()
        assert "variantbasesequence" in tables and "wildtypesequence" not in tables
