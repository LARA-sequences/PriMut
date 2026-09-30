"""
Output-file naming: a date + prefix in front of every export file name.

Every output file (protocol HTML/PDF/JSON, primer JSON, …) is named
``YYYYMMDD_<prefix>_<base-name>`` so that files from different runs and
different sequences are distinguishable and sort chronologically. The date is
``YYYYMMDD`` (most-significant first, so lexicographic order is chronological)
and the prefix is the user's label prefix (e.g. the PDB code, ``4HHB``).
"""

from __future__ import annotations

import re
from datetime import datetime

#: Characters allowed in a file-name prefix (anything else is dropped).
_SAFE_PREFIX = re.compile(r"[^A-Za-z0-9._-]")


def sanitize_prefix(prefix: str) -> str:
    """
    Reduce a label prefix to a safe file-name fragment.

    Strips whitespace and any character that is not alphanumeric, ``.``, ``_``
    or ``-``; a trailing ``-`` or ``_`` is removed (the helper adds its own
    separators). An empty or unsafe prefix yields the empty string.

    :param prefix: the raw prefix (e.g. ``"4HHB-"`` or ``"3FCR"``).
    :return: the sanitised prefix (e.g. ``"4HHB"``), or ``""``.
    """
    cleaned = _SAFE_PREFIX.sub("", prefix or "").strip()
    cleaned = cleaned.strip("._-")
    return cleaned


def output_prefix(prefix: str, when: datetime | None = None) -> str:
    """
    Return the ``YYYYMMDD_<prefix>_`` fragment that precedes an output file name.

    :param prefix: the label prefix (sanitised; may be empty).
    :param when: the timestamp to use (defaults to now).
    :return: e.g. ``"20250101_4HHB_"`` (or ``"20250101_"`` with no prefix).
    """
    stamp = (when or datetime.now()).strftime("%Y%m%d")
    safe = sanitize_prefix(prefix)
    return f"{stamp}_{safe}_" if safe else f"{stamp}_"


def prefixed_filename(filename: str, prefix: str, when: datetime | None = None) -> str:
    """
    Prepend the ``YYYYMMDD_<prefix>_`` date + prefix to a base file name.

    :param filename: the base file name (e.g. ``"mutagenesis_protocol.html"``).
    :param prefix: the label prefix (sanitised; may be empty).
    :param when: the timestamp to use (defaults to now).
    :return: e.g. ``"20250101_4HHB_mutagenesis_protocol.html"``.
    """
    return f"{output_prefix(prefix, when)}{filename}"
