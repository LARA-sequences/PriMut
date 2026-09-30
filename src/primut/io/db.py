"""
SQLModel ORM layer for PriMut's persistent databank, WT sequences, and workflows.

All persistence goes through SQLModel over SQLite (the stdlib ``sqlite3``
driver). Three table models — :class:`Variant`, :class:`WildtypeSequence`, and
:class:`Workflow` — share the common :class:`_RecordBase` base (id, created_at,
modified_at). :class:`WildtypeSequence` and :class:`Workflow` both record the
PDB and UniProt identifiers of the source sequence so the provenance of a
sequence is preserved.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from sqlalchemy.engine import Connection, Engine
from sqlmodel import Field, Session, SQLModel, create_engine

#: Environment variable that overrides the default database path.
DB_PATH_ENV_VAR = "PRIMUT_DB_PATH"

#: Role values for a saved DNA sequence (``WildtypeSequence.role``).
#: A sequence is not always a "wild-type protein template" — it can be a plasmid
#: (possibly with a gene inserted), a coding-dna-sequence, or a primer.
ROLE_WILDTYPE = "wildtype"
ROLE_PLASMID = "plasmid"
ROLE_CDS = "coding_dna_sequence"
ROLE_PRIMER = "primer"

#: All valid role values (for validation / UI dropdowns).
SEQUENCE_ROLES: tuple[str, ...] = (ROLE_WILDTYPE, ROLE_PLASMID, ROLE_CDS, ROLE_PRIMER)


def _default_db_path() -> Path:
    """
    Return the default database path.

    Defaults to ``~/.primut/primut.db`` unless the :data:`DB_PATH_ENV_VAR`
    environment variable (``PRIMUT_DB_PATH``) is set, in which case that path is
    used. The override lets tests (and deployments) point the app at a writable
    location without code changes.

    :return: the resolved default database path.
    """
    override = os.environ.get(DB_PATH_ENV_VAR)
    if override:
        return Path(override)
    return Path.home() / ".primut" / "primut.db"


class _RecordBase(SQLModel):
    """Common audit fields shared by all persisted records."""

    id: int | None = Field(default=None, primary_key=True)
    created_at: datetime = Field(default_factory=datetime.now)
    modified_at: datetime | None = Field(default=None)


class Variant(_RecordBase, table=True):
    """A saved variant in the persistent databank."""

    label: str = Field(index=True, unique=True)
    mutations: str = Field(default="", index=True)
    dna: str | None = Field(default=None)
    wt_label: str | None = Field(default=None)
    #: The project this variant belongs to (entered on the New Project page).
    project: str | None = Field(default=None, index=True)
    #: The label of the parent variant this one was generated from (the template it
    #: was mutated from). Records the mutagenesis tree so a corrected strategy is
    #: traceable: how each construct was generated and where it branches.
    parent: str | None = Field(default=None, index=True)


class WildtypeSequence(_RecordBase, table=True):
    """A saved DNA sequence (wild-type, plasmid, CDS, or primer)."""

    name: str = Field(index=True, unique=True)
    dna: str | None = Field(default=None)
    protein: str | None = Field(default=None)
    pdb_code: str | None = Field(default=None, index=True)
    uniprot_accession: str | None = Field(default=None, index=True)
    #: The role of this sequence (wildtype / plasmid / coding_dna_sequence / primer).
    role: str = Field(default=ROLE_WILDTYPE, index=True)
    #: A human-readable description (e.g. "Full-length plasmid P containing the WT gene X").
    description: str = Field(default="")
    #: Compact JSON metadata for a plasmid construct (insertion position, gene, …)
    #: so the plasmid can be re-rendered full-screen. Empty for non-plasmid rows.
    plasmid_meta: str = Field(default="")


class Workflow(_RecordBase, table=True):
    """
    A saved, persistent mutagenesis workflow.

    Stores the full input (sequence, its PDB/UniProt identifiers, mutations and
    parameters) together with the generated :class:`~primut.protocol_model.Protocol`
    (as JSON) and the rendered HTML, so a workflow can be recalled and its
    protocol re-displayed without re-running.
    """

    name: str = Field(index=True, unique=True)
    dna: str | None = Field(default=None)
    protein: str | None = Field(default=None)
    pdb_code: str | None = Field(default=None, index=True)
    uniprot_accession: str | None = Field(default=None, index=True)
    mutations: str | None = Field(default=None)
    variant_prefix: str = Field(default="")
    max_mutations_per_step: int = Field(default=1)
    protocol_mode: str = Field(default="standard")
    protocol_json: str | None = Field(default=None)
    html: str | None = Field(default=None)


#: (table, (column, sqlite type)) pairs added to pre-existing databases.
_MIGRATIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "WildtypeSequence": (
        ("pdb_code", "VARCHAR"),
        ("uniprot_accession", "VARCHAR"),
        ("role", "VARCHAR"),
        ("description", "VARCHAR"),
        ("plasmid_meta", "VARCHAR"),
    ),
    "Variant": (("project", "VARCHAR"), ("parent", "VARCHAR")),
}


def _ensure_columns(engine: Engine) -> None:
    """
    Add any missing columns to pre-existing tables (lightweight SQLite migration).

    :meth:`sqlmodel.SQLModel.metadata.create_all` creates missing *tables* but never
    adds columns to tables that already exist. Existing databases therefore need
    the new provenance columns added explicitly, so we ``ALTER TABLE`` any that
    are absent.

    :param engine: the engine whose schema to check.
    """
    from sqlalchemy import text

    with engine.begin() as conn:
        for table, columns in _MIGRATIONS.items():
            rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
            existing = {row[1] for row in rows}
            for column, column_type in columns:
                if column not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {column_type}"))
        _migrate_plasmid_terminology(conn)


def _migrate_plasmid_terminology(conn: Connection) -> None:
    """
    Migrate pre-existing databases from the old "vector" terminology to "plasmid".

    Two things are stored that referenced "vector":

    - the ``WildtypeSequence.role`` value (``"vector"`` → ``"plasmid"``), and
    - the ``vector_meta`` column (renamed to ``plasmid_meta``), whose data is
      copied across so a stored plasmid construct keeps its re-render metadata.

    :param conn: a SQLAlchemy connection inside an open transaction.
    :return: None.
    """
    from sqlalchemy import text

    wt_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(wildtypesequence)")).fetchall()}
    if "vector_meta" in wt_cols and "plasmid_meta" in wt_cols:
        conn.execute(
            text(
                "UPDATE wildtypesequence SET plasmid_meta = COALESCE(NULLIF(vector_meta, ''), '') "
                "WHERE plasmid_meta IS NULL OR plasmid_meta = ''"
            )
        )
    if "role" in wt_cols:
        conn.execute(text("UPDATE wildtypesequence SET role = 'plasmid' WHERE role = 'vector'"))


def get_engine(db_path: Path | str | None = None) -> Engine:
    """
    Create (or reuse) the SQLite engine for the given database path.

    :param db_path: the database file path; defaults to ``~/.primut/primut.db``.
    :return: a configured SQLAlchemy engine.
    """
    path = Path(db_path) if db_path else _default_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{path}")
    SQLModel.metadata.create_all(engine)
    _ensure_columns(engine)
    return engine


@contextmanager
def get_session(engine: Engine) -> Iterator[Session]:
    """
    Provide a transactional database session.

    Commits on success and rolls back on error, always closing the session.

    :param engine: the engine to use.
    :yield: an open :class:`~sqlmodel.Session`.
    """
    with Session(engine, expire_on_commit=False) as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
