"""High-level operations on saved wild-type sequences (SQLModel-backed)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.engine import Engine
from sqlmodel import select

from primut.io.db import WildtypeSequence, get_session

#: In-memory undo stack of WT-sequence snapshots (name → (dna, protein)).
_undo_stack: list[dict[str, tuple[str | None, str | None]]] = []


def load_wt_sequences(engine: Engine) -> list[WildtypeSequence]:
    """
    Return all saved wild-type sequences.

    :param engine: the database engine.
    :return: the list of :class:`WildtypeSequence` records.
    """
    with get_session(engine) as session:
        return list(session.exec(select(WildtypeSequence)).all())


def get_wt_sequence(engine: Engine, name: str) -> WildtypeSequence | None:
    """
    Fetch a single WT sequence by name.

    :param engine: the database engine.
    :param name: the sequence name.
    :return: the :class:`WildtypeSequence`, or ``None`` if not found.
    """
    with get_session(engine) as session:
        return session.exec(select(WildtypeSequence).where(WildtypeSequence.name == name)).first()


def add_wt_sequence(engine: Engine, name: str, dna: str, protein: str | None = None) -> WildtypeSequence:
    """
    Insert a new WT sequence.

    :param engine: the database engine.
    :param name: the unique sequence name.
    :param dna: the DNA sequence.
    :param protein: optional protein sequence.
    :return: the new :class:`WildtypeSequence`.
    """
    with get_session(engine) as session:
        seq = WildtypeSequence(name=name, dna=dna, protein=protein)
        session.add(seq)
        session.flush()
        return seq


def add_plasmid_construct(
    engine: Engine,
    name: str,
    construct_dna: str,
    *,
    description: str = "",
    plasmid_meta: str = "",
    protein: str | None = None,
) -> WildtypeSequence:
    """
    Store a plasmid construct (a plasmid with a gene inserted) as a DNA sequence.

    The construct is saved in the DNA sequence table with ``role="plasmid"`` so it
    appears in the sequence databank and can be re-opened full-screen. The compact
    ``plasmid_meta`` JSON (insertion position, gene, plasmid name, …) is stored so
    the plasmid map can be re-rendered.

    :param engine: the database engine.
    :param name: the unique construct name.
    :param construct_dna: the full construct DNA (plasmid + inserted gene).
    :param description: a human-readable description.
    :param plasmid_meta: compact JSON metadata for re-rendering the plasmid map.
    :param protein: optional translated protein.
    :return: the new :class:`WildtypeSequence`.
    """
    from primut.io.db import ROLE_PLASMID

    with get_session(engine) as session:
        seq = WildtypeSequence(
            name=name,
            dna=construct_dna,
            protein=protein,
            role=ROLE_PLASMID,
            description=description,
            plasmid_meta=plasmid_meta,
        )
        session.add(seq)
        session.flush()
        return seq


def list_plasmid_constructs(engine: Engine) -> list[WildtypeSequence]:
    """
    Return all saved plasmid constructs (``role="plasmid"``), ordered by name.

    :param engine: the database engine.
    :return: the plasmid-construct :class:`WildtypeSequence` records.
    """
    from primut.io.db import ROLE_PLASMID

    with get_session(engine) as session:
        rows = session.exec(select(WildtypeSequence).where(WildtypeSequence.role == ROLE_PLASMID)).all()
    return sorted(rows, key=lambda s: s.name)


def update_wt_sequence(
    engine: Engine, name: str, dna: str | None = None, protein: str | None = None
) -> WildtypeSequence | None:
    """
    Update an existing WT sequence (only non-``None`` arguments are changed).

    :param engine: the database engine.
    :param name: the sequence name.
    :param dna: new DNA sequence, or ``None`` to keep.
    :param protein: new protein sequence, or ``None`` to keep.
    :return: the updated record, or ``None`` if not found.
    """
    with get_session(engine) as session:
        seq = session.exec(select(WildtypeSequence).where(WildtypeSequence.name == name)).first()
        if seq is None:
            return None
        if dna is not None:
            seq.dna = dna
        if protein is not None:
            seq.protein = protein
        seq.modified_at = datetime.now()
        session.add(seq)
        return seq


def delete_wt_sequence(engine: Engine, name: str) -> bool:
    """
    Delete a WT sequence by name.

    :param engine: the database engine.
    :param name: the sequence name.
    :return: ``True`` if a row was deleted.
    """
    with get_session(engine) as session:
        seq = session.exec(select(WildtypeSequence).where(WildtypeSequence.name == name)).first()
        if seq is None:
            return False
        session.delete(seq)
        return True


def push_undo(engine: Engine, state: dict[str, tuple[str | None, str | None]]) -> None:
    """
    Push a WT-sequence snapshot onto the in-memory undo stack.

    :param engine: the database engine.
    :param state: the snapshot (name → (dna, protein)) to push.
    """
    _undo_stack.append(state)


def apply_undo(engine: Engine) -> dict[str, tuple[str | None, str | None]] | None:
    """
    Pop and restore the most recent WT-sequence snapshot.

    :param engine: the database engine.
    :return: the restored snapshot, or ``None`` if the stack is empty.
    """
    if not _undo_stack:
        return None
    state = _undo_stack.pop()
    with get_session(engine) as session:
        for seq in session.exec(select(WildtypeSequence)).all():
            session.delete(seq)
        session.flush()
        for name, (dna, protein) in state.items():
            session.add(WildtypeSequence(name=name, dna=dna, protein=protein))
    return state
