"""Tests for workflow persistence (primut.io.workflow_io) and the DB model."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import Engine

from primut.io import workflow_io
from primut.io.db import VariantBaseSequence, Workflow, get_engine
from primut.protocol_model import Protocol, ProtocolRound, ProtocolStep, Variant


def _sample_protocol() -> Protocol:
    """Build a small two-step protocol for persistence round-trips."""
    return Protocol(
        title="Test Protocol",
        variant_prefix="3FCR-",
        final_variants=[Variant("3FCR-A", ["N123G", "L58A"])],
        rounds=[
            ProtocolRound(1, [ProtocolStep("3FCR-A", "Variant base", ["N123G", "L58A"])]),
        ],
        all_variants=[Variant("3FCR-A", ["N123G", "L58A"])],
        mode="standard",
    )


class TestWorkflowIo:
    def test_save_and_load(self, engine: Engine) -> None:
        protocol = _sample_protocol()
        workflow_io.save_workflow(
            engine,
            name="my workflow",
            dna="ATGAAATAG",
            protein="MK*",
            pdb_code="4HHB",
            uniprot_accession="P68871",
            mutations="N123G,L58A",
            variant_prefix="3FCR-",
            max_mutations_per_step=2,
            protocol_mode="standard",
            protocol=protocol,
            html="<html><body>hi</body></html>",
        )
        wf = workflow_io.load_workflow(engine, "my workflow")
        assert wf is not None
        assert wf.dna == "ATGAAATAG"
        assert wf.protein == "MK*"
        assert wf.pdb_code == "4HHB"
        assert wf.uniprot_accession == "P68871"
        assert wf.mutations == "N123G,L58A"
        assert wf.variant_prefix == "3FCR-"
        assert wf.max_mutations_per_step == 2
        assert wf.protocol_mode == "standard"
        assert wf.protocol_json is not None
        assert wf.html == "<html><body>hi</body></html>"

    def test_save_without_protocol(self, engine: Engine) -> None:
        workflow_io.save_workflow(engine, name="bare", dna="ATG", pdb_code="1ABC")
        wf = workflow_io.load_workflow(engine, "bare")
        assert wf is not None
        assert wf.protocol_json is None
        assert wf.html is None
        assert wf.pdb_code == "1ABC"

    def test_update_existing(self, engine: Engine) -> None:
        workflow_io.save_workflow(engine, name="wf", dna="ATG", pdb_code="1ABC")
        workflow_io.save_workflow(engine, name="wf", dna="ATGGAA", uniprot_accession="P0")
        workflows = workflow_io.list_workflows(engine)
        assert len(workflows) == 1
        wf = workflow_io.load_workflow(engine, "wf")
        assert wf is not None
        assert wf.dna == "ATGGAA"
        assert wf.uniprot_accession == "P0"
        assert wf.pdb_code is None  # overwritten to None by the second save

    def test_list_is_newest_first(self, engine: Engine) -> None:
        import time

        workflow_io.save_workflow(engine, name="first", dna="ATG")
        time.sleep(0.01)
        workflow_io.save_workflow(engine, name="second", dna="ATG")
        names = [wf.name for wf in workflow_io.list_workflows(engine)]
        assert names == ["second", "first"]

    def test_get_by_id(self, engine: Engine) -> None:
        saved = workflow_io.save_workflow(engine, name="byid", dna="ATG")
        fetched = workflow_io.get_workflow(engine, saved.id)  # type: ignore[arg-type]
        assert fetched is not None
        assert fetched.name == "byid"
        assert workflow_io.get_workflow(engine, 999999) is None

    def test_delete(self, engine: Engine) -> None:
        workflow_io.save_workflow(engine, name="del", dna="ATG")
        assert workflow_io.delete_workflow(engine, "del") is True
        assert workflow_io.delete_workflow(engine, "del") is False
        assert workflow_io.list_workflows(engine) == []

    def test_unique_workflow_name(self, engine: Engine) -> None:
        workflow_io.save_workflow(engine, name="dup", dna="ATG")
        assert workflow_io.unique_workflow_name(engine, "dup") == "dup-2"
        workflow_io.save_workflow(engine, name="dup-2", dna="ATG")
        assert workflow_io.unique_workflow_name(engine, "dup") == "dup-3"
        assert workflow_io.unique_workflow_name(engine, "fresh") == "fresh"

    def test_payload_reconstructs_protocol(self, engine: Engine) -> None:
        protocol = _sample_protocol()
        workflow_io.save_workflow(
            engine,
            name="roundtrip",
            dna="ATGAAATAG",
            mutations="N123G,L58A",
            variant_prefix="3FCR-",
            protocol=protocol,
            html="<html>doc</html>",
        )
        wf = workflow_io.load_workflow(engine, "roundtrip")
        assert wf is not None
        payload = workflow_io.workflow_payload(wf)
        assert payload["dna"] == "ATGAAATAG"
        assert payload["mutations"] == "N123G,L58A"
        assert payload["html"] == "<html>doc</html>"
        assert payload["protocol"] is not None
        rebuilt = payload["protocol"]
        assert rebuilt.variant_prefix == "3FCR-"
        assert rebuilt.final_variants[0].label == "3FCR-A"
        assert rebuilt.final_variants[0].mutations == ["N123G", "L58A"]
        assert rebuilt.reaction_count == 1

    def test_payload_without_protocol(self, engine: Engine) -> None:
        workflow_io.save_workflow(engine, name="noprot", dna="ATG")
        wf = workflow_io.load_workflow(engine, "noprot")
        assert wf is not None
        payload = workflow_io.workflow_payload(wf)
        assert payload["protocol"] is None
        assert payload["html"] is None

    def test_payload_tolerates_corrupt_json(self, engine: Engine) -> None:
        workflow_io.save_workflow(engine, name="corrupt", dna="ATG")
        # Corrupt the stored JSON directly; the payload must degrade to None.
        with engine.begin() as conn:
            conn.execute(text("UPDATE workflow SET protocol_json = '{not valid json' WHERE name = 'corrupt'"))
        wf = workflow_io.load_workflow(engine, "corrupt")
        assert wf is not None
        payload = workflow_io.workflow_payload(wf)
        assert payload["protocol"] is None


class TestDbModel:
    def test_variant_base_sequence_has_provenance_columns(self, engine: Engine) -> None:
        from sqlmodel import Session

        with Session(engine) as session:
            seq = VariantBaseSequence(name="variant_base", dna="ATG", pdb_code="4HHB", uniprot_accession="P68871")
            session.add(seq)
            session.commit()
        with Session(engine) as session:
            fetched = session.get(VariantBaseSequence, 1)
            assert fetched is not None
            assert fetched.pdb_code == "4HHB"
            assert fetched.uniprot_accession == "P68871"

    def test_workflow_table_exists(self, engine: Engine) -> None:
        with engine.connect() as conn:
            tables = {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()}
        assert "workflow" in tables

    def test_old_schema_migrates_provenance_columns(self, tmp_path: Path) -> None:
        """A pre-existing DB (no provenance columns, no workflow table) is migrated."""
        import sqlite3

        db_file = tmp_path / "old.db"
        con = sqlite3.connect(db_file)
        con.executescript(
            """
            CREATE TABLE variant (
                id INTEGER NOT NULL PRIMARY KEY, created_at DATETIME NOT NULL,
                modified_at DATETIME, label VARCHAR NOT NULL,
                mutations VARCHAR NOT NULL, dna VARCHAR, variant_base_label VARCHAR);
            CREATE TABLE variantbasesequence (
                id INTEGER NOT NULL PRIMARY KEY, created_at DATETIME NOT NULL,
                modified_at DATETIME, name VARCHAR NOT NULL, dna VARCHAR, protein VARCHAR);
            """
        )
        con.commit()
        con.close()

        migrated = get_engine(db_file)
        with migrated.connect() as conn:
            tables = {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()}
            variant_base_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(variantbasesequence)")).fetchall()}
            variant_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(variant)")).fetchall()}
        assert "workflow" in tables
        assert {"pdb_code", "uniprot_accession"} <= variant_base_cols
        # The variant table gains the project + parent (mutagenesis-tree) columns.
        assert {"project", "parent"} <= variant_cols
        migrated.dispose()

    def test_old_vector_terminology_migrates_to_plasmid(self, tmp_path: Path) -> None:
        """A pre-existing DB using 'vector' terminology is migrated to 'plasmid'."""
        import sqlite3

        db_file = tmp_path / "old.db"
        con = sqlite3.connect(db_file)
        con.executescript(
            """
            CREATE TABLE variantbasesequence (
                id INTEGER NOT NULL PRIMARY KEY, created_at DATETIME NOT NULL,
                modified_at DATETIME, name VARCHAR NOT NULL, dna VARCHAR,
                protein VARCHAR, role VARCHAR, description VARCHAR, vector_meta VARCHAR);
            """
        )
        # A stored plasmid construct using the old "vector" terminology.
        con.execute(
            "INSERT INTO variantbasesequence (name, dna, created_at, role, description, vector_meta) "
            "VALUES (?, ?, CURRENT_TIMESTAMP, ?, ?, ?)",
            ("pTEST_gene1", "ATGGGGAATAG", "vector", "Full-length vector pTEST", '{"insertion_position": 20}'),
        )
        con.commit()
        con.close()

        migrated = get_engine(db_file)
        with migrated.connect() as conn:
            role = conn.execute(text("SELECT role FROM variantbasesequence WHERE name = 'pTEST_gene1'")).scalar()
            query = text("SELECT plasmid_meta FROM variantbasesequence WHERE name = 'pTEST_gene1'")
            meta = conn.execute(query).scalar()
        # The role value is renamed and the vector_meta data is carried across.
        assert role == "plasmid"
        assert meta == '{"insertion_position": 20}'
        migrated.dispose()

    def test_default_db_path_env_override(self, tmp_path: Path, monkeypatch) -> None:
        from primut.io import db as db_module

        monkeypatch.setenv(db_module.DB_PATH_ENV_VAR, str(tmp_path / "override.db"))
        assert db_module._default_db_path() == tmp_path / "override.db"
        monkeypatch.delenv(db_module.DB_PATH_ENV_VAR)
        assert db_module._default_db_path() == Path.home() / ".primut" / "primut.db"

    def test_workflow_model_fields(self) -> None:
        """The Workflow model exposes the provenance + result fields."""
        fields = set(Workflow.model_fields)
        assert {"dna", "protein", "pdb_code", "uniprot_accession", "mutations", "protocol_json", "html"} <= fields
