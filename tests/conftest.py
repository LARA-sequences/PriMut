"""Shared pytest fixtures for the PriMut test suite."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest
from sqlalchemy.engine import Engine

from primut.core.sequence import GENETIC_CODE
from primut.io.db import get_engine


def pytest_configure() -> None:
    """Force Qt onto the offscreen platform so GUI tests run headless."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    # Point the app's default database at a writable location for the whole
    # session. In sandboxed/CI environments the user's home directory (the
    # default ``~/.primut/primut.db``) may be read-only, which would make the
    # app's schema creation fail at construction time.
    if not os.environ.get("PRIMUT_DB_PATH"):
        os.environ["PRIMUT_DB_PATH"] = str(Path(tempfile.mkdtemp(prefix="primut_test_")) / "primut.db")


def _make_template(flank: str = "AGCTAGCTAGCTAGCTAGCTAGCTAGCTAG") -> str:
    """Build a valid template: flank + ATG + sense codons + stop + flank."""
    sense = ["AAG", "CTT", "CTA", "CGA", "GTT", "GAG", "AGC"]
    cds = "ATG" + "".join(sense) + "TAA"
    return flank + cds + flank


@pytest.fixture(scope="session")
def template_dna() -> str:
    """A valid Variant base template sequence (30 bp flanks + CDS + stop)."""
    return _make_template()


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    """A fresh SQLite engine (isolated per test)."""
    return get_engine(tmp_path / "test.db")


@pytest.fixture
def sample_mutations() -> list[str]:
    """A small list of mutation strings for the session template."""
    return ["K2N", "L3A"]


def codon_at(template: str, position: int, flank_size: int = 30) -> str:
    """Return the codon at a 1-based coding position."""
    start = (position - 1 + flank_size // 3) * 3
    return template[start : start + 3]


def aa_at(template: str, position: int, flank_size: int = 30) -> str:
    """Return the variant base amino acid at a 1-based coding position."""
    return GENETIC_CODE.get(codon_at(template, position, flank_size), "X")
