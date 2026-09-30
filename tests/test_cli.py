"""Tests for the PriMut CLI (``primut --cli ...``)."""

from __future__ import annotations

from pathlib import Path

import pytest

from primut.main import build_parser, main


def _find(out: Path, suffix: str) -> Path | None:
    """Find the most recent file in ``out`` whose name ends with ``suffix``."""
    matches = [p for p in out.glob(f"*{suffix}") if p.is_file()]
    return max(matches, key=lambda p: p.name) if matches else None


@pytest.fixture
def template(tmp_path: Path) -> str:
    """A valid template written to a FASTA file."""
    flank = "AGCTAGCTAGCTAGCTAGCTAGCTAGCTAG"
    cds = "ATGAAGCTTCTACGAGTTGAG"
    seq = flank + cds + flank
    path = tmp_path / "variant_base.fasta"
    path.write_text(f">variant_base\n{seq}\n", encoding="utf-8")
    return str(path)


class TestParser:
    def test_build_parser(self) -> None:
        parser = build_parser()
        assert parser is not None

    def test_no_cli_command_returns_1(self) -> None:
        # ``primut --cli`` with no subcommand prints help and returns 1.
        assert main(["--cli"]) == 1


class TestPrimerCommand:
    def test_primer(self, template: str, tmp_path: Path, capsys: object) -> None:
        out = tmp_path / "out"
        code = main(
            [
                "--cli",
                "primer",
                "--template",
                template,
                "--mutations",
                "K2N",
                "--prefix",
                "4HHB",
                "--output-dir",
                str(out),
            ]
        )
        assert code == 0
        assert _find(out, "primer_sets.json") is not None
        assert _find(out, "primer_sets.csv") is not None

    def test_primer_filename_has_date_prefix(self, template: str, tmp_path: Path) -> None:
        """Primer output files are named ``YYYYMMDD_<prefix>_<base>``."""
        from primut.io.output_naming import sanitize_prefix

        out = tmp_path / "out"
        code = main(
            [
                "--cli",
                "primer",
                "--template",
                template,
                "--mutations",
                "K2N",
                "--prefix",
                "4HHB",
                "--output-dir",
                str(out),
            ]
        )
        assert code == 0
        path = _find(out, "primer_sets.json")
        assert path is not None
        # The name starts with a YYYYMMDD date, then the sanitised prefix.
        assert len(path.name) >= 8 and path.name[:8].isdigit()
        assert f"_{sanitize_prefix('4HHB')}_" in path.name
        assert path.name.endswith("primer_sets.json")

    def test_primer_with_string_template(self, tmp_path: Path) -> None:
        flank = "AGCTAGCTAGCTAGCTAGCTAGCTAGCTAG"
        cds = "ATGAAGCTTCTACGAGTTGAG"
        seq = flank + cds + flank
        out = tmp_path / "out2"
        code = main(["--cli", "primer", "--template", seq, "--mutations", "K2N", "--output-dir", str(out)])
        assert code == 0


class TestProtocolCommand:
    def test_protocol(self, template: str, tmp_path: Path) -> None:
        variants = tmp_path / "variants.txt"
        variants.write_text("K2N\nK2N,L3A\n", encoding="utf-8")
        out = tmp_path / "proto"
        code = main(
            [
                "--cli",
                "protocol",
                "--template",
                template,
                "--variants",
                str(variants),
                "--prefix",
                "3FCR-4M-",
                "--skip-databank",
                "--output-dir",
                str(out),
            ]
        )
        assert code == 0
        assert _find(out, "mutagenesis_protocol.html") is not None
        assert _find(out, "mutagenesis_protocol.pdf") is not None
        assert _find(out, "protocol_data.json") is not None

    def test_protocol_empty_variants(self, template: str, tmp_path: Path) -> None:
        variants = tmp_path / "empty.txt"
        variants.write_text("", encoding="utf-8")
        code = main(
            [
                "--cli",
                "protocol",
                "--template",
                template,
                "--variants",
                str(variants),
                "--prefix",
                "P-",
                "--output-dir",
                str(tmp_path / "o"),
            ]
        )
        assert code == 1

    def test_protocol_colony(self, template: str, tmp_path: Path) -> None:
        variants = tmp_path / "v.txt"
        variants.write_text("K2N\n", encoding="utf-8")
        out = tmp_path / "colony"
        code = main(
            [
                "--cli",
                "protocol",
                "--template",
                template,
                "--variants",
                str(variants),
                "--prefix",
                "P-",
                "--skip-databank",
                "--colony-based",
                "--output-dir",
                str(out),
            ]
        )
        assert code == 0
        import json

        json_path = _find(out, "protocol_data.json")
        assert json_path is not None
        data = json.loads(json_path.read_text(encoding="utf-8"))
        assert data["mode"] == "colony_based"


class TestExportCommand:
    def test_export(self, tmp_path: Path) -> None:
        from primut.protocol_model import Protocol

        protocol = Protocol()
        protocol_path = tmp_path / "proto.json"
        protocol_path.write_text(protocol.to_json(), encoding="utf-8")
        out = tmp_path / "exported"
        code = main(["--cli", "export", "--input", str(protocol_path), "--output-dir", str(out)])
        assert code == 0
        assert _find(out, "mutagenesis_protocol.html") is not None

    def test_export_json_only_writes_and_reports_json(self, tmp_path: Path, capsys: object) -> None:
        # ``--format json`` must write only the JSON file and report it as JSON,
        # not mislabel the primary (JSON) path as HTML.

        from primut.protocol_model import Protocol

        protocol = Protocol()
        protocol_path = tmp_path / "proto.json"
        protocol_path.write_text(protocol.to_json(), encoding="utf-8")
        out = tmp_path / "ej"
        code = main(["--cli", "export", "--input", str(protocol_path), "--output-dir", str(out), "--format", "json"])
        assert code == 0
        assert _find(out, "protocol_data.json") is not None
        assert _find(out, "mutagenesis_protocol.html") is None
        captured = capsys.readouterr()
        assert "JSON:" in captured.out
        assert "HTML:" not in captured.out
        # The reported JSON path is the real JSON file, not the HTML filename.
        assert "mutagenesis_protocol.html" not in captured.out
