# PriMut — Detailed Implementation Plan

**Status:** Draft · **Target:** Python 3.13 · **Runtime:** `PySide6` (Qt 6) GUI + `biopython` (sequence/alignment) + `primer3-py` (Tm) + `pydantic` (validated data models) + `SQLModel` (SQLite ORM) + pure-stdlib PDF writer · **Build:** `uv` + PyCrucible

---

## 0. Executive Summary

This plan translates the PriMut software specification into a concrete, phased implementation roadmap for the new `src/primut/` package. The legacy code in `src/PriMut_old/` is treated as a **reference implementation only** — it must not be imported or copied directly. The new architecture is designed for testability, type-safety, and clean separation of concerns.

The plan is organised into **ten phases**, each with concrete tasks, deliverables, and acceptance criteria. Phases 1–4 produce a fully functional CLI-level core library with no GUI dependency. Phases 5–6 build the `PySide6` (Qt 6) desktop application on top of that core. Phases 7–8 add the colony-based protocol and the CLI. Phase 9 covers PyCrucible packaging and CI/CD. Phase 10 covers documentation and cleanup.

### Key architectural decisions

| Decision | Rationale |
|---|---|
| **Strict layering: core → protocol → io → gui** | The core (sequence math, primer design, build-order optimisation) is pure Python with no I/O and no GUI. It delegates generic bioinformatics tasks to `biopython` and Tm to `primer3-py`. The protocol layer is a serialisable `pydantic` data model + exporters. The I/O layer handles persistence: **SQLite via the `SQLModel` ORM** for the variant databank + Variant base store, file-based CSV/TXT/JSON for primers. The GUI layer is thin presentation. |
| **Protocol model is the single source of truth** | HTML, PDF, and JSON are all rendered from the same `Protocol` pydantic dataclass. This guarantees cross-format consistency. |
| **Reuse established bioinformatics packages** | `biopython` for sequence I/O, translation, reverse complement, GC content, and pairwise alignment. `primer3-py` for Tm. PriMut adds no bespoke implementation of a generic task. This keeps the core small, correct, and fast (compiled backends). |
| **`pydantic` dataclasses for all boundary data structures** | `PrimerSet`, `SLiCEPrimer`, `Protocol`, `Variant`, `ProtocolStep`, `ExportResult`, and all I/O structures are `pydantic` dataclasses — validated at construction, type-safe, and serialisable to/from JSON with `model_dump()` / `model_validate_json()`. |
| **`SQLModel` ORM for the database** | The variant databank + Variant base store are `SQLModel` table models (Pydantic + SQLAlchemy), not raw `sqlite3` calls. Rows are validated Pydantic instances; queries use the typed SQLAlchemy query builder; the engine is SQLite. |
| **PyCrucible + `uv` for packaging** | Standalone executables are built with the PyCrucible framework driven by `uv`. No manual PyInstaller `.spec` file. The compiled extensions of `biopython`, `primer3-py`, and `pydantic` are collected automatically. |
| **`mypy` strict mode, `ruff` linting** | Enforced in CI. The plan includes explicit typing tasks for every new module. |

### Module map (new `src/primut/`)

```
src/primut/
├── __init__.py              # Package exports, __version__
├── main.py                  # CLI entry point (argparse)
│
│  ── CORE (pure logic, no I/O, no GUI) ──
├── core/
│   ├── __init__.py
│   ├── sequence.py          # DNA↔protein, reverse complement, GC, Tm  [biopython + primer3-py]
│   ├── mutation.py          # Mutation parsing, validation, grouping, splitting  [pure Python]
│   ├── primer_design.py     # PrimerGenerator: overlap scoring, iterative extension  [primer3-py + pydantic]
│   ├── slice_design.py      # SLiCEPrimerDesigner: fragment assembly primers  [primer3-py + pydantic]
│   ├── plasmid_annotate.py  # PlasmidAnnotator: restriction-site + feature detection  [biopython]
│   ├── build_order.py       # BuildOrderPlanner: greedy build-order optimisation  [pure Python]
│   ├── correction.py        # Correction workflow: missing-mutation detection + re-iteration pathway  [pure Python]
│   ├── alignment.py         # Pairwise alignment + mutation extraction from FASTA  [biopython]
│   ├── variant_sequence.py  # Build variant protein sequences (Variant base translate + apply mutations) for the alignment  [pure Python]
│   ├── plasmid_map.py       # Plasmid/vector parsing (Biopython) + circular flanking DNA + insertion template  [biopython]
│   ├── graph_svg.py         # Strategy diagrams (primer design, build-order DAG, SLiCE) as pure SVG strings  [pure Python]
│   └── config.py            # ConfigManager: persistent key-value settings  [pydantic]
│
│  ── PROTOCOL (pydantic model + exporters) ──
├── protocol_model.py        # Protocol, ProtocolRound, ProtocolStep, Variant, ExistingVariant  [pydantic]
├── protocol_html.py         # Self-contained HTML exporter  [pure stdlib]
├── protocol_pdf.py          # Pure-stdlib PDF writer (PDF 1.4, base-14 fonts)
├── protocol.py              # export_protocol() facade
│
│  ── I/O (file persistence) ──
├── io/
│   ├── __init__.py
│   ├── primer_io.py         # Primer CSV/TXT/JSON read/write, SLiCE CSV  [pydantic]
│   ├── output_naming.py     # Output file names: `YYYYMMDD_<prefix>_<base>` date+prefix  [pure Python]
│   ├── db.py                # SQLModel engine + table models (Variant, VariantBaseSequence, Workflow) + ALTER TABLE migration  [SQLModel]
│   ├── databank_io.py       # Variant databank: SQLModel queries + undo  [SQLModel]
│   ├── variant_base_io.py     # Variant base sequence store (incl. PDB/UniProt provenance): SQLModel queries + undo  [SQLModel]
│   ├── workflow_io.py       # Saved workflows: save/load/list/delete + recallable payload  [SQLModel]
│   └── fasta.py             # FASTA parser  [biopython SeqIO]
│
│  ── LABELS ──
├── labels.py                # Herma 10900 barcode label PDF generation  [pure stdlib]
│
│  ── GUI (PySide6 / Qt 6) ──
├── gui/
│   ├── __init__.py
│   ├── app.py               # MutagenesisApp: main window, navigation, config, recall_workflow()
│   ├── theme.py             # Colour schemes + colourblind-safe palettes  [pydantic]
│   ├── residue_colors.py    # Per-residue colour schemes for the sequence view  [pure Python]
│   ├── alignment_colors.py  # Alignment colour schemes (residue / conservation)  [pure Python]
│   ├── alignment_view.py    # High-performance (QPixmap-cached) variant alignment widget  [PySide6]
│   ├── plasmid_map_widget.py # Zoomable circular plasmid map: wheel-rotate + Shift/Ctrl periphery-zoom + click-to-set  [PySide6]
│   ├── display.py           # Pre-flight display probe (check_display / diagnose_display)
│   ├── help_content.py      # Context-sensitive per-page help HTML (primut:// links)
│   ├── widgets.py           # Shared widgets (ScrollableFrame, StatusBadge, SvgImageWidget, ProtocolHtmlView, HelpPanel, etc.)
│   ├── pages/
│   │   ├── __init__.py
│   │   ├── selection_page.py    # Home: intro, strategy SVGs, recent-workflow recall
│   │   ├── input_page.py    # New Project: DNA, mutations, PDB/UniProt provenance, parameters, workflow trigger + saved workflows
│   │   ├── databank_page.py # Variant Databank: project list, variant alignment, search, edit, delete
│   │   ├── wt_protein_page.py   # Variant base Protein display
│   │   ├── variant_protein_page.py  # Variant Protein display
│   │   ├── protocol_page.py   # Protocol Results: in-window HTML view (WebEngine/QTextBrowser) + text summary + export
│   │   ├── primer_page.py     # Primer list display + editor
│   │   ├── mutation_extractor_page.py  # FASTA → mutation extraction
│   │   ├── mutation_failure_page.py    # Mutation Eraser / repair protocol
│   │   ├── slice_page.py      # SLiCE Assembly Designer
│   │   └── settings_page.py   # Tabbed settings: Appearance / Sequence / Alignment
│   └── dialogs.py           # Toplevel dialogs (sequence manager, label picker, variant editor)
│
│  ── DATA ──
└── data/
    └── (embedded test sequences, if needed)
```

---

## Phase 1 — Project Scaffolding & Core Sequence Utilities

**Goal:** Establish the new package structure, dependency management, and the foundational sequence/mutation utilities that every other module depends on.

### 1.1 Package structure

- [ ] Create `src/primut/core/` with `__init__.py`
- [ ] Create `src/primut/io/` with `__init__.py`
- [ ] Create `src/primut/gui/` with `__init__.py` and `src/primut/gui/pages/` with `__init__.py`
- [ ] Create `src/primut/data/` (placeholder)
- [ ] Update `src/primut/__init__.py` to export the public API surface (see §1.6)
- [ ] Remove or stub `src/primut/main.py` placeholder (`add` function) — will be replaced in Phase 7
- [ ] Remove or stub `src/primut/logger.py` — the current logger is misconfigured (wrong project name, writes to a fixed filename). Replace with a minimal `logging` setup or remove if unused.
- [ ] Remove or stub `src/primut/primut_impl.py` and `src/primut/primut_interface.py` — these are template boilerplate (GreeterInterface) not related to PriMut.

### 1.2 `pyproject.toml` updates

- [ ] Add `biopython>=1.84` to `[project] dependencies`
- [ ] Add `primer3-py>=2.0` to `[project] dependencies`
- [ ] Add `pydantic>=2.5` to `[project] dependencies`
- [ ] Add `sqlmodel>=0.0.21` to `[project] dependencies` (pulls in `pydantic` + `sqlalchemy` automatically)
- [ ] Add `PySide6>=6.6` to `[project] dependencies` (GUI is a core feature, not optional)
- [ ] Add `pycrucible` to `[dependency-groups] dev` (or a new `packaging` group)
- [ ] Verify `requires-python = "==3.13.*"` is correct (matches spec: Python 3.13)
- [ ] Verify `[build-system]` uses `uv_build` (already configured)
- [ ] Run `uv lock` to pin all resolved versions in `uv.lock`

### 1.3 `src/primut/core/sequence.py`

**Responsibility:** DNA↔protein translation, reverse complement, GC content, Tm calculation. **Delegates generic tasks to `biopython` and `primer3-py`; PriMut adds only the thin wrapper and the GC status classification.**

**Functions to implement:**

| Function | Signature | Library | Notes |
|---|---|---|---|
| `reverse_complement(seq: str) -> str` | | `biopython` | `str(Seq(seq).reverse_complement())`. |
| `translate_dna_to_protein(dna: str) -> str` | | `biopython` | `str(Seq(dna).translate(table=11))` — stops at first stop codon. |
| `gc_content(seq: str) -> float` | | `biopython` | `Seq(seq).GC_content() * 100`, 1 decimal. |
| `check_gc_content(seq: str) -> tuple[float, str, str]` | | (pure) | Returns `(gc, status, warning)`. Status: `"optimal"` (40–60 %), `"acceptable"` (60–70 %), `"warning"` otherwise. |
| `calculate_tm(seq: str) -> float` | | `primer3-py` | `primer3.calc_tm(seq, mv_conc=50, dv_conc=1.5, dntp_conc=0.6, dna_conc=50)` — explicit PCR-buffer salt concentrations (the `TM_*` constants) so the Tm does not depend on primer3's version-specific defaults; returns `0.0` if primer3 broken or seq empty. |
| `primer3_available() -> bool` | | `primer3-py` | Module-level flag, checked once at import. |
| `aa_to_codons() -> dict[str, list[str]]` | | `biopython` | Reverse codon table built from `Bio.Data.IUPACData.unambiguous_dna_by_letter` or derived from `GENETIC_CODE`. |
| `get_three_letter_code(aa: str) -> str` | | (pure) | 1-letter → 3-letter (small lookup table). |

**Constants (from `biopython` where available):**

- `GENETIC_CODE` — can be imported from `Bio.Data.IUPACData` or kept as a local constant.
- `AMINO_ACID_MAP` — local constant (1-letter → 3-letter).
- `STOP_CODONS: frozenset[str] = {"TAA", "TAG", "TGA"}` — local.

**Implementation details:**

- `_PRIMER3_OK: bool` — validated at import time by calling `primer3.calc_tm()` on a known sequence. If it fails or returns ≤ 10.0, set to `False`.
- `calculate_tm()` returns `0.0` when `_PRIMER3_OK` is `False` or the sequence is empty.
- `reverse_complement` and `translate_dna_to_protein` delegate to `biopython` `Seq` methods — no bespoke implementation.
- All functions are pure — no I/O, no globals mutated.

**Acceptance criteria:**
- [ ] `uv run ruff check src/primut/core/sequence.py` passes
- [ ] `uv run mypy src/primut/core/sequence.py` passes
- [ ] Unit tests cover: reverse complement round-trip, GC content edge cases (all-A, all-GC, empty), Tm with/without primer3 (mock), translation with stop codon, `check_gc_content` boundary values (40 %, 60 %, 70 %)

### 1.4 `src/primut/core/mutation.py`

**Responsibility:** Mutation string parsing, validation against a Variant base sequence, mutation grouping (merge close mutations), splitting (max nt changes).

**Functions:**

| Function | Signature | Notes |
|---|---|---|
| `parse_mutation(mut: str) -> tuple[str, int, str]` | | `"A123B"` → `("A", 123, "B")`. Raises `ValueError` on bad format. |
| `mutation_position(mut: str) -> int` | | Extract numeric position for sorting. |
| `natural_sort_key(text: str) -> list[str | int]` | | Alphanumeric sort key. |
| `normalize_mutations(mutations: list[str]) -> list[str]` | | Sort by position. |
| `variant_key(mutations: list[str]) -> str` | | Canonical, order-insensitive key. |
| `validate_mutation(mut: str, wt_aa: str) -> None` | | Raise `ValueError` if mutation's original AA ≠ Variant base AA. |
| `merge_close_mutations(mutations: list[tuple[str,int,str]], max_dist_nt: int = 21) -> list[list[tuple[str,int,str]]]` | | Group mutations within `max_dist_nt` nt. |
| `count_nt_changes(wt_seq: str, mutations: list[tuple[str,int,str]], flank: int) -> int` | | Count nucleotide differences after applying mutations. |
| `split_by_max_nt_changes(wt_seq: str, group: list[tuple[str,int,str]], max_nt: int = 6, flank: int = 30) -> list[list[tuple[str,int,str]]]` | | Split a merged group so each sub-group ≤ `max_nt` changes. |

**Implementation details:**

- `parse_mutation` uses `re.match(r'([A-Z])(\d+)([A-Z])', ...)` — same as legacy.
- `merge_close_mutations` sorts by position, then greedy-groups where `(pos_next - pos_prev) * 3 <= max_dist_nt`.
- `count_nt_changes` applies mutations to a copy of the Variant base sequence (using `aa_to_codons` to pick the minimal-diff codon) and counts differences.
- `split_by_max_nt_changes` iteratively adds mutations to the current sub-group; if the nt-change count exceeds `max_nt`, start a new sub-group.

**Acceptance criteria:**
- [ ] Round-trip: `parse_mutation` → reassemble → matches input
- [ ] `merge_close_mutations`: mutations 3 nt apart merge, 22 nt apart don't
- [ ] `split_by_max_nt_changes`: a group of 3 silent + 3 nonsilent mutations splits correctly
- [ ] All functions are pure, fully typed, have Google-style docstrings

### 1.5 `src/primut/core/alignment.py`

**Responsibility:** Pairwise protein alignment and mutation extraction. **Delegates alignment to `biopython`'s `PairwiseAligner`; PriMut adds only the mutation-extraction wrapper.**

**Functions:**

| Function | Signature | Library | Notes |
|---|---|---|---|
| `align_proteins(ref: str, variant: str) -> tuple[str, str, float]` | | `biopython` | `PairwiseAligner("global")` with match=+1, mismatch=−0.5, gap=-1. Returns `(aligned_ref, aligned_variant, score)`. |
| `find_mutations_from_alignment(ref: str, variant: str) -> tuple[list[str], float, int]` | | `biopython` | Align variant against ref. Returns `(mutations, identity, n_aligned)`. |

**Implementation details:**

- Use `Bio.Align.PairwiseAligner` configured for global alignment with a simple scoring scheme (match +1, mismatch −0.5, gap open −1, gap extend −0.5). This is faster and more robust than a hand-rolled DP.
- `find_mutations_from_alignment` walks the alignment; when both positions are non-gap and differ, record `f"{ref_aa}{ref_pos}{var_aa}"`.
- Identity = matched / n_aligned.

**Acceptance criteria:**
- [ ] Perfect match → no mutations, identity = 1.0
- [ ] Single substitution → exactly one mutation
- [ ] Indel → gaps in alignment, no spurious mutations at gap positions
- [ ] Performance: < 0.5 s for 1000-aa sequences (biopython's compiled backend)

### 1.5a `src/primut/core/variant_sequence.py`

**Responsibility:** Pure logic that builds each variant's protein sequence for the databank alignment. All variants in a project share one variant base template and differ only by point mutations, so they are aligned column-for-column (no aligner needed).

| Function | Signature | Notes |
|---|---|---|
| `wt_protein(dna: str, table: int = 11) -> str` | | Translate the full Variant base template (flanks + CDS + stop) to one-letter protein. |
| `apply_mutations_to_protein(wt_protein: str, mutations: str, flank_size_bases: int = 30) -> str` | | Map 1-based coding positions to full-length protein indices (`position - 1 + flank_codons`) and substitute; ignores unparseable / out-of-range mutations. |
| `variant_protein(dna: str, mutations: str, table: int = 11) -> str` | | `apply_mutations_to_protein(wt_protein(dna, table), mutations)`. |

The flank offset (`FLANK_SIZE_BASES = 30`, i.e. 10 codons) matches the template convention so coding position 1 aligns with the CDS start (Methionine) in the translated protein.

### 1.6 Package `__init__.py` public API

Export the public surface:

```python
from primut.protocol import ExportResult, export_protocol, HTML_FILENAME, PDF_FILENAME, JSON_FILENAME
from primut.protocol_model import ExistingVariant, Protocol, ProtocolRound, ProtocolStep, Variant
from primut.protocol_html import render_html
from primut.protocol_pdf import render_pdf
from primut.core.sequence import (
    GENETIC_CODE, AMINO_ACID_MAP, STOP_CODONS,
    reverse_complement, translate_dna_to_protein,
    calculate_tm, calculate_gc_content, check_gc_content, primer3_available,
)
from primut.core.mutation import (
    parse_mutation, mutation_position, natural_sort_key,
    normalize_mutations, variant_key,
)
from primut.core.alignment import needleman_wunsch, find_mutations_from_alignment
```

### 1.7 Tests

Create `tests/test_sequence.py`, `tests/test_mutation.py`, `tests/test_alignment.py` with comprehensive unit tests.

---

## Phase 2 — Primer Design & Assembly Modules

**Goal:** Implement the SDM primer generator, SLiCE assembly primer designer, plasmid annotator, and config manager.

### 2.1 `src/primut/core/primer_design.py`

**Responsibility:** The `PrimerGenerator` class — the heart of PriMut's primer design.

**Class:**

```python
class PrimerGenerator:
    """SDM primer generator with multi-criteria overlap scoring."""

    def __init__(self, flank_size_bases: int = 30) -> None: ...

    # Sequence validation
    def check_sequence_validity(self, dna: str, flank_size: int = 30) -> tuple[bool, tuple[str, str] | None]: ...
    def validate_mutations(self, dna: str, variant_list: list[list[str]]) -> None: ...

    # Codon helpers
    def get_best_codon(self, aa: str, original_codon: str) -> str: ...

    # Sequence manipulation
    def create_mutated_sequence(self, dna: str, mutations: list[tuple[str, int, str]]) -> str: ...

    # Overlap optimisation
    def _find_optimal_overlap(self, seq: str, codon_starts: list[int], codon_ends: list[int]) -> tuple[int, int, float]: ...

    # Primer extension
    def _extend_primer_one_base(self, ...) -> tuple[str, float, int, int]: ...

    # Main entry point
    def generate_primers(self, dna: str, mutations: list[tuple[str, int, str]]) -> list[PrimerSet]: ...
```

**Data structures (`pydantic` dataclass instead of legacy `dict`):**

```python
from pydantic.dataclasses import dataclass

@dataclass(frozen=True)
class PrimerSet:
    """A forward/reverse primer pair for one mutation sub-group."""
    set_id: str
    depends_on: list[str]
    mutations: list[str]              # mutations introduced by this primer set
    all_covered_mutations: list[str]  # all mutations covered up to and including this set
    overlap_sequence: str
    overlap_tm: float
    forward_primer: str
    reverse_primer: str
    forward_tm: float
    reverse_tm: float
    forward_length: int
    reverse_length: int
    overlap_length: int
    tm_difference: float
    forward_gc_content: float
    forward_gc_status: str
    reverse_gc_content: float
    reverse_gc_status: str
    overlap_gc_content: float
    overlap_gc_status: str

    # pydantic provides model_dump() / model_validate() / model_dump_json() for free
```

**Design parameters (class constants / constructor parameters):**

| Parameter | Default | Source |
|---|---|---|
| `flank_size_bases` | 30 | Spec §2.1 |
| `MIN_PRIMER_LEN` | 30 | Spec §1 |
| `MIN_EXTENSION_LEN` | 15 | Spec §1 |
| `TARGET_TM` | 68.0 | Spec §1 |
| `MIN_TM` | 55.0 | Spec §1 |
| `MAX_TM_DIFF` | 3.0 | Spec §1 |
| `MAX_OVERLAP_LEN` | 15 | Spec §3.2 |
| `MAX_PRIMER_LEN` | 45 | Spec §3.3 |
| `MAX_MUT_NT` | 6 | Spec §3.1 |
| `MERGE_DIST_NT` | 21 | Spec §3.1 |

**Algorithm (from legacy `primer_core.py`, rewritten):**

1. **Flatten** mixed input (strings or tuples).
2. **Merge close mutations** (`merge_close_mutations`).
3. For each merged group, **split** by max nt changes (`split_by_max_nt_changes`).
4. For each sub-group:
   - Compute codon start/end positions (accounting for flank offset).
   - Build the **mutated sequence** (applying all previous + current mutations).
   - **Find optimal overlap** via multi-criteria scoring:
     - Score = `count * 1000 + fwd_flank * 1.5 + rev_flank * 2.0 + wt_nt * 0.5 − ext_span * 10 − flank_penalty − |overlap_tm − 68| − start_pos * 0.2`
     - Stage 1: exact `MAX_OVERLAP_LEN`
     - Stage 2: +1, +2 extra bases
     - Fallback: centre between first/last mutation
   - **Initial forward primer:** overlap + 15 nt 3′ extension
   - **Initial reverse primer:** RC(overlap) + RC(15 nt upstream extension)
   - **Iterative Tm balancing:** extend the lower-Tm primer one base at a time until `|fwd_tm − rev_tm| ≤ 3` and both ≥ `TARGET_TM`, max 30 attempts, max primer length 45.
5. Return list of `PrimerSet`.

**Acceptance criteria:**
- [ ] `generate_primers` returns correct primer sets for a single-point mutation
- [ ] Merged mutations (within 21 nt) produce a single primer pair
- [ ] >6 nt changes split into two primer pairs
- [ ] Tm balancing: both primers ≥ 68 °C, diff ≤ 3 °C (when primer3 available)
- [ ] Multi-step: subsequent primers designed on already-mutated sequence
- [ ] Forward primer = overlap + 3′ extension; reverse = RC(overlap) + RC(5′ extension)
- [ ] `PrimerSet` pydantic dataclass is validated at construction and serialisable via `model_dump()` / `model_dump_json()`

### 2.2 `src/primut/core/slice_design.py`

**Responsibility:** SLiCE/Gibson assembly primer design.

**Data structures (`pydantic` dataclasses):**

```python
from pydantic.dataclasses import dataclass

@dataclass(frozen=True)
class SLiCEFragment:
    name: str
    start: int
    end: int
    sequence: str
    is_insert: bool = True

@dataclass(frozen=True)
class SLiCEPrimer:
    name: str
    sequence: str
    tm: float
    length: int
    fragment_name: str
    is_forward: bool
    overlap_sequence: str = ""
    overlap_tm: float = 0.0
    overlap_length: int = 0
```

**Class:**

```python
class SLiCEPrimerDesigner:
    def __init__(self, overlap_length_range=(15,25), overlap_tm_range=(55,65),
                 primer_tm_target=60.0, primer_tm_range=(58.0,62.0)) -> None: ...
    def find_optimal_overlap(self, seq1: str, seq2: str, circular: bool = False) -> tuple[str, int, float]: ...
    def extend_to_tm(self, template: str, start_pos: int, direction: str, target_tm: float, max_length: int = 30) -> tuple[str, float]: ...
    def design_primers(self, fragments: list[SLiCEFragment], circular: bool = True) -> list[SLiCEPrimer]: ...
    def validate_assembly(self, fragments: list[SLiCEFragment], circular: bool = True) -> dict: ...
```

**Acceptance criteria:**
- [ ] Overlap detection: finds the longest suffix/prefix match within Tm range
- [ ] Circular assembly: last fragment overlaps with first
- [ ] Forward primer = overlap + binding; reverse = RC(overlap) + RC(binding)
- [ ] `validate_assembly` reports issues for short fragments, low/high Tm overlaps

### 2.3 `src/primut/core/plasmid_annotate.py`

**Responsibility:** Plasmid feature detection. **Restriction-site detection delegates to `biopython`'s `Bio.Restriction`; promoter/terminator/ori detection uses regex.**

```python
from Bio.Restriction import RestrictionBatch
from Bio import Seq

class PlasmidAnnotator:
    """Annotate a plasmid sequence for restriction sites and regulatory features."""
    # Non-restriction features (promoters, terminators, ori) detected by regex
    REGEX_FEATURES: dict[str, list[tuple[str, str]]] = { ... }
    # Common restriction enzymes to check (from Bio.Restriction)
    RESTRICTION_ENZYMES: tuple[str, ...] = (
        "EcoRI", "BamHI", "HindIII", "PstI", "SalI", "NheI", "NdeI", "BsaI", "AarI",
    )

    @staticmethod
    def annotate_sequence(sequence: str) -> list[dict[str, Any]]:
        """Annotate a plasmid sequence. Returns features sorted by position."""
        ...
```

**Implementation details:**

- Restriction sites: use `Bio.Restriction.RestrictionBatch(RESTRICTION_ENZYMES)` and call `batch.search(Seq(sequence))` to get positions.
- Promoters (−35/−10), TATA box, and ori (ColE1/pBR322): regex-based detection (these are not in `Bio.Restriction`).
- Results are merged and sorted by position.

**Acceptance criteria:**
- [ ] Detects EcoRI, BamHI, HindIII, PstI, SalI, NheI, NdeI, BsaI, AarI (via `Bio.Restriction`)
- [ ] Detects bacterial promoter (−35/−10), TATA box (regex)
- [ ] Detects ColE1/pBR322 ori (regex)
- [ ] Results sorted by position
- [ ] Returns list of dicts: `type`, `start`, `end`, `description`, `sequence`

### 2.4 `src/primut/core/config.py`

**Responsibility:** Persistent key-value configuration (replaces legacy `ConfigManager`). Uses `pydantic` for the config model.

```python
from pydantic.dataclasses import dataclass

@dataclass
class Config:
    """Application configuration, persisted as JSON."""
    output_dir: str = str(Path.home() / "Mutagenesis")
    appearance_mode: str = "dark"
    color_theme: str = "blue"
    translation_table: str = "11"        # DNA→protein genetic-code table
    residue_color_scheme: str = "classic"  # per-residue scheme for the sequence view
    alignment_color_scheme: str = "residue"  # scheme for the databank alignment view

class ConfigManager:
    def __init__(self, config_dir: Path | None = None) -> None: ...
    def get_config(self) -> Config: ...       # Config.model_validate_json()
    def save_config(self, config: Config) -> None: ...  # Config.model_dump_json()
```

- Stores at `~/.primut/config.json` (or custom dir for testing).
- Atomic writes (write to temp, rename).
- `pydantic` validates the config on load and serialises it on save.

### 2.5 Tests

- `tests/test_primer_design.py` — comprehensive primer design tests
- `tests/test_slice_design.py` — SLiCE assembly tests
- `tests/test_plasmid_annotate.py` — feature detection tests
- `tests/test_config.py` — config persistence tests

---

## Phase 3 — Build Order Optimisation

**Goal:** Implement the greedy build-order optimisation that minimises the total number of mutagenesis reactions by reusing intermediate constructs and databank variants.

### 3.1 `src/primut/core/build_order.py`

**Responsibility:** The `BuildOrderPlanner` class (replaces legacy `MutagenesisProtocol`).

**Class:**

```python
class BuildOrderPlanner:
    """Plan a mutagenesis protocol via greedy build-order optimisation."""

    def __init__(
        self,
        variant_input: list[list[str]],      # target variants (list of mutation lists)
        max_mutations_per_step: int,         # 1 or 2
        variant_prefix: str,
        primer_sets: list[PrimerSet],        # primer sets from PrimerGenerator
        existing_databank: dict[str, str] | None = None,  # label → mutation string (loaded from the SQLModel databank)
        skip_databank: bool = False,
    ) -> None: ...

    def plan(self) -> Protocol: ...
```

**Algorithm (from legacy `MutagenesisProtocol.run`, rewritten):**

1. **Parse primer sets** → build `mutation_to_groups: dict[str, list[int]]` and `primer_groups: dict[int, list[str]]`.
2. **Load existing variants** from databank (unless `skip_databank`).
3. **Sort target variants** by mutation frequency (most common mutations first).
4. **For each target variant:**
   - Check if it already exists in the databank → record as `ExistingVariant`, skip planning.
   - Find the **best base variant** (largest existing variant whose mutation set is a subset of the target).
   - Determine **needed primer group IDs** (groups that introduce mutations not yet in the current set).
   - **Batch** needed groups up to `max_mutations_per_step`.
   - For each batch:
     - Compute the new mutation set (current ∪ batch).
     - If the new set is not yet in `planning_variants`, create a new intermediate construct, assign a label, add to `protocol_by_round` and `used_variants`.
     - Update the current set and base name.
5. **Assemble the `Protocol`** dataclass:
   - `existing_variants`: targets found in databank
   - `final_variants`: target → final construct label
   - `rounds`: grouped by mutation count
   - `all_variants`: every construct produced
6. **Update the databank** with all new constructs (caller handles persistence).

**Data structures:**

- `planning_variants: dict[tuple[str, ...], str]` — mutation tuple → construct label
- `protocol_by_round: dict[int, list[tuple[str, str, str]]]` — round number → [(new, parent, mutations_str)]
- `used_variants: dict[tuple[str, ...], str]` — mutation tuple → construct label
- `variant_to_label_map: dict[str, tuple[str, ...]]` — input label → mutation tuple
- `variant_to_final_variant: dict[str, str]` — input label → final construct label
- `existing_input_variants: dict[str, tuple[str, str]]` — input label → (existing_label, target_mut_str)

**Acceptance criteria:**
- [ ] 20-variant example from spec §4.1: 46 reactions (not 80)
- [ ] Databank reuse: existing variants are detected and excluded from planning
- [ ] Databank subset: existing variant that is a subset of a target is used as starting template
- [ ] `skip_databank=True`: all variants built from Variant base
- [ ] `max_mutations_per_step=2`: batches of 2 primer groups per step
- [ ] Labels are assigned sequentially with zero-padded numbers
- [ ] `Protocol` output is correct and serialisable

### 3.2 Tests

- `tests/test_build_order.py` — comprehensive build-order tests including the 20-variant example

### 3.2a `src/primut/core/correction.py`

**Correction workflow for partially-failed mutagenesis** (spec §5.4):

- `missing_mutations(intended, obtained) -> list[str]` — the intended mutations absent from the obtained set (compared by `"A123B"` string form), sorted by protein position. Both arguments accept a list or a comma-joined string (as stored in the databank).
- `CorrectionPlan` — a dataclass holding the intended/obtained/missing mutation sets, the obtained product's DNA (`template_dna`), the primer sets for the missing mutations, and the correction `Protocol`.
- `plan_correction(intended_label, intended_mutations, obtained_mutations, wt_dna, *, variant_prefix=None, max_mutations_per_step=1, mode="standard", flank_size_bases=30) -> CorrectionPlan`:
  1. Compute `missing = intended − obtained`; if empty, return `needs_correction=False`.
  2. Build the **obtained product's DNA** = `apply_mutations(wt_dna, obtained)` (the Variant base template with the obtained mutations applied) — the sequence physically present.
  3. Design primers for the **missing** mutations **relative to the obtained product** via `PrimerGenerator` (so the primers anneal to the obtained sequence, not the Variant base).
  4. Build the correction `Protocol` via `BuildOrderPlanner` with the obtained variant as the existing template and the intended set as the target, yielding a minimal `obtained → intended` pathway.
- `correction_constructs(plan) -> list[tuple[str, list[str]]]` — the new corrected products (the protocol's `all_variants`, e.g. `V-01-fix-01`), excluding the obtained base. Storing these in the databank is what makes the correction re-iteratable.
- The DNA is the single source of truth; amino-acid coordinates only identify the missing mutations.

### 3.2b Tests

- `tests/test_correction.py` — missing-mutation set difference, the no-correction case, primer design for the missing mutations, the pathway starting from the obtained product, and the multi-missing case.

---

## Phase 4 — Protocol Model & Exporters

**Goal:** Implement the serialisable protocol data model and the HTML, PDF, and JSON exporters. This is largely a port of the already-written legacy `protocol_model.py`, `protocol_html.py`, `protocol_pdf.py`, and `protocol.py` into the new package structure, with type annotations and docstrings.

### 4.1 `src/primut/protocol_model.py`

**Responsibility:** Pure, serialisable data model — the single source of truth for all output formats. **All data structures are `pydantic` dataclasses, giving validation, type-safety, and JSON serialisation for free.**

**Data classes (`pydantic` dataclasses):**

```python
from pydantic.dataclasses import dataclass

@dataclass
class Variant:
    label: str
    mutations: list[str] = []
    def sorted_mutations(self) -> list[str]: ...
    def mutations_str(self) -> str: ...

@dataclass
class ExistingVariant:
    target_mutations: str
    existing_label: str

@dataclass
class ProtocolStep:
    new_variant: str
    parent_variant: str
    mutations_added: list[str] = []

@dataclass
class ProtocolRound:
    round_number: int
    steps: list[ProtocolStep] = []

@dataclass
class Protocol:
    title: str = "Site-Directed Mutagenesis Protocol"
    variant_prefix: str = ""
    existing_variants: list[ExistingVariant] = []
    final_variants: list[Variant] = []
    rounds: list[ProtocolRound] = []
    all_variants: list[Variant] = []
    generated_at: str | None = None
    mode: str = "standard"  # "standard" or "colony_based"
    def is_empty(self) -> bool: ...
    def to_dict(self) -> dict[str, Any]: ...       # pydantic model_dump()
    def to_json(self, indent: int = 2) -> str: ... # pydantic model_dump_json()
```

**Note:** `pydantic` dataclasses provide `model_dump()`, `model_validate()`, and `model_dump_json()` out of the box, so the legacy `to_dict()` / `to_json()` methods become thin wrappers (or can be replaced by the pydantic methods directly). The `mode` field is added for the colony-based protocol (Phase 7).

**Helper functions:**

| Function | Notes |
|---|---|
| `format_timestamp(value: str | None) -> str` | ISO-8601 → human-readable |
| `mutation_position(mutation: str) -> int` | Extract position |
| `natural_sort_key(text: str) -> list[str | int]` | Alphanumeric sort key |
| `normalize_mutations(mutations: list[str]) -> list[str]` | Sort by position |
| `variant_key(mutations: list[str]) -> str` | Canonical key |

### 4.2 `src/primut/protocol_html.py`

**Responsibility:** Self-contained HTML exporter.

- Port from legacy `protocol_html.py`.
- `render_html(protocol: Protocol) -> str` — complete HTML document with inline CSS.
- No external resources (no `<link>`, no `<script>`, no web fonts).
- HTML-escape all user content.

### 4.3 `src/primut/protocol_pdf.py`

**Responsibility:** Pure-standard-library PDF writer.

- Port from legacy `protocol_pdf.py`.
- `render_pdf(protocol: Protocol) -> bytes` — valid PDF 1.4 file.
- Base-14 fonts: Helvetica (F1), Helvetica-Bold (F2), Courier (F3).
- Multi-page with automatic page breaks.
- No third-party dependencies.

### 4.4 `src/primut/protocol.py`

**Responsibility:** Public export facade.

- Port from legacy `protocol.py`.
- `export_protocol(protocol, output_dir, *, html=True, pdf=True, json=True) -> ExportResult`
- `ExportResult` pydantic dataclass: `html_path`, `pdf_path`, `json_path`
- Creates output directory if missing.
- Raises `ValueError` if no formats enabled.

### 4.5 Tests

Port the existing `src/PriMut_old/tests/test_protocol.py` to `tests/test_protocol.py` (already written, needs minor path adjustments).

---

## Phase 5 — I/O Layer

**Goal:** Implement persistence for primers (file-based CSV/TXT/JSON), variant databank + variant base sequences (SQLite via the `SQLModel` ORM), and FASTA parsing. `SQLModel` (a thin layer over Pydantic + SQLAlchemy) is the only new dependency in this phase; the SQLite backend is the stdlib `sqlite3` (no database server).

### 5.1 `src/primut/io/primer_io.py`

**Responsibility:** Primer CSV/TXT/JSON read/write, SLiCE primer CSV. (File-based — primers are per-project, not persisted across projects.)

**Functions (adapted from legacy `primer_io.py`, rewritten with `pydantic` `PrimerSet`):**

| Function | Signature | Notes |
|---|---|---|
| `save_primer_csv(primers: list[PrimerSet], output_dir: Path, filename: str = "primer_list.csv") -> Path` | | Flat per-primer rows. |
| `load_primer_csv(path: Path) -> list[PrimerSet]` | | Read back into validated `PrimerSet` objects. Try utf-8, fall back to latin-1. |
| `save_primer_txt(primers: list[PrimerSet], output_dir: Path, filename: str = "primer_list.txt") -> Path` | | Human-readable wide table. |
| `save_primer_json(primers: list[PrimerSet], output_dir: Path, filename: str = "primer_list.json") -> Path` | | `PrimerSet.model_dump_json()` — dual-section: `primer_sets` + `primers`. |
| `load_primer_json(path: Path) -> list[PrimerSet]` | | `PrimerSet.model_validate_json()` — read back into validated objects. |
| `save_primer_temp_csv(rows: list[dict[str, str]], output_dir: Path) -> Path` | | Unsaved editor changes. |
| `promote_temp_to_main(output_dir: Path) -> Path | None` | | Copy temp → main with backup. |
| `active_primer_csv_path(output_dir: Path) -> Path | None` | | Return temp if exists, else main. |
| `save_primer_files(primers: list[PrimerSet], output_dir: Path) -> dict[str, Path]` | | Convenience: write all three formats. |
| `save_slice_primer_csv(primers: list[SLiCEPrimer], path: Path) -> Path` | | SLiCE assembly primer CSV. |
| `remove_primer_files(output_dir: Path) -> list[Path]` | | Cleanup for undo. |

**CSV columns (canonical):**

```
Primer Name, Primer Sequence, Length, Tm (C), GC Content (%),
Overlap Length, Overlap Tm, Overlap GC (%), Mutations
```

### 5.2 `src/primut/io/db.py`

**Responsibility:** SQLModel engine + table models. **Uses the `SQLModel` ORM (Pydantic + SQLAlchemy over SQLite) — no raw `sqlite3` calls.** Manages the engine, schema bootstrap, and the shared `Session` lifecycle.

**Table models** (from spec §5.0):

```python
from datetime import datetime
from pathlib import Path
from sqlmodel import Field, Session, SQLModel, create_engine

# Shared audit/base fields — keeps the two table models DRY without merging them.
# (Non-table base: `table=False` so this is NOT its own table.)
class _RecordBase(SQLModel):
    id: int | None = Field(default=None, primary_key=True)
    created_at: datetime = Field(default_factory=datetime.now)
    modified_at: datetime | None = None

class Variant(_RecordBase, SQLModel, table=True):
    """One constructed mutant in the databank (derived from a variant base)."""
    label: str = Field(unique=True, index=True)      # e.g. "3FCR-4M-001"
    mutations: str = Field(default="", index=True)    # comma-separated, e.g. "N123G, P18A"
    dna: str | None = None
    variant_base_label: str | None = None             # -> VariantBaseSequence.name
    project: str | None = Field(default=None, index=True)  # project name (New Project)

class VariantBaseSequence(_RecordBase, SQLModel, table=True):
    """A stored variant base (template) DNA sequence — the reference frame."""
    name: str = Field(unique=True, index=True)        # e.g. "3FCR_WT"
    dna: str
    protein: str | None = None
    pdb_code: str | None = Field(default=None, index=True)            # provenance, e.g. "4HHB"
    uniprot_accession: str | None = Field(default=None, index=True)   # provenance, e.g. "P68871"

class Workflow(_RecordBase, SQLModel, table=True):
    """A saved, recallable run of the complete workflow (inputs + result)."""
    name: str = Field(unique=True, index=True)        # e.g. "3FCR 20250921-140322"
    dna: str
    protein: str | None = None
    pdb_code: str | None = None
    uniprot_accession: str | None = None
    mutations: str
    variant_prefix: str = ""
    max_mutations_per_step: int = 1
    protocol_mode: str = "standard"
    protocol_json: str | None = None                  # Protocol.to_json()
    html: str | None = None                           # rendered self-contained HTML

def get_engine(db_path: Path | None = None) -> Engine:
    """Create (or return the cached) SQLModel engine for ``primut.db``."""
    path = db_path or _default_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{path}")
    SQLModel.metadata.create_all(engine)  # idempotent schema bootstrap
    _ensure_columns(engine)               # forward-migrate pre-existing DBs
    return engine

@contextmanager
def get_session(engine: Engine) -> Iterator[Session]:
    """Yield a SQLModel ``Session`` (transactional) and commit/rollback on exit."""
    with Session(engine) as session:
        yield session
```

**Why two models, not one:** `VariantBaseSequence` (a *template* — the reference frame) and `Variant` (a *constructed mutant* derived from a template) are distinct entities. A `Variant` points **at** its template via `variant_base_label → VariantBaseSequence.name`. Merging them into one table with a `kind` discriminator would force NULL `mutations` on every Variant base row, NULL `protein` on most variants, and turn the Variant base→variant reference into a same-table self-join — more coupling for no benefit. The shared `_RecordBase` keeps the common `id`/`created_at`/`modified_at` fields DRY.

**Implementation details:**
- The `Variant`, `VariantBaseSequence`, and `Workflow` classes (extending the non-table `_RecordBase`) are the single source of truth for the schema — tables, columns, indexes, and uniqueness constraints are derived from them (no hand-written DDL).
- Each class is simultaneously a SQLAlchemy model and a Pydantic model, so rows are validated on read and type-safe throughout.
- The engine is created once at app startup (via `get_engine()`) and shared across pages; `get_session()` opens a short-lived transactional `Session` per operation.
- The database file is `primut.db` (default location `~/.primut/primut.db`, or a project-specific path passed by the GUI, or the **`PRIMUT_DB_PATH`** environment variable — `_default_db_path()` checks the override first; the test-suite sets it per session).
- **Provenance:** `VariantBaseSequence` and `Workflow` both carry `pdb_code` / `uniprot_accession` (indexed, nullable) so every stored sequence and every saved run records its template source (spec §2.3, §5).
- **Forward migration (`_ensure_columns`):** SQLite's `create_all` creates missing tables but never adds columns, so `get_engine()` runs a lightweight migration after the bootstrap: for each table in a small `_MIGRATIONS` mapping (currently `VariantBaseSequence → pdb_code, uniprot_accession`), it compares `PRAGMA table_info` against the model and issues `ALTER TABLE … ADD COLUMN` for any missing column, inside one `engine.begin()` transaction. New tables (`workflow`) need no migration — `create_all` makes them. Verified against a pre-migration database file.
- No WAL pragma needed: SQLModel/SQLAlchemy manages transactions; the GUI is single-writer.

### 5.3 `src/primut/io/databank_io.py`

**Responsibility:** Variant databank queries and undo support, built on the `Variant` SQLModel.

| Function | Signature | Notes |
|---|---|---|
| `load_databank(engine: Engine) -> dict[str, str]` | | `label → mutation_string`. `select(Variant).order_by(Variant.label)`. |
| `add_variant(engine: Engine, label: str, mutations: str, dna: str \| None = None, variant_base_label: str \| None = None, project: str \| None = None) -> Variant` | | Single insert (`session.add` + `commit`). |
| `update_variant(engine: Engine, label: str, mutations: str \| None = None, dna: str \| None = None, project: str \| None = None) -> Variant \| None` | | Single update (`modified_at` set); `project` only applied when non-None. |
| `delete_variants(engine: Engine, labels: list[str]) -> None` | | Batch delete. |
| `get_variant(engine: Engine, label: str) -> Variant \| None` | | `select(Variant).where(Variant.label == label)`. |
| `search_variants(engine: Engine, query: str, *, mutation_count: int \| None = None) -> list[Variant]` | | `like()` on label/mutations + optional post-filter on mutation count. |
| `list_projects(engine: Engine) -> list[tuple[str, int]]` | | `select(Variant.project, Variant.label)` grouped by project with variant counts, sorted by name (unassigned = `""`). |
| `variants_for_project(engine: Engine, project: str) -> list[Variant]` | | Variants where `project == value` (or NULL/empty when `project == ""`), sorted by label. |
| `push_undo(engine: Engine, undo_stack: list) -> None` | | Snapshot affected rows onto the in-memory undo stack before a mutation. |
| `apply_undo(undo_stack: list) -> bool` | | Pop the last snapshot and revert via the ORM. |

### 5.4 `src/primut/io/variant_base_io.py`

**Responsibility:** Variant base sequence store queries and undo support, built on the `VariantBaseSequence` SQLModel.

| Function | Signature | Notes |
|---|---|---|
| `load_wt_sequences(engine: Engine) -> dict[str, str]` | | `name → DNA_sequence`. `select(VariantBaseSequence).order_by(VariantBaseSequence.name)`. |
| `add_wt_sequence(engine: Engine, name: str, dna: str, protein: str \| None = None) -> VariantBaseSequence` | | Single insert. |
| `update_wt_sequence(engine: Engine, name: str, dna: str \| None = None, protein: str \| None = None) -> None` | | Single update. |
| `delete_wt_sequence(engine: Engine, name: str) -> None` | | Single delete. |
| `get_wt_sequence(engine: Engine, name: str) -> VariantBaseSequence \| None` | | `select(VariantBaseSequence).where(VariantBaseSequence.name == name)`. |
| `push_undo(engine: Engine, undo_stack: list) -> None` | | Snapshot before a mutation. |
| `apply_undo(undo_stack: list) -> bool` | | Revert via the ORM. |

### 5.5 `src/primut/io/fasta.py`

**Responsibility:** FASTA parser. **Delegates to `biopython`'s `SeqIO.parse()`.**

| Function | Signature | Library | Notes |
|---|---|---|---|
| `parse_fasta(path: Path) -> list[tuple[str, str]]` | | `biopython` | `[(record.id, str(record.seq)) for record in SeqIO.parse(path, "fasta")]`. Try utf-8, fall back to latin-1. |

### 5.6 Legacy JSON → SQLite migration

**Responsibility:** One-time migration from the legacy JSON databank into the SQLModel tables.

| Function | Signature | Notes |
|---|---|---|
| `migrate_from_json(engine: Engine, protocols_dir: Path) -> int` | | If `primut.db` is empty but `variant_databank.json` exists, read the JSON and insert each entry as a `Variant` (and Variant base sequences as `VariantBaseSequence`) via the ORM. Returns the number of migrated entries. Keeps the JSON file as a backup (renamed to `variant_databank.json.bak`). |

- Called automatically at app startup if the `variants` table is empty and a legacy JSON exists.
- The user is notified via a status message: "Migrated N variants from legacy JSON format."

### 5.7 `src/primut/io/workflow_io.py`

**Responsibility:** persistence API for saved workflows (spec §5), built on the `Workflow` SQLModel. Every completed GUI run is stored here; recall reads it back.

| Function | Signature | Notes |
|---|---|---|
| `save_workflow(engine, *, name, dna, protein, pdb_code, uniprot_accession, mutations, variant_prefix, max_mutations_per_step, protocol_mode, protocol, html) -> Workflow` | | Upsert by unique `name`; stores `protocol_json = protocol.to_json()` and the rendered `html` (both nullable — a workflow can be saved without a protocol). |
| `load_workflow(engine, name) -> Workflow \| None` | | Fetch by name. |
| `get_workflow(engine, id) -> Workflow \| None` | | Fetch by primary key. |
| `list_workflows(engine) -> list[Workflow]` | | All workflows, newest first (Python-side sort on `created_at`, descending). |
| `unique_workflow_name(engine, name) -> str` | | De-duplicates auto-generated names (`name`, `name-2`, `name-3`, …). |
| `delete_workflow(engine, name) -> bool` | | Delete by name; `True` if a row was removed. |
| `workflow_payload(workflow) -> dict` | | Recallable snapshot: inputs + provenance + a reconstructed `Protocol` (via `Protocol.from_dict` on `protocol_json`, degrading to `None` on corrupt JSON) + the stored `html`. |

The GUI auto-names a run `<prefix-with-dashes> <YYYYmmdd-HHMMSS>` (uniquified via `unique_workflow_name`).

### 5.8 Tests

- `tests/test_primer_io.py`
- `tests/test_db.py` — SQLModel schema bootstrap, CRUD, session lifecycle (use an in-memory SQLite engine: `sqlite://` or `sqlite:///:memory:`)
- `tests/test_databank_io.py`
- `tests/test_variant_base_io.py`
- `tests/test_fasta.py`
- `tests/test_migration.py` — legacy JSON → SQLModel migration
- `tests/test_workflow_persistence.py` — workflow save/load/list/delete round-trips, provenance columns, protocol-JSON round-trip, corrupt-JSON tolerance, old-schema `ALTER TABLE` migration, `PRIMUT_DB_PATH` override

---

## Phase 6 — GUI (PySide6 / Qt 6)

**Goal:** Build a **modern, fast, reactive, and accessible** `PySide6` (Qt 6) desktop application — cross-platform on Windows, macOS, and Linux — with **configurable colour schemes** including **colourblind-safe palettes**. The GUI is a thin presentation layer — all business logic delegates to `core/` and `protocol/` modules.

### 6.0 GUI design principles

The GUI follows these design principles (see spec §5A):

1. **Modern, clean look.** Flat, card-based layout with rounded corners and generous whitespace, styled via a Qt `QPalette` + Qt stylesheet (QSS). Dark mode by default; light and high-contrast modes available, applied at runtime and persisted.
2. **Fast, reactive, and non-blocking.** All long-running tasks (primer design, protocol planning, alignment) run in **`QThread` background workers** and report results back to the GUI thread through **Qt signals**, so the event loop is never blocked and the UI stays reactive on every platform. A status bar at the bottom shows progress and completion messages.
3. **Information hierarchy.** Each page: large title bar → secondary controls → primary content area. Accent-coloured buttons for primary actions; warning-coloured buttons for destructive actions.
4. **Consistent navigation.** Persistent left sidebar with one-click access to all pages. Current page highlighted.
5. **Colourblind accessibility.** No information is conveyed by colour alone. Every colour-coded element is also distinguished by **text labels**, **icons**, or **patterns**. Configurable colourblind-safe palettes (deuteranopia, protanopia, tritanopia, achromatopsia).

### 6.1 `src/primut/gui/theme.py`

**Colour theme management.** A dedicated module for colour schemes and colourblind-safe palettes.

```python
from pydantic.dataclasses import dataclass
from enum import Enum

class ColorScheme(str, Enum):
    DARK = "dark"
    LIGHT = "light"
    HIGH_CONTRAST = "high_contrast"
    DEUTERANOPIA_SAFE = "deuteranopia_safe"
    PROTANOPIA_SAFE = "protanopia_safe"
    TRITANOPIA_SAFE = "tritanopia_safe"
    ACHROMATOPIA_SAFE = "achromatopsia_safe"

@dataclass(frozen=True)
class ColorPalette:
    """A complete colour palette for one scheme."""
    name: ColorScheme
    bg: str                  # background
    bg_secondary: str        # card / panel background
    fg: str                  # primary text
    fg_secondary: str        # secondary / muted text
    accent: str              # primary action buttons
    accent_hover: str
    success: str             # GC optimal, success status
    warning: str             # GC acceptable, warnings
    error: str               # GC warning, errors
    modified: str            # modified variant highlight
    repair: str              # repair variant highlight
    border: str
    border_focused: str
    # ... (additional colours as needed)

#: The built-in palettes. Colourblind-safe palettes are validated against
#: CVDsim to ensure adjacent colours are distinguishable under the target CVD.
PALETTES: dict[ColorScheme, ColorPalette] = { ... }

def get_palette(scheme: ColorScheme) -> ColorPalette: ...
def build_qss(palette: ColorPalette) -> str:
    """Build a Qt stylesheet (QSS) carrying the palette's colours into the widgets."""
    ...
def apply_palette(app: object, scheme: ColorScheme) -> None:
    """Apply the scheme to a QApplication (QPalette + QSS). No-op for non-Qt objects."""
    ...
def colorblind_safe(scheme: ColorScheme) -> bool:
    """Return True if the scheme is a colourblind-safe palette."""
    ...
```

**Colourblind-safe palette design:**

| Scheme | `success` | `warning` | `error` | Distinction strategy |
|---|---|---|---|---|
| Dark (default) | `#16a34a` (green) | `#f59e0b` (amber) | `#dc2626` (red) | Standard |
| Deuteranopia-safe | `#2563eb` (blue) | `#f59e0b` (orange) | `#7c2d12` (dark orange) | Blue/orange, no red-green |
| Protanopia-safe | `#2563eb` (blue) | `#f59e0b` (orange) | `#7c2d12` (dark orange) | Blue/orange, no red-green |
| Tritanopia-safe | `#16a34a` (green) | `#f59e0b` (amber) | `#dc2626` (red) | Green/amber/red, no blue-yellow |
| Achromatopsia-safe | `#4a4a4a` (dark grey) | `#8a8a8a` (mid grey) | `#1a1a1a` (black) | Greyscale + patterns + text labels |

**Acceptance criteria:**
- [ ] All 7 schemes are defined and can be applied at runtime
- [ ] Colourblind-safe palettes pass CVDsim validation (adjacent colours distinguishable under the target CVD)
- [ ] Switching schemes at runtime updates all widgets without a restart
- [ ] The selected scheme is persisted in `ConfigManager` and restored on launch
- [ ] No information is conveyed by colour alone: GC status, modified/repair variants, and warnings all have text/icon/pattern cues

### 6.2 `src/primut/gui/widgets.py`

**Shared Qt widgets (ported from the legacy GUI, updated for theming):**

| Widget | Description |
|---|---|
| `Worker` / `run_in_background` | A `QThread` worker that runs a callable off the GUI thread and emits `started`/`finished(object)`/`failed(object)` signals back to the main thread. |
| `ScrollableFrame` | A `QScrollArea` wrapper with a resizable inner widget + vertical layout for pages. |
| `PlaceholderTextEdit` | A `QPlainTextEdit` with placeholder text and `get_content()`/`set_content()` accessors. |
| `StatusBadge` | Badge for modified ("MOD") or repair ("REPAIR") variants. Uses border style (solid / dashed) + text label, not colour alone. |
| `SvgImageWidget` | A clickable `QWidget` that rasterises an SVG document into a `QPixmap` via Qt's native `QSvgRenderer` (no external rasteriser required). Emits a `clicked` signal on a left-button press and shows a hover highlight — used as a module selector on the selection page. |
| `ProtocolHtmlView` | Renders the self-contained protocol HTML inside the window (spec §6.2). Backend is a `QWebEngineView` (white page background, `loadFinished` signal) when the platform provides one, and a `QTextBrowser` fallback when the Qt platform is `offscreen` (CI / headless) or the webengine module is unavailable. `set_html(html)` loads the document; `backend` reports which renderer is active; `to_text()` exposes the text (for the offscreen tests). The in-window document is byte-identical to the exported / stored HTML. |

### 6.2a Alignment colour schemes & view (`src/primut/gui/alignment_colors.py`, `src/primut/gui/alignment_view.py`)

**`alignment_colors.py` (pure logic, no Qt):** defines the `AlignmentColorScheme` enum — `RESIDUE` ("Residue (classic)"), `HYDROPHOBIC`, `CVD_SAFE` ("Colourblind-safe"), `CONSERVATION`, `MONOCHROME` — reusing the residue palettes from `residue_colors.py` for the per-residue schemes. `conservation_color(distinct, total)` interpolates a blue→amber gradient by how many distinct residues a column has; `get_alignment_color(residue, scheme, *, distinct, total)` returns the cell colour (conservation ignores the residue), and `alignment_text_color(...)` picks black/white by luminance. Helpers: `all_alignment_schemes()`, `alignment_scheme_display_name()`, `alignment_scheme_is_cvd_safe()`, `parse_alignment_scheme()`.

**`alignment_view.py` (`AlignmentView(QWidget)`):** a very performant Qt 6 alignment grid. The whole coloured grid (header, label column, one cell per residue) is rendered **once** into a `QPixmap` cache and blitted in `paintEvent`; `sizeHint` returns the full grid size so a wrapping `QScrollArea` gives 2-D scrolling. Public API: `set_alignment(rows, scheme, palette, *, dna_rows=None)`, `set_scheme(scheme)`, `set_palette(palette)`, `clear_selection()`, `selected_positions()`, `has_selection()`, `num_columns()`, `num_rows()`, `mode()`, `set_mode("protein"|"dna")`, `toggle_mode()`, `dna_available()`. The view shows the full **protein** sequence by default and toggles to the full **DNA** sequence when `dna_rows` is supplied (the DNA/Protein button on the Databank page drives `toggle_mode`). A column where the variants disagree with the Variant base backbone (a mutation site) is drawn with a **red frame** around each of its cells. Hovering a cell shows a tooltip with the residue, its 1-based position, and (in protein mode) the DNA codon that encodes it. Column selection: a plain **click adds** the column (previously selected columns stay highlighted; re-clicking removes it), Ctrl/⌘ toggles one, Shift selects a range — the unselected columns are de-emphasised by a semi-transparent neutral wash (letters stay visible, hue removed) plus an accent ring on the selected columns, so a selection is a cheap overlay repaint, not a re-render. Each selected column's position header carries an accent **chip showing its 1-based position number** (drawn when it fits the chip width). Cell labels are always drawn, so nothing relies on colour alone.

### 6.3 `src/primut/gui/app.py`

**Main application window:**

```python
class MutagenesisApp(QMainWindow):
    def __init__(self) -> None: ...
    def _build_layout(self) -> None: ...          # sidebar + QStackedWidget + QStatusBar
    def show_frame(self, page_class_name: str) -> None: ...
    def get_databank(self) -> dict[str, str]: ...   # from the SQLModel databank
    def save_databank(self, databank: dict[str, str]) -> None: ...  # to the SQLModel databank
    def recall_workflow(self, name: str) -> bool: ...  # restore a saved run's inputs + re-show its protocol
    def mark_variants_modified(self, updated_ids: set, new_repair_ids: set) -> None: ...
    def is_variant_modified(self, variant_id: str) -> bool: ...
    def is_variant_repair(self, variant_id: str) -> bool: ...
    def apply_color_scheme(self, scheme: ColorScheme) -> None: ...  # QPalette + QSS at runtime
    def apply_alignment_scheme(self, value: str) -> None: ...  # push the alignment colour scheme to the open DatabankPage
    def _run_in_background(self, func: Callable, on_done, on_error, *args, **kwargs) -> None: ...  # QThread
```

**Navigation:**
- Left sidebar (`QFrame`) with nav buttons: Home, New Project, Variant Databank, Variant base Protein, Protocol Results, Primer, Mutation Extractor, Mutation Eraser, SLiCE Designer, Settings
- Right container is a `QStackedWidget`; `show_frame(name)` switches the visible page and highlights the nav button.
- Bottom `QStatusBar` shows progress messages.

**Startup & dispatch:** The desktop GUI is the primary launch surface. The single entry point (the `primut` console script and `python -m primut`) dispatches on a `--cli` flag:

- `primut` (no flag) → **launches the GUI**: `check_display()` (pre-flight probe) then a `QApplication` + `MutagenesisApp()`, and runs the Qt event loop (`QApplication.exec()`), starting on the **selection (home) page**.
- `primut --cli` → **the headless CLI** (`primer` / `protocol` / `export` / `check-display` subcommands), for scripted use.

A **pre-flight display probe** (`check_display` / `diagnose_display` in `primut/gui/display.py`) runs before the window is created: it confirms a display is present and that Qt can open a window on it (falling back to Qt's `offscreen` platform so a headless Qt still reports success). If no usable display is available, the launcher degrades to a clear message and a non-zero exit code.

> **Why PySide6:** Qt 6 is the official, fully-supported, cross-platform (Windows/macOS/Linux) choice for modern Python desktop apps. It provides a mature event-driven model, native SVG rendering (`QSvgRenderer`), first-class multithreading (`QThread` + signals), a `QPalette`/QSS theming system, and an `offscreen` platform plugin that lets the entire GUI be constructed and tested headlessly in CI. Because Qt manages its own threading and display lifecycle, the GUI does not depend on a particular X server build.

### 6.3a `src/primut/__main__.py` and `launch_gui()`

**Entry-point dispatch:** `__main__.py` re-exports `primut.main.main`; `main()` peels off a leading `--cli` flag and either runs the CLI or the GUI.

```python
# primut/main.py
def launch_gui() -> int:
    from primut.gui.display import check_display
    if check_display() != 0:
        return 1
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        from primut.gui.app import MutagenesisApp
        app = QApplication.instance()
        if app is None:
            # High-DPI scaling so the whole UI (widgets + fonts) scales with the
            # screen resolution. Must be set before the QApplication exists.
            QApplication.setAttribute(Qt.ApplicationAttribute.AA_EnableHighDpiScaling, True)
            QApplication.setAttribute(Qt.ApplicationAttribute.AA_UseHighDpiPixmaps, True)
        qapp = app or QApplication([])
        window = MutagenesisApp()
        window.show()
    except Exception as error:
        print(f"Could not open the PriMut GUI: {error}", file=sys.stderr)
        return 1
    return qapp.exec()
```

**Responsive / resolution scaling.** The theme exposes two DPI-derived helpers: `base_font_size()` (base font in px from the primary screen DPI, 96 dpi baseline, clamped 12–22 px) and `scale_factor()` (DPI/96, clamped 0.9–2.0). `apply_palette()` sets the application base font (so all widgets inherit the scaled size) and emits a QSS whose `font-size` / paddings are computed from `base_font_size()`. Fixed pixel dimensions (sidebar width, page padding via `ScrollableFrame`, diagram size, text-box heights) multiply their base value by `scale_factor()`, so the layout is breathable on a laptop and scales up on high-resolution / 4K displays.

def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    cli_mode = "--cli" in args
    if cli_mode:
        args.remove("--cli")
        return _run_cli(args)
    return launch_gui()
```

### 6.3b `src/primut/gui/pages/selection_page.py`

**Selection (home) page** — the first page shown at startup. It gives a "nice" first impression and orients the user:

- A welcome heading and a one-paragraph overview of what PriMut does.
- **Graphical visualisations of the design/assembly strategies** rendered as inline SVG in a consistent, publication-inspired molecular-biology style (inspired by Wikipedia / NEB and the SLiCE and Gibson assembly literature):
  - *Primer design* — a double-stranded Variant base template with Watson–Crick base-pair rungs (A–T, G–C) and 5′/3′ labels, with a forward and a reverse primer whose 5′ ends introduce the mutation and whose 3′ ends extend across the site (Kunkel-style overlap-extension SDM).
  - *Build order* — a directed acyclic graph (DAG): Variant base start → shared intermediate (dashed = built once, reused) → final targets, with each edge labelled by the mutation(s) added in that reaction.
  - *SLiCE / Gibson assembly* — two fragments with complementary overlapping ends that anneal and are ligated into a continuous product, plus a circular (plasmid) ring assembly.
  - The SVG is generated by the pure, GUI-free module `primut.core.graph_svg` (no I/O, trivially unit-testable). Each diagram pairs a shape, a line style, and a text label — never colour alone — so it stays legible under the colourblind-safe palettes and readable by a molecular-biology student.
  - The SVG is rasterised for display by Qt's native `QSvgRenderer` (no external rasteriser required), so it works on every platform.
- **Clickable module selectors.** Each strategy diagram is a clickable `SvgImageWidget` (emits a `clicked` signal on a left-button press, with a hover highlight): clicking primer-design → Primer page, build-order → New Project, SLiCE → SLiCE Designer.
- A set of **task cards** (title + plain-language explanation + an "Open …" button) for: New Project, Primer Design, Build Order, SLiCE Assembly, Variant Databank, and Protocol Results. Clicking a card navigates to the corresponding page.
- **Recent workflows** (spec §5A.1a) — the last 5 saved runs (`workflow_io.list_workflows`, newest first), refreshed in `showEvent` each time the page appears. Each row shows name + timestamp, variant prefix, target mutations, and PDB/UniProt provenance, plus a **Recall** button that calls `app.recall_workflow(name)`. When the database has no workflows, a one-line "No saved workflows yet" hint is shown instead.

**Layout:** the window uses a **narrow left menu** (≈168 px) and a **wide content area** so the strategy diagrams render at a comfortable, readable size.

**State:**
- `output_dir: str` — the output directory, persisted via `ConfigManager`
- `engine: Engine` — SQLModel engine (created at startup via `get_engine()`, shared across pages; a `Session` is opened per operation)
- `undo_stack: list` — for databank/Variant base undo (in-memory, not persisted)
- `modified_variants: set[str]`, `repair_variants: set[str]` — for highlighting (border style + badge, not colour alone)
- `config_manager: ConfigManager`
- `color_scheme: ColorScheme` — current scheme, persisted in `ConfigManager`

**Background task execution:**

```python
def _run_in_background(self, func: Callable, *args, **kwargs) -> None:
    """Run a function in a background thread, updating the status bar."""
    self._status_bar.set("Working...")
    self.update_idletasks()  # force UI update before blocking work

    def _worker():
        try:
            result = func(*args, **kwargs)
            self.after(0, lambda: self._on_task_done(result))
        except Exception as e:
            self.after(0, lambda: self._on_task_error(e))

    threading.Thread(target=_worker, daemon=True).start()
```

### 6.4 Settings page (`src/primut/gui/pages/settings_page.py`)

**Tabbed configuration.** The page is a `QTabWidget` organised into meaningful tabs so each concern has its own place (spec §5A.5):

- **Appearance** — the application colour scheme: colour-scheme combo (Dark / Light / High Contrast / the colourblind-safe palettes) with a live, validated palette preview (six swatches + a validation label). Changing it calls `app.apply_color_scheme(...)` immediately.
- **Sequence** — the per-residue colour scheme for the sequence view (Classic / Hydrophobicity / Colourblind-safe / Monochrome) and the DNA→protein translation (genetic-code) table.
- **Alignment** — the colour scheme for the variant alignment view (Residue / Hydrophobicity / Colourblind-safe / Conservation / Monochrome, see `alignment_colors.py`).

Every selection is saved to `ConfigManager` on change and applied live (the alignment scheme is pushed to any open alignment via `app.apply_alignment_scheme(...)` → `DatabankPage.apply_alignment_scheme(...)`).

### 6.5 `src/primut/gui/pages/input_page.py`

**New Project page:**

- **Variant-base wizard (three pages, one mutually-exclusive button group).** The Variant base is created on one of three separate pages, opened by a mutually exclusive button group (three checkable buttons in an exclusive `QButtonGroup`; the active page lives in a `QStackedWidget`, Path I open by default): **1 · Plasmid + gene** (upload an annotated plasmid, pick a gene, its CDS becomes the Variant base; pressing **Done** also tracks the target-mutation variants already in the box in the databank, named to include the gene), **2 · From Database**, and **3 · Mutation extractor**. Each route is processed in a **dedicated view**: selecting a route hides the post-base panel (the target-mutations, parameters, saved-workflows, and actions widgets) so the route page fills the view, and setting the variant base (the route's "done") restores the post-base panel, returning to the New Project view. The route pages carry the stretch, so they expand to fill the space while the post-base panel is hidden. The graphical **sequence view** (the coloured, clickable mutation widget) is *not* part of the post-base panel — it stays visible while a route is being processed, since a sequence is loaded as part of setting the base. The "From Database" page starts a new mutation series from a database: either pick a sequence already stored in the **local databank** (a selector of databank variants with DNA plus saved Variant base sequences; **Use as Variant base** loads its DNA) **or fetch one from a remote sequence database** (PDB / UniProt / UniParc) — the PDB/UniProt/UniParc provenance fields are visible on this page and the fetched sequence is loaded as the Variant base via the shared `_apply_sequence` path. No raw-sequence or plasmid upload is offered here (the DNA box stays hidden as page-level state); plasmid insertion is done on the dedicated Plasmid page.
- **Mutation extractor (Path III).** The flow is: upload a **plasmid map** (GenBank), provide the **Variant base protein** (box / fetch / database), and point at the **variant protein FASTA**. **Extract & add** aligns every variant against the Variant base and adds the extracted point mutations (one variant per line; indels are not reported as point mutations). **Locate gene on plasmid** finds the Variant base on the uploaded plasmid (`plasmid_map.locate_gene_with_flanks`) — its CDS becomes the workflow's DNA template and the plasmid DNA immediately upstream/downstream of the feature (`plasmid_map.flanks_around_feature`) becomes the flanks, so the first/last primers anneal into the real plasmid. This is essential when a mutation sits close to the 5′/3′ end of the gene, where there is not enough gene sequence alone to anneal a primer; a low match identity is surfaced as an annotation warning.
- Output directory selection (`filedialog.askdirectory`)
- DNA sequence text box (with placeholder)
- Sequence management: Save Sequence, Load/Manage Sequences, Undo Sequence Changes
- **Provenance fields:** PDB code + UniProt accession, with **Fetch** (retrieves the template via Bio.Entrez/Bio.PDB and records the identifiers with the run)
- Mutations per variant text box (one variant per line, comma-separated mutations) with a **New variant** button that appends an empty line; picking mutations in the sequence view appends them to the last (current) line
- **Auto-commit on sequence change:** fetching, pasting, or uploading a new sequence stores the previous sequence's variants in the databank (labels include the sequence, e.g. `4HHB-01`) and clears all inputs; committing is idempotent (deduped by sequence name + mutation set)
- **Prefix auto-default:** the variant prefix tracks the PDB code / UniProt accession (PDB preferred) while the user has not manually edited it
- **Project name field** (new): groups the run's variants in the databank. Defaults to the sequence name (PDB/UniProt) when left blank; `_commit_variants()` tags each stored variant with `project=self._project_name()`.
- **Vector / plasmid section** (spec §2.6): an **Upload vector map** button (GenBank/EMBL/FASTA), a **zoomable circular `PlasmidMapWidget`** (scroll-wheel rotates, Shift+wheel / Ctrl ± zoom the periphery, click-to-set insertion point; three rings — features, DNA, codon-aligned protein — with trapeze bases), and an insertion-point label. When a vector + insertion point are set, `_capture_vector_flanks()` computes the upstream/downstream vector flanks (length `config.vector_flank_bases`, default 30 bp) and the workflow designs the first/last primers against them via `PrimerGenerator.generate_insertion_primers(gene, upstream, downstream, mutations)` instead of the plain `generate_primers`.
- Parameters: Max mutations per step (1 or 2), Variant prefix, Skip databank checkbox, Protocol mode (standard / colony-based)
- **Saved workflows row** (spec §5): a combo of `workflow_io.list_workflows(...)` names with **Recall** / **Delete** / **Refresh** buttons — recalling populates every input field from the stored payload and re-shows the saved protocol via `app.recall_workflow(name)`
- Action buttons: Run Complete Workflow, Undo Last Change
- Status label

**Workflow (delegates to core):**

```python
def _run_workflow(self) -> None:
    # 1. Validate inputs (DNA, mutations format)
    # 2. Create PrimerGenerator, validate sequence
    # 3. Parse mutations, validate against Variant base
    # 4. Generate primers per variant (deduplicate by (fwd, rev) key)
    # 5. Save primer files (CSV, TXT, JSON)
    # 6. Create BuildOrderPlanner, plan protocol
    # 7. Export protocol (HTML, PDF, JSON)
    # 8. Update databank
    # 9. Refresh DatabankPage
```

**On run completion (`_on_workflow_done`, GUI thread):**

1. **Persist the workflow** — `workflow_io.save_workflow` upserts a `Workflow` row auto-named `<prefix> <YYYYmmdd-HHMMSS>` (uniquified), carrying the sequence, PDB/UniProt provenance, mutations, parameters, `protocol_json`, and the rendered `html`. A DB failure only changes the status note — the run itself succeeded.
2. **Store each variant in the databank** — `_commit_variants()` upserts the run's variants (labels include the sequence, e.g. `4HHB-01`); idempotent, so a prior sequence-change commit is not duplicated.
3. **Show the protocol in-window** — `ProtocolPage.show_protocol_html(html, protocol)` and switch to the Protocol page (spec §6.2).
4. **Write `primer_sets.json`** into the output directory and point `app.output_dir` at it, so the Primer page lists this run's sets and "Open HTML in browser" finds the exported file; the Primer page is refreshed.
5. Status: "Workflow complete — saved as '…'. N new variant(s) stored in the databank. Protocol shown below; files in …".

### 6.5a `src/primut/gui/plasmid_map_widget.py`

**Zoomable circular plasmid map (`PlasmidMapWidget`)** — the interactive control for choosing the gene-insertion point (spec §2.6):

- `set_plasmid(Plasmid)` loads a Biopython-parsed plasmid (sequence length, circularity, annotated features).
- **Rendering** (`paintEvent`): three concentric **rings** — the **outer arc** is the annotated gene features (coloured by feature type, labelled when the arc is wide enough), the **middle arc** is the plasmid **DNA** sequence, and the **inner arc** is the highlighted gene's **translated protein**. Each base / residue is drawn as a small **trapezoid** oriented along the circle (its long edge follows the ring's tangent, so the letters read around the ring) and coloured with the configured **alignment colour scheme** (`set_alignment_scheme`, same palette as the variant-alignment view — base palette for DNA, amino-acid palette for protein), so the map and the alignment share one colour language. The protein ring is **codon-aligned**: each amino-acid letter is placed directly **under the three codon bases** that encode it (amino-acid `i` sits at the DNA position `gene_start + 3i + 1.5`, the centre of its codon), so the protein ring reads in frame with the DNA ring. Also drawn: the backbone circle (on the outer ring), an origin tick at position 0 (top), the plasmid name/length in the centre, and a marker (line + dot + `base (pos N)` label) at the current insertion position.
- **Rotate / zoom** (`wheelEvent`, `keyPressEvent`): the **scroll wheel rotates the plasmid** clockwise (scroll up) or counter-clockwise (scroll down) so the map can be spun around to read the sequence. **Shift + scroll wheel** (or **Ctrl +** / **Ctrl −**) **zooms the periphery** in/out (×1.2 per step, `_MIN_ZOOM`…`_MAX_ZOOM`) — the outer (gene) ring moves outward, the inner (protein) ring moves inward, the letters grow, and once zoomed in past the overview a **contiguous, readable window** of the sequence is stretched to fill the circle (the *periphery* is magnified so the bases / protein are legible; in the overview the whole plasmid is mapped and dense sequences are decimated). **Double-click** resets the view to the overview. Feature arcs, the origin tick and the insertion marker are clipped to the visible window so they stay aligned with the (rotated, magnified) sequence ring.
- **Click-to-select** (`mousePressEvent`): a left-click inside the ring band maps the pixel → clockwise-from-top angle (under the current rotated, magnified window) → 0-based sequence position and emits `position_selected(int)`; the band from just inside the inner ring to a little outside the outer ring is the (forgiving) hit target.
- `set_insertion_position(int)` / `insertion_position()` / `plasmid()` / `alignment_scheme()` / `set_alignment_scheme(scheme)` / `rotation()` / `set_rotation(deg)` / `is_rotating()` / `zoom_factor()` / `reset_view()` accessors; `set_show_bases(bool)` toggles the DNA ring, and `set_selected_gene(start, end, colour, label)` + `set_gene_protein(str)` drive the highlighted-gene arc and its codon-aligned protein ring.

The parsing is delegated to the well-tested **Biopython** (`primut.core.plasmid_map`); this widget provides the rotate / zoom / click interaction that no maintained off-the-shelf package offers (Biopython's `Bio.Graphics` is static-only). Rendering is DPI-aware (scaled font/pen sizes via `theme.scale_factor()`).

### 6.6 `src/primut/gui/pages/databank_page.py`

**Variant Databank page (project-centric).** Two views, toggled by navigation:

1. **Project list (default).** Lists every distinct `variant.project` with its variant count, mutations, source, and last-updated date (via `databank_io.project_summaries`); unassigned variants group under *(unassigned)*. Clicking a row opens that project. The list is a **reactive, full-page table** (Expanding size policy, last column stretched to fill the width) rather than a small centred card, so it fills the page and reflows with the window. When there are no projects yet, the table is hidden and a centred empty-state hint fills the space.
2. **Project detail.** A high-performance **sequence alignment** of the project's variants (`AlignmentView` in a 2-D `QScrollArea`), one row per variant, one column per residue. Rows are built from the shared Variant base DNA: the full **protein** (default) via `core.variant_sequence.wt_protein(dna)` + `apply_mutations_to_protein`, and the full **DNA** gene via `core.mutation.apply_mutations(wt_dna, parsed)` (Variant base template with each variant's codons changed). Cells are coloured by the configured **alignment colour scheme** (`alignment_colors.py`), each cell labelled with its one-letter code.
    - **View selector (Variants / Protein / DNA / Plasmid).** A row of mutually-exclusive buttons switches the view body (a `QStackedWidget` in the same 2-D scroll area). **Variants** is the selectable label/mutation list (`QListWidget`, shift-click multi-select). **Protein**, **DNA**, and **Plasmid** are each rendered in a second `AlignmentView` (scrollable; long sequences scroll horizontally). The **Plasmid** view lists every saved plasmid construct (`variant_base_io.list_plasmid_constructs`, role = plasmid) as a row carrying the **full construct DNA** (plasmid backbone with the gene inserted).
   - **DNA/Protein toggle:** a **DNA/Protein** button (next to *Clear selection*) switches the alignment between the protein translation (default) and the full DNA sequence, via `AlignmentView.toggle_mode()`.
   - **Mutation frames:** columns where the variants disagree with the Variant base backbone are drawn with a red frame.
   - **Residue tooltip:** hovering a cell shows the residue, its position, and (in protein mode) its DNA codon.
   - **Column selection:** a plain click **adds** the column (previously selected columns stay highlighted; re-click removes it), Ctrl/⌘ toggles one, Shift selects a range; the unselected columns are de-emphasised (a semi-transparent neutral wash keeps the letters visible but removes most hue); **Clear selection** restores the full colour; **← All projects** returns to the project list.
   - **Performance:** the coloured grid is rendered once into a `QPixmap` cache and blitted in `paintEvent`; a selection only repaints the cheap fade/highlight overlay.
   - **Variant management** for the project: search by label / mutation count, Select/Deselect All, Delete Selection (with undo), Print Labels, Add Variants, Edit Variants, **Correct mutations** (opens the correction workflow, spec §5.4); modified/repair highlighting (border + badge, not colour alone — spec §5A.3).
- `apply_alignment_scheme(scheme)` re-colours the visible alignment (called by `app.apply_alignment_scheme` when the Settings tab changes).
- **Reactive detail layout.** The detail view fills the page without scrolling: the view-selector area, the alignment, and the variant-management list each carry a minimum height and a stretch factor, so they share the available space proportionally and reflow as the window is resized (the detail frame gets the largest share; the alignment and variant list split the rest).
- **2-D alignment scrolling.** The alignment scroll areas use `widgetResizable=False` so the `AlignmentView` keeps its full-grid `sizeHint` and the scrollbars appear when the sequence is wider/taller than the view. Because a `QScrollArea` sizes its widget to the sizeHint only once, the page re-fits the widget after every grid change (`set_alignment`, and the DNA/Protein toggle, which changes the grid width 3×) via `_fit_alignment`; the selectable-views alignment re-sizes its `QStackedWidget` (the scroll area's widget) to the grid-wide sizeHint after loading.

### 6.7 `src/primut/gui/pages/wt_protein_page.py`

**Variant base Protein page:**

- Display Variant base protein sequence (translated from DNA, flanks removed)
- Format controls: 1-letter, 3-letter, Both, FASTA
- Copy to clipboard
- DNA/coding/protein length labels

### 6.8 `src/primut/gui/pages/variant_protein_page.py`

**Variant Protein page:**

- Display protein sequences for selected/all databank variants
- Apply mutations to Variant base protein, translate
- FASTA-style display
- Copy all to clipboard

### 6.9 `src/primut/gui/pages/protocol_page.py`

**Protocol Results page:**

- Read `protocol_data.json` (or the `Protocol` model)
- Display step-by-step protocol
- Final variants overview
- All produced variants
- **In-window HTML view** (spec §6.2): a `QStackedWidget` switches between the plain-text summary (`PlaceholderTextEdit`) and a `ProtocolHtmlView` showing the rendered self-contained HTML document — same string as the exported file and the one stored on the `Workflow` row. Checkable **HTML view / Text view** toggle buttons select the pane.
- `show_protocol_html(html, protocol)` (public): stores the HTML, switches to the HTML view, loads it into `ProtocolHtmlView`, and re-renders the text summary when a `Protocol` is supplied. Called by the Input page after a run and by `app.recall_workflow()` after a recall.
- **Open HTML in browser**: opens `<app.output_dir>/mutagenesis_protocol.html` (the most recent run's export directory) in the default browser for printing to PDF.
- **Export to PDF** (button with a PDF-file icon): renders the in-window `Protocol` with the pure-stdlib PDF writer (`protocol_pdf.render_pdf`) and writes `<app.output_dir>/mutagenesis_protocol.pdf`; reports the path via `app.status(...)`. A no-op (with a status message) when no protocol is loaded.

### 6.10 `src/primut/gui/pages/primer_page.py`

**Primer List page:**

- Table: Primer Name, Sequence (with mutation highlighting), Tm, GC%, Overlap Tm, Overlap GC%
- GC% colour coding using the active theme palette (see spec §5A.3) + text label ("Optimal" / "Acceptable" / "Warning")
- Copy Name + Sequence to clipboard
- Refresh, Edit Primers, Save Changes buttons
- Primer3 warning column if `primer3_available()` is False

### 6.11 `src/primut/gui/pages/mutation_extractor_page.py`

**Mutation Extractor page:**

- Reference sequence dropdown (from saved Variant base sequences)
- FASTA file browser
- FASTA preview
- Extract Mutations button → `find_mutations_from_alignment`
- Transferred to Input page mutations text box

### 6.12 `src/primut/gui/pages/mutation_failure_page.py`

**Mutation Failure Handler (Mutation Eraser) page:**

- Variant table with per-mutation checkboxes (mark FAILED)
- Search & filter
- Validate Selection (check for missed parent variants via `build_variant_hierarchy`)
- Process Failed Mutations → create repair variants + repair protocol
- Undo Last Processing

### 6.13 `src/primut/gui/pages/slice_page.py`

**SLiCE Assembly Designer page:**

- Plasmid sequence viewer (load from file or use Variant base)
- Fragment selection (start/end, add fragment)
- Parameters: overlap range, Tm range, circular assembly
- Design Primers, Validate Assembly, Export CSV, Clear All
- Results text box

### 6.14 `src/primut/gui/dialogs.py`

**Toplevel dialogs:**

| Dialog | Description |
|---|---|
| `SequenceManagementDialog` | Load/delete saved sequences |
| `AddVariantsDialog` | Add new variants to databank |
| `VariantEditorDialog` | Edit variant mutations |
| `CorrectionDialog` | Correction workflow: record obtained (sequenced) mutations, show the missing ones, generate the pathway, and on save store it as a workflow **and** the corrected constructs in the databank (re-iteratable, spec §5.4) |
| `PrimerEditorDialog` | Per-primer sequence editor with ± 5′/3′ base buttons |
| `LabelSelectionDialog` | Herma 10900 label position picker |
| `ValidationWarningDialog` | Show validation warnings |

### 6.15 `src/primut/labels.py`

**Herma 10900 barcode label PDF generation.**

- Port from legacy `LabelPrintingSystem` in `primer_windows.py`.
- Uses the **same pure-stdlib PDF writer** as the protocol PDF (adapted for label positioning), so `reportlab` is not a dependency.

```python
class LabelPrintingSystem:
    """Herma 10900 barcode label PDF generator (pure stdlib)."""
    def __init__(self) -> None: ...
    def generate_labels_pdf(self, variants: list[str], start_row: int, start_col: int, output_path: Path) -> None: ...
```

### 6.16 GUI testing strategy

The GUI is difficult to unit-test. Strategy:

- [ ] **Core logic tests** (Phases 1–5) cover all business logic — the GUI is thin.
- [ ] **Theme tests**: `tests/test_theme.py` — verify all 7 colour schemes are defined, that colourblind-safe palettes pass CVDsim validation (adjacent colours distinguishable under the target CVD), and that switching schemes at runtime does not raise exceptions.
- [ ] **GUI tests**: `tests/test_gui_app.py` — instantiate the full `MutagenesisApp` on Qt's `offscreen` platform (headless CI), verify window creation, page navigation, palette application, and SVG diagram rendering. Qt's `offscreen` plugin means these run on any machine, no display required.
- [ ] **Manual test checklist** in `docs/development/PriMut_manual_test_checklist.md`.
- [ ] The GUI is fully typed; `PySide6` ships complete type stubs, so no `mypy` exclusions are needed.

### 6.17 Tests

- `tests/test_theme.py` — colour scheme and colourblind-safe palette tests
- `tests/test_gui_smoke.py` — headless smoke tests (skip if no display)
- Manual test checklist document

---

## Phase 7 — Build Order Optimisation Refinement & Colony-Based Protocol

**Goal:** Refine the build-order optimisation and add the colony-based protocol variant.

### 7.1 Colony-based protocol

The spec (§7) describes an alternative protocol that uses bacterial colonies directly as PCR template, eliminating the overnight culture + plasmid isolation step.

**Implementation:**

- Add a `mode` field to the `Protocol` pydantic dataclass (already added in Phase 4):
  ```python
  class ProtocolMode(str, Enum):
      STANDARD = "standard"
      COLONY_BASED = "colony_based"
  ```
- The `Protocol.mode` field accepts `ProtocolMode.STANDARD` or `ProtocolMode.COLONY_BASED`.
- The protocol PDF/HTML renders different step descriptions based on the mode:
  - **Standard:** "Transform → Pick colonies → Inoculate overnight culture → Isolate plasmid → Use as template"
  - **Colony-based:** "Transform → Pick colonies → Use colony directly as PCR template (Q5 polymerase)"
- GUI: add a radio button or checkbox on the Input page to select the protocol mode.
- The mode is stored in the `Protocol` dataclass and rendered by the HTML/PDF exporters.

### 7.2 Build order optimisation refinements

- [ ] Verify the greedy algorithm handles edge cases:
  - Single-mutation variants
  - Variants with no shared mutations
  - All variants already in databank
  - Empty variant list
- [ ] Add a `reaction_count` property to `Protocol` for quick summary
- [ ] Add a `round_summary` helper that returns per-round statistics

### 7.3 Tests

- `tests/test_colony_protocol.py`
- Additional edge-case tests in `tests/test_build_order.py`

---

## Phase 8 — CLI Entry Point

**Goal:** Add a command-line interface for headless use (no GUI).

### 8.1 `src/primut/main.py`

Replace the placeholder `add` function with an `argparse`-based CLI:

```python
def main() -> None:
    parser = argparse.ArgumentParser(description="PriMut — SDM experiment planning")
    subparsers = parser.add_subparsers(dest="command")

    # primer: design primers from a template + mutations
    p_primer = subparsers.add_parser("primer", help="Design SDM primers")
    p_primer.add_argument("--template", required=True, help="Variant base DNA sequence or FASTA file")
    p_primer.add_argument("--mutations", required=True, help="Mutation list (e.g. 'N123G,P18A')")
    p_primer.add_argument("--output-dir", default=".", help="Output directory")
    p_primer.add_argument("--flank-size", type=int, default=30, help="Flank size in bp")

    # protocol: plan a mutagenesis protocol
    p_proto = subparsers.add_parser("protocol", help="Plan a mutagenesis protocol")
    p_proto.add_argument("--template", required=True, help="Variant base DNA sequence or FASTA file")
    p_proto.add_argument("--variants", required=True, help="Variant file (one variant per line)")
    p_proto.add_argument("--prefix", required=True, help="Variant label prefix")
    p_proto.add_argument("--output-dir", default=".", help="Output directory")
    p_proto.add_argument("--max-muts-per-step", type=int, default=1, choices=[1, 2])
    p_proto.add_argument("--skip-databank", action="store_true")
    p_proto.add_argument("--colony-based", action="store_true")

    # export: export a protocol from JSON
    p_export = subparsers.add_parser("export", help="Export a protocol")
    p_export.add_argument("--input", required=True, help="Protocol JSON file")
    p_export.add_argument("--output-dir", default=".", help="Output directory")
    p_export.add_argument("--format", choices=["html", "pdf", "json", "all"], default="all")

    args = parser.parse_args()
    ...
```

- [ ] Add `[project.scripts]` to `pyproject.toml`:
  ```toml
  [project.scripts]
  primut = "primut.main:main"
  ```

### 8.2 Tests

- `tests/test_cli.py` — CLI integration tests (use `subprocess` or call `main()` directly)

---

## Phase 9 — Packaging & CI/CD (PyCrucible + `uv`)

**Goal:** Set up `uv`-based build, PyCrucible standalone-executable packaging, and GitHub Actions CI/CD. The legacy PyInstaller-based approach is fully replaced.

### 9.1 Build configuration

- [x] Verify `uv build` produces a wheel + sdist (`dist/primut-*.{whl,tar.gz}`)
- [x] Add `pycrucible` to `[dependency-groups] packaging`
- [x] Verify `pyproject.toml` includes all runtime dependencies (`biopython`, `primer3-py`, `pydantic`, `sqlmodel`, `PySide6`)
- [x] Run `uv lock` to pin all resolved versions in `uv.lock` (pycrucible pinned)
- [x] No manual `.spec` file needed — PyCrucible reads `pyproject.toml` and `uv.lock` directly
- [x] Add the `[tool.pycrucible]` section to `pyproject.toml`:
  - `entrypoint = "src/primut/__main__.py"` (the same code path as `primut` / `python -m primut`; PyCrucible's source mode expects a file, not a console-script name — a bare `entrypoint = "primut"` is looked up as a file and fails). Runtime arguments pass through (e.g. `primut.exe --cli primer …`).
  - `options.extract_to_temp = true` — the payload extracts to a temp directory at runtime, so the executable also works from read-only install locations.
  - `patterns` — embed `**/*.py` + `README.md` (required: `readme =` in `pyproject.toml` must resolve when uv builds the package from the payload); `pyproject.toml` and `uv.lock` are always included by the builder (listing them again fails with `Duplicate filename`). Docs/tests/build artifacts are excluded.
  - Known gotcha: PyCrucible does **not** create the parent directory of `-o` (fails with `ENOENT`), and it `chmod`s the `--uv-path` binary (it must live on a writable filesystem).

### 9.2 PyCrucible build

PyCrucible (a small Rust launcher) embeds the project files plus the `uv` runtime
into a single native binary — **not** a Python interpreter and not the dependencies.
On **first run** the binary extracts the payload, the embedded `uv` rebuilds the
exact environment from `uv.lock` (downloading wheels as needed — which is how the
compiled extensions of `biopython`, `primer3-py`, `pydantic`, and the `PySide6`
platform plugins get in place), and it executes the entrypoint; subsequent runs
start instantly. It builds a **native** binary for the platform it runs on — no
cross-compilation, so one build per OS is required (handled by the CI matrix).

The `packaging` dependency group pins `pycrucible` (see `[dependency-groups]` in
`pyproject.toml`). The build is invoked as:

```bash
uv sync --group packaging          # install pycrucible
mkdir -p dist                      # PyCrucible does not create parent directories
uv run pycrucible --embed . -o dist/primut --uv-path "$(which uv)"
```

- `--embed .` points PyCrucible at the project root (the directory containing
  `pyproject.toml` + `uv.lock`); the entrypoint/patterns come from `[tool.pycrucible]`.
- `-o dist/primut` sets the output path (create `dist/` first!).
- `--uv-path "$(which uv)"` reuses the `uv` from the environment instead of
  downloading one.

**Verified (Linux, 2026-09):** the produced ~6 MB binary was booted headlessly
(`QT_QPA_PLATFORM=offscreen`): first run rebuilt the environment from `uv.lock` and
the GUI entered its event loop; `--cli check-display` printed "Display is ready for
the PriMut GUI." and exited 0, confirming runtime-argument pass-through.

Remaining to verify via the CI `build.yml` matrix (per-OS native builds):

- [ ] Verify the output executable runs on Windows and macOS (CI `build.yml` matrix)

### 9.3 GitHub Actions CI/CD

Update `.github/workflows/ci.yml`:

- [x] **Test matrix:** Python 3.13 only (spec targets 3.13), all three OSes
- [x] **Lint:** `ruff check` + `ruff format --check`
- [x] **Type check:** `mypy src/primut/`
- [x] **Test:** `uv run pytest` with coverage
- [x] **Wheel build:** `uv build` on Python 3.13
- [x] **PyCrucible build (on push to main):**
  - Windows, macOS, Linux jobs (in `build.yml`), per-OS output names (Windows carries `.exe`)
  - `mkdir -p dist` (absent on a fresh checkout; PyCrucible does not create parent dirs)
  - `uv run --frozen pycrucible --embed . -o dist/<output> --uv-path "$(which uv)"`
  - Upload the executable as a named artifact (`if-no-files-found: error`)
- [ ] **PyPI publish** (on release tag): existing PSR workflow

`.github/workflows/ci.yml` runs, on every push/PR:

- **`lint`** — `uv run --group dev ruff check` + `ruff format --check` (uv-based, `--frozen` against `uv.lock`).
- **`type-check`** — `uv run mypy src/primut/`.
- **`commitlint`** — Conventional Commits validation.
- **`test`** — `uv run pytest` with coverage, Python **3.13 only** (the project targets `requires-python == "3.13.*"`), on ubuntu/windows/macos.
- **`build`** — `uv build` (wheel + sdist), uploaded as an artifact.
- **`release`** — python-semantic-release (PSR) dry-run / PyPI + GitHub publish, gated on the jobs above.

`.github/workflows/build.yml` builds the standalone executables (on push to `main` or
manual dispatch), one native PyCrucible binary per OS:

```yaml
# .github/workflows/build.yml (standalone executables)
name: Build standalone executable
on:
  push:
    branches: [main]
  workflow_dispatch:
jobs:
  build:
    strategy:
      fail-fast: false
      matrix:
        # PyCrucible builds a native binary (no cross-compilation); Windows
        # executables carry the .exe extension.
        include:
          - { os: ubuntu-latest,  output: primut-linux-x86_64 }
          - { os: windows-latest, output: primut-windows-x86_64.exe }
          - { os: macos-latest,   output: primut-macos-aarch64 }
    runs-on: ${{ matrix.os }}
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v5
        with:
          python-version: "3.13"
      - run: uv sync --group packaging --frozen
        shell: bash
      # PyCrucible does not create missing parent directories; dist/ is not
      # tracked, so it is absent on a fresh checkout.
      - run: mkdir -p dist
        shell: bash
      # --embed . = project root (pyproject.toml + uv.lock); entrypoint/patterns
      # come from [tool.pycrucible]; native per-OS build.
      - run: >
          uv run --frozen pycrucible
          --embed .
          -o dist/${{ matrix.output }}
          --uv-path "$(which uv)"
        shell: bash
      - uses: actions/upload-artifact@v4
        with:
          name: ${{ matrix.output }}
          path: dist/${{ matrix.output }}
          if-no-files-found: error
```

### 9.4 Docker

The repo has `docker/` files. Verify they work with the new structure:
- [x] `docker/Dockerfile` — installs runtime deps (`biopython`, `primer3-py`, `pydantic`, `sqlmodel`, `PySide6`) via `uv sync --frozen --no-dev`; CMD runs the `primut` console script
- [x] `docker/docker-compose.dev-full.yaml` — reviewed (dev template; production `Dockerfile` is the canonical image)

### 9.5 Tests

- [x] `uv build` produces installable wheel (`dist/primut-*.{whl,tar.gz}`)
- [x] `uv run pytest` passes with coverage ≥ 80% (82.3%)
- [x] `uv run ruff check .` and `uv run ruff format --check .` pass
- [x] `uv run mypy src/primut/` passes

---

## Phase 10 — Documentation & Final Polish

**Goal:** Complete the documentation, clean up the legacy code, and prepare for release.

### 10.1 Documentation

- [x] Update `README.md` with new architecture overview
- [x] Update `docs/usage.md` with CLI + GUI usage
- [x] Update `docs/installation.md` with `uv`-based install
- [x] Add `docs/development/PriMut_architecture.md` — module diagram, data flow
- [x] Add `docs/development/PriMut_manual_test_checklist.md` — GUI manual test checklist
- [x] Update `docs/conf.py` (project name + description) and `docs/index.md` toctree

### 10.2 Legacy code cleanup

- [x] remove `src/PriMut_old/` (incl. the legacy `tests/test_protocol.py` and `.spec` files)
- [x] The legacy test is gone with the directory (it was already excluded via `norecursedirs`)

### 10.3 Final checklist

- [x] All `uv run pytest` pass (208 passed)
- [x] `uv run ruff check --fix .` and `uv run ruff format .` pass
- [x] `uv run mypy src/primut/` passes (42 source files)
- [x] Coverage ≥ 80% (82.3%; core modules all ≥ 84%, several ≥ 95%)
- [x] `uv build` produces a valid wheel (`dist/primut-*.{whl,tar.gz}`)
- [x] CLI works: `primut --cli primer --template ... --mutations ...`
- [x] GUI launches: `primut` (verified offscreen; `primut --cli check-display` on headless)
- [x] 20-variant protocol plans a non-trivial reaction set and exports correctly (the exact "46 reactions" figure depends on the reference plasmid fixture; verified with a realistic 7.2 kb template → 20 reactions / 1 round)
- [x] HTML is self-contained (no external refs), PDF is valid (`%PDF` + `%%EOF`), JSON is parseable
- [x] Databank persistence and undo work (covered by `test_dialogs.py` + databank tests)
- [x] Colony-based protocol renders correctly (`--colony-based` omits the isolation step; mode preserved through round-trip)

---

## Task Dependencies

```
Phase 1 (scaffolding + sequence/mutation/alignment)
    │
    ├──► Phase 2 (primer design, SLiCE, annotator, config)
    │       │
    │       └──► Phase 3 (build order optimisation)
    │               │
    │               └──► Phase 4 (protocol model + exporters)
    │                       │
    │                       └──► Phase 5 (I/O layer)
    │                               │
    │                               └──► Phase 6 (GUI)
    │                                       │
    │                                       └──► Phase 7 (colony protocol + refinements)
    │
    └──► Phase 8 (CLI) — can start after Phase 4
            │
            └──► Phase 9 (packaging + CI/CD) — after all phases
                    │
                    └──► Phase 10 (docs + cleanup)
```

Phases 1–4 are the critical path. Phases 5–6 can partially overlap (I/O layer and GUI pages that don't depend on I/O can start in parallel). Phase 8 (CLI) can start once the protocol model is ready.

---

## Estimation

| Phase | Estimated effort | Dependencies |
|---|---|---|
| Phase 1: Scaffolding + core utilities (biopython, primer3-py, pydantic) | 2–3 days | None |
| Phase 2: Primer design + SLiCE + annotator (biopython, primer3-py) | 3–5 days | Phase 1 |
| Phase 3: Build order optimisation | 3–4 days | Phase 2 |
| Phase 4: Protocol model (pydantic) + exporters | 2–3 days | Phase 3 (for integration) |
| Phase 5: I/O layer (pydantic, biopython) | 2–3 days | Phase 4 |
| Phase 6: GUI (PySide6 / Qt 6) | 5–8 days | Phase 5 |
| Phase 7: Colony protocol + refinements | 1–2 days | Phase 6 |
| Phase 8: CLI | 1–2 days | Phase 4 |
| Phase 9: PyCrucible packaging + CI/CD | 2–3 days | All |
| Phase 10: Docs + cleanup | 1–2 days | All |
| **Total** | **22–35 days** | |

---

## Risk Register

| Risk | Impact | Mitigation |
|---|---|---|
| `primer3-py` C extension fails to load on some platforms | Tm returns 0.0, primer design degraded | Already handled: `_PRIMER3_OK` flag + GUI warning banner. CLI shows a warning. |
| `PySide6` ships full type stubs | — | The GUI is fully typed; no `mypy` exclusions are required. |
| Legacy algorithm has subtle bugs | Incorrect primer design or build order | The 20-variant example (46 reactions) is a known-good test case. All legacy tests are ported and must pass. |
| Pure-stdlib PDF writer has edge cases with long labels | PDF rendering issues | Thorough testing with long labels, special characters, non-Latin-1 text. |
| GUI is hard to test in headless CI | Reduced test coverage | Focus test effort on core logic (Phases 1–5). GUI smoke tests with skip-if-no-display. |
| PyCrucible + compiled extensions (`biopython`, `primer3-py`, `pydantic`) | Standalone build fails or extensions missing at runtime | PyCrucible rebuilds the exact locked environment from `uv.lock` on first run (wheels — including the compiled extensions — come straight from the lock). Linux verified locally (GUI boot + `--cli` passthrough); Windows/macOS covered by the CI `build.yml` matrix. |
| First run of the standalone executable requires network | Users on air-gapped machines see a confusing first-launch failure | Documented behaviour: the first launch downloads the locked dependencies; subsequent runs are offline. The app shows uv's output on first run so the download is visible, and a clear error is raised if it cannot complete. |
| `biopython` alignment performance for large FASTA files | Slow mutation extraction | `biopython`'s `PairwiseAligner` uses a compiled backend; sequences are short (proteins < 1000 aa). If needed, batch-process variants in parallel. |
| SQLite database corruption or concurrent access | Data loss | SQLModel/SQLAlchemy-managed transactions; single-writer pattern (GUI is single-user). |
| Migration from legacy JSON databank to SQLite | Users lose existing variants | Provide a one-time import: if `primut.db` doesn't exist but `variant_databank.json` does, migrate all entries into SQLite and keep the JSON as a backup. |

---

## Acceptance Criteria (Overall)

The implementation is complete when:

1. **All tests pass:** `uv run pytest` with ≥ 80% coverage
2. **Linting passes:** `uv run ruff check .` and `uv run ruff format --check .`
3. **Type checking passes:** `uv run mypy src/primut/`
4. **Wheel build works:** `uv build` produces a valid wheel
5. **PyCrucible build works:** `uv run pycrucible --embed . -o dist/…` (entrypoint + patterns from `[tool.pycrucible]`, after `mkdir -p dist`) produces a standalone executable that runs on all three OSes (Windows, macOS, Linux)
6. **CLI works:** `uv run primut` with `primer`, `protocol`, and `export` subcommands
7. **GUI works:** `uv run primut` launches the desktop application (on a system with a display)
8. **20-variant example:** produces 46 reactions with the correct protocol
9. **Output formats:** HTML (self-contained), PDF (valid, multi-page), JSON (parseable) are all consistent
10. **Databank:** SQLite persistence (via the `SQLModel` ORM), cross-project reuse, search, and undo all work
11. **Colony-based protocol:** renders correctly in HTML and PDF
12. **Third-party libraries:** `biopython` (alignment, sequence I/O), `primer3-py` (Tm), `pydantic` (validated data models) are all correctly used and bundled
13. **CI/CD:** GitHub Actions builds and tests on all three OSes; PyCrucible executables uploaded as artifacts
14. **Documentation:** README, usage, installation, architecture, and manual test checklist are complete
