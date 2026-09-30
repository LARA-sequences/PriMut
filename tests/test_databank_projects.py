"""Tests for the variant-databank project grouping (data model + I/O)."""

from __future__ import annotations

from sqlalchemy.engine import Engine

from primut.io import databank_io


def test_add_variant_stores_project(engine: Engine) -> None:
    """add_variant persists the project name on the Variant row."""
    variant = databank_io.add_variant(engine, "P1-01", "K2N", dna="ATG", variant_base_label="P1", project="Alpha")
    assert variant.project == "Alpha"
    fetched = databank_io.get_variant(engine, "P1-01")
    assert fetched is not None
    assert fetched.project == "Alpha"


def test_add_variant_project_defaults_none(engine: Engine) -> None:
    """Variants added without a project have project=None."""
    variant = databank_io.add_variant(engine, "P1-02", "K2N", dna="ATG")
    assert variant.project is None


def test_update_variant_project(engine: Engine) -> None:
    """update_variant can change the project (and leaves it when None)."""
    databank_io.add_variant(engine, "P1-03", "K2N", project="Alpha")
    updated = databank_io.update_variant(engine, "P1-03", project="Beta")
    assert updated is not None
    assert updated.project == "Beta"
    # Passing project=None keeps the existing value.
    databank_io.update_variant(engine, "P1-03", mutations="L3A")
    assert databank_io.get_variant(engine, "P1-03").project == "Beta"


def test_list_projects_counts(engine: Engine) -> None:
    """list_projects groups variants by project with counts, sorted by name."""
    databank_io.add_variant(engine, "A-01", "K2N", project="Alpha")
    databank_io.add_variant(engine, "A-02", "L3A", project="Alpha")
    databank_io.add_variant(engine, "B-01", "K2N", project="Beta")
    databank_io.add_variant(engine, "U-01", "K2N")  # unassigned
    projects = databank_io.list_projects(engine)
    assert projects == [("", 1), ("Alpha", 2), ("Beta", 1)]


def test_list_projects_empty(engine: Engine) -> None:
    """An empty databank has no projects."""
    assert databank_io.list_projects(engine) == []


def test_variants_for_project(engine: Engine) -> None:
    """variants_for_project returns only that project's variants, by label."""
    databank_io.add_variant(engine, "A-02", "L3A", project="Alpha")
    databank_io.add_variant(engine, "A-01", "K2N", project="Alpha")
    databank_io.add_variant(engine, "B-01", "K2N", project="Beta")
    rows = databank_io.variants_for_project(engine, "Alpha")
    assert [v.label for v in rows] == ["A-01", "A-02"]


def test_variants_for_project_unassigned(engine: Engine) -> None:
    """An empty-string project matches the unassigned (None/empty) variants."""
    databank_io.add_variant(engine, "U-01", "K2N")
    databank_io.add_variant(engine, "U-02", "L3A", project="")
    databank_io.add_variant(engine, "A-01", "K2N", project="Alpha")
    rows = databank_io.variants_for_project(engine, "")
    assert {v.label for v in rows} == {"U-01", "U-02"}
