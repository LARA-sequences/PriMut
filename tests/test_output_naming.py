"""Tests for the output-file naming (``YYYYMMDD_<prefix>_<base>``)."""

from __future__ import annotations

from datetime import datetime

from primut.io.output_naming import output_prefix, prefixed_filename, sanitize_prefix


def test_sanitize_prefix_strips_unsafe_and_trailing() -> None:
    assert sanitize_prefix("4HHB-") == "4HHB"
    assert sanitize_prefix("3FCR") == "3FCR"
    assert sanitize_prefix("  4HHB  ") == "4HHB"
    assert sanitize_prefix("a/b\\c") == "abc"
    assert sanitize_prefix("") == ""
    assert sanitize_prefix("---") == ""


def test_output_prefix_is_date_then_prefix() -> None:
    when = datetime(2025, 1, 2)
    assert output_prefix("4HHB-", when) == "20250102_4HHB_"
    # No prefix -> just the date + a separator.
    assert output_prefix("", when) == "20250102_"


def test_prefixed_filename() -> None:
    when = datetime(2025, 1, 2)
    assert prefixed_filename("mutagenesis_protocol.html", "4HHB-", when) == "20250102_4HHB_mutagenesis_protocol.html"
    assert prefixed_filename("primer_sets.json", "3FCR", when) == "20250102_3FCR_primer_sets.json"
    # Empty prefix still gets the date.
    assert prefixed_filename("protocol_data.json", "", when) == "20250102_protocol_data.json"


def test_prefixed_filename_is_chronologically_ordered() -> None:
    """YYYYMMDD order sorts lexicographically = chronologically."""
    a = prefixed_filename("x.html", "P", datetime(2025, 1, 1))
    b = prefixed_filename("x.html", "P", datetime(2025, 2, 1))
    assert a < b
