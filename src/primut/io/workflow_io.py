"""
High-level operations on saved mutagenesis workflows (SQLModel-backed).

A *workflow* captures the complete input of a run (the variant base sequence and
its PDB/UniProt provenance, the target mutations, and the parameters) together
with the generated :class:`~primut.protocol_model.Protocol` (serialised as JSON)
and the rendered HTML. Workflows are persisted in SQLite so a run can be
recalled — its inputs restored and its protocol re-displayed — without
re-running the planner.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy.engine import Engine
from sqlmodel import select

from primut.io.db import Workflow, get_session
from primut.protocol_model import Protocol, from_dict


def list_workflows(engine: Engine) -> list[Workflow]:
    """
    Return all saved workflows, most recently created first.

    :param engine: the database engine.
    :return: the list of :class:`Workflow` records (newest first).
    """
    with get_session(engine) as session:
        workflows = list(session.exec(select(Workflow)).all())
    return sorted(workflows, key=lambda workflow: workflow.created_at, reverse=True)


def load_workflow(engine: Engine, name: str) -> Workflow | None:
    """
    Fetch a single saved workflow by name.

    :param engine: the database engine.
    :param name: the workflow name.
    :return: the :class:`Workflow`, or ``None`` if not found.
    """
    with get_session(engine) as session:
        return session.exec(select(Workflow).where(Workflow.name == name)).first()


def get_workflow(engine: Engine, workflow_id: int) -> Workflow | None:
    """
    Fetch a single saved workflow by its primary key.

    :param engine: the database engine.
    :param workflow_id: the workflow id.
    :return: the :class:`Workflow`, or ``None`` if not found.
    """
    with get_session(engine) as session:
        return session.get(Workflow, workflow_id)


def unique_workflow_name(engine: Engine, base: str) -> str:
    """
    Derive a unique workflow name from a base name.

    If the base is already taken, a numeric suffix (``-2``, ``-3``, …) is
    appended until the name is free.

    :param engine: the database engine.
    :param base: the preferred (already sanitised) name.
    :return: a name not currently in use.
    """
    name = base
    counter = 2
    while load_workflow(engine, name) is not None:
        name = f"{base}-{counter}"
        counter += 1
    return name


def save_workflow(
    engine: Engine,
    *,
    name: str,
    dna: str | None = None,
    protein: str | None = None,
    pdb_code: str | None = None,
    uniprot_accession: str | None = None,
    mutations: str | None = None,
    variant_prefix: str = "",
    max_mutations_per_step: int = 1,
    protocol_mode: str = "standard",
    protocol: Protocol | None = None,
    html: str | None = None,
) -> Workflow:
    """
    Save (or update) a workflow.

    An existing workflow with the same name is updated in place; otherwise a new
    record is created. The protocol is stored as JSON and the rendered HTML is
    stored verbatim so both can be recalled without re-running.

    :param engine: the database engine.
    :param name: the unique workflow name.
    :param dna: the variant base DNA sequence.
    :param protein: the variant base protein sequence (may differ from ``dna``).
    :param pdb_code: the PDB identifier the sequence was fetched from, if any.
    :param uniprot_accession: the UniProt accession the sequence was fetched from.
    :param mutations: the target mutations (one variant per line, comma-separated).
    :param variant_prefix: the variant label prefix.
    :param max_mutations_per_step: the maximum mutations per planning step.
    :param protocol_mode: the protocol mode (``standard`` / ``colony_based``).
    :param protocol: the generated protocol (serialised to JSON), or ``None``.
    :param html: the rendered HTML protocol, or ``None``.
    :return: the saved :class:`Workflow` record.
    """
    protocol_json = protocol.to_json() if protocol is not None else None
    with get_session(engine) as session:
        workflow = session.exec(select(Workflow).where(Workflow.name == name)).first()
        if workflow is None:
            workflow = Workflow(name=name)
            session.add(workflow)
        workflow.dna = dna
        workflow.protein = protein
        workflow.pdb_code = pdb_code
        workflow.uniprot_accession = uniprot_accession
        workflow.mutations = mutations
        workflow.variant_prefix = variant_prefix
        workflow.max_mutations_per_step = max_mutations_per_step
        workflow.protocol_mode = protocol_mode
        workflow.protocol_json = protocol_json
        workflow.html = html
        workflow.modified_at = datetime.now()
        session.flush()
        return workflow


def delete_workflow(engine: Engine, name: str) -> bool:
    """
    Delete a saved workflow by name.

    :param engine: the database engine.
    :param name: the workflow name.
    :return: ``True`` if a row was deleted.
    """
    with get_session(engine) as session:
        workflow = session.exec(select(Workflow).where(Workflow.name == name)).first()
        if workflow is None:
            return False
        session.delete(workflow)
        return True


def workflow_payload(workflow: Workflow) -> dict[str, Any]:
    """
    Expand a saved workflow into a recallable payload.

    :param workflow: the :class:`Workflow` record to expand.
    :return: a dictionary with the input fields, the reconstructed
        :class:`~primut.protocol_model.Protocol` (or ``None``), and the HTML
        (or ``None``).
    """
    protocol: Protocol | None = None
    if workflow.protocol_json:
        try:
            protocol = from_dict(json.loads(workflow.protocol_json))
        except (ValueError, KeyError, TypeError):
            protocol = None
    return {
        "name": workflow.name,
        "dna": workflow.dna,
        "protein": workflow.protein,
        "pdb_code": workflow.pdb_code,
        "uniprot_accession": workflow.uniprot_accession,
        "mutations": workflow.mutations,
        "variant_prefix": workflow.variant_prefix,
        "max_mutations_per_step": workflow.max_mutations_per_step,
        "protocol_mode": workflow.protocol_mode,
        "protocol": protocol,
        "html": workflow.html,
    }
