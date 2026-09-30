"""High-level operations on the variant databank (SQLModel-backed)."""

from __future__ import annotations

from datetime import datetime
from typing import cast

from sqlalchemy.engine import Engine
from sqlmodel import select

from primut.io.db import Variant, get_session

#: In-memory undo stack of databank snapshots (label → mutations).
_undo_stack: list[dict[str, str]] = []


def load_databank(engine: Engine) -> dict[str, str]:
    """
    Load the entire databank as a mapping of label → mutation string.

    :param engine: the database engine.
    :return: ``{label: mutations}``.
    """
    with get_session(engine) as session:
        rows = session.exec(select(Variant)).all()
        return {row.label: row.mutations for row in rows}


def get_variant(engine: Engine, label: str) -> Variant | None:
    """
    Fetch a single variant by label.

    :param engine: the database engine.
    :param label: the variant label.
    :return: the :class:`Variant`, or ``None`` if not found.
    """
    with get_session(engine) as session:
        return session.exec(select(Variant).where(Variant.label == label)).first()


def search_variants(engine: Engine, query: str, mutation_count: int | None = None) -> list[Variant]:
    """
    Search variants by a label substring and/or exact mutation count.

    :param engine: the database engine.
    :param query: substring to match against the label (``""`` matches all).
    :param mutation_count: if given, only return variants with this many mutations.
    :return: matching :class:`Variant` records.
    """
    with get_session(engine) as session:
        statement = select(Variant)
        if query:
            from sqlalchemy import Column

            label_column = cast("Column[str]", Variant.label)
            statement = statement.where(label_column.ilike(f"%{query}%"))
        rows = list(session.exec(statement).all())
        if mutation_count is not None:
            rows = [r for r in rows if _mutation_count(r.mutations) == mutation_count]
        return rows


def _mutation_count(mutations: str) -> int:
    """Return the number of comma-separated mutations in a mutation string."""
    if not mutations:
        return 0
    return len([m for m in mutations.split(",") if m.strip()])


def add_variant(
    engine: Engine,
    label: str,
    mutations: str,
    dna: str | None = None,
    variant_base_label: str | None = None,
    project: str | None = None,
    parent: str | None = None,
) -> Variant:
    """
    Insert a new variant into the databank.

    :param engine: the database engine.
    :param label: the unique variant label.
    :param mutations: comma-joined mutation string.
    :param dna: optional DNA sequence.
    :param variant_base_label: optional label of the parent Variant base sequence.
    :param project: optional project name this variant belongs to.
    :param parent: optional label of the parent variant this one was generated
        from (records the mutagenesis tree for traceability).
    :return: the new :class:`Variant`.
    """
    with get_session(engine) as session:
        variant = Variant(
            label=label,
            mutations=mutations,
            dna=dna,
            variant_base_label=variant_base_label,
            project=project,
            parent=parent,
        )
        session.add(variant)
        session.flush()
        return variant


def update_variant(
    engine: Engine,
    label: str,
    mutations: str | None = None,
    dna: str | None = None,
    variant_base_label: str | None = None,
    project: str | None = None,
    parent: str | None = None,
) -> Variant | None:
    """
    Update an existing variant's fields (only non-``None`` arguments are changed).

    :param engine: the database engine.
    :param label: the variant label.
    :param mutations: new mutation string, or ``None`` to keep.
    :param dna: new DNA sequence, or ``None`` to keep.
    :param variant_base_label: new Variant base label, or ``None`` to keep.
    :param project: new project name, or ``None`` to keep.
    :param parent: new parent-variant label, or ``None`` to keep.
    :return: the updated :class:`Variant`, or ``None`` if not found.
    """
    with get_session(engine) as session:
        variant = session.exec(select(Variant).where(Variant.label == label)).first()
        if variant is None:
            return None
        if mutations is not None:
            variant.mutations = mutations
        if dna is not None:
            variant.dna = dna
        if variant_base_label is not None:
            variant.variant_base_label = variant_base_label
        if project is not None:
            variant.project = project
        if parent is not None:
            variant.parent = parent
        variant.modified_at = datetime.now()
        session.add(variant)
        return variant


def list_projects(engine: Engine) -> list[tuple[str, int]]:
    """
    List the distinct projects in the databank with their variant counts.

    Variants without a project are grouped under an empty string (``""``), which
    callers may present as "Unassigned".

    :param engine: the database engine.
    :return: a list of ``(project, variant_count)`` tuples, ordered by project name.
    """
    with get_session(engine) as session:
        rows = session.exec(select(Variant.project, Variant.label)).all()
        counts: dict[str, int] = {}
        for project, _label in rows:
            key = project or ""
            counts[key] = counts.get(key, 0) + 1
    return sorted(counts.items())


def project_summaries(engine: Engine) -> list[dict[str, object]]:
    """
    Summarise each project for the project-selection view.

    For every project (and the unassigned group) this returns a dict with:
    ``name`` (the project label, or ``""`` for unassigned), ``variants`` (the
    number of variants), ``mutations`` (the total number of individual mutations
    across the project's variants), ``source`` (the most common Variant base label, e.g. a
    PDB / UniProt identifier, or ``""``), and ``updated`` (the newest variant's
    ``created_at``).

    :param engine: the database engine.
    :return: one summary dict per project, ordered by ``updated`` (newest first).
    """
    with get_session(engine) as session:
        variants = session.exec(select(Variant)).all()
    grouped: dict[str, list[Variant]] = {}
    for variant in variants:
        grouped.setdefault(variant.project or "", []).append(variant)
    summaries: list[dict[str, object]] = []
    for name, members in grouped.items():
        # The most common Variant base label (the sequence source) across the project.
        variant_base_labels = [v.variant_base_label for v in members if v.variant_base_label]
        source = max(set(variant_base_labels), key=variant_base_labels.count) if variant_base_labels else ""
        mutation_total = sum(len([m for m in (v.mutations or "").split(",") if m.strip()]) for v in members)
        updated = max((v.created_at for v in members), default=datetime.min)
        summaries.append(
            {"name": name, "variants": len(members), "mutations": mutation_total, "source": source, "updated": updated}
        )
    summaries.sort(key=lambda s: cast("datetime", s["updated"]), reverse=True)
    return summaries


def latest_project(engine: Engine) -> str | None:
    """
    Return the most recently added project (by its newest variant).

    The project whose most recently created variant is the overall newest is
    returned, so the databank can open the "latest project" at startup.

    :param engine: the database engine.
    :return: the project name, or ``None`` if the databank is empty.
    """
    from sqlalchemy import Column, func

    project_column = cast("Column[str | None]", Variant.project)
    with get_session(engine) as session:
        row = session.exec(
            select(Variant.project, func.max(Variant.created_at))
            .where(project_column.is_not(None))
            .group_by(Variant.project)
            .order_by(func.max(Variant.created_at).desc())
        ).first()
    if row is None:
        return None
    project = row[0]
    return project or None


def variants_for_project(engine: Engine, project: str) -> list[Variant]:
    """
    Return the variants belonging to a project, ordered by label.

    :param engine: the database engine.
    :param project: the project name (an empty string matches unassigned variants).
    :return: the matching :class:`Variant` records.
    """
    with get_session(engine) as session:
        if project:
            rows = session.exec(select(Variant).where(Variant.project == project)).all()
        else:
            from sqlalchemy import Column, or_

            project_column = cast("Column[str | None]", Variant.project)
            rows = session.exec(select(Variant).where(or_(project_column.is_(None), project_column == ""))).all()
        return sorted(rows, key=lambda v: v.label)


def delete_variants(engine: Engine, labels: list[str]) -> int:
    """
    Delete variants by label.

    :param engine: the database engine.
    :param labels: the labels to delete.
    :return: the number of rows deleted.
    """
    with get_session(engine) as session:
        deleted = 0
        for label in labels:
            variant = session.exec(select(Variant).where(Variant.label == label)).first()
            if variant is not None:
                session.delete(variant)
                deleted += 1
        return deleted


def push_undo(engine: Engine, state: dict[str, str]) -> None:
    """
    Push a databank snapshot onto the in-memory undo stack.

    :param engine: the database engine.
    :param state: the snapshot (label → mutations) to push.
    """
    _undo_stack.append(state)


def apply_undo(engine: Engine) -> dict[str, str] | None:
    """
    Pop and restore the most recent databank snapshot.

    :param engine: the database engine.
    :return: the restored snapshot, or ``None`` if the stack is empty.
    """
    if not _undo_stack:
        return None
    state = _undo_stack.pop()
    # Restore: replace the whole databank with the snapshot.
    with get_session(engine) as session:
        for variant in session.exec(select(Variant)).all():
            session.delete(variant)
        session.flush()
        for label, mutations in state.items():
            session.add(Variant(label=label, mutations=mutations))
    return state
