# PriMut — Software Specification

**PriMut** (Primer + Mutagenesis) is an open-source, Python-based desktop application for planning **Site-Directed Mutagenesis (SDM)** experiments in the context of **machine-learning-guided protein engineering** and combinatorial mutagenesis campaigns. It designs primers from a variant base DNA sequence and a set of amino-acid mutations, plans a stepwise mutagenesis protocol that reuses intermediate variants to minimise the total number of reactions, and produces printable protocols, primer lists, and barcode label sheets.

PriMut addresses a practical gap in the protein-engineering workflow: while several tools exist for individual primer design (SDM-Assist, HTP-OligoDesigner, Golden Mutagenesis, Mutation Maker), none provides support for the broader planning workflow of a multi-variant mutagenesis project — build-order optimisation, reuse of existing variants as templates, and tracking of which constructs have already been generated.

- **License:** GPL-3.0 · **Author:** Konstantin Weigmann and Mark Doerr
- **Runtime:** Python 3.13, `PySide6` (Qt 6 GUI), `primer3-py` (Tm), `biopython` (sequence/alignment), `pydantic` (validated data models), `SQLModel` (SQLite ORM); PDF output via a pure-standard-library writer (no `reportlab`)
- **Build:** `uv` + PyCrucible for reproducible standalone executables (replaces the legacy PyInstaller-based approach)
- **Repository:** https://github.com/xKosinus/PriMut

---

## 1. Core Functionality

| Capability | Implemented in |
|---|---|
| **SDM primer design** — turn a Variant base DNA sequence + mutation list into forward/reverse primers with balanced Tm (~68 °C), optimal overlap, GC checks; supports 1 or 2 primer pairs per reaction; user-defined codon specification | [`PrimerGenerator`] |
| **Stepwise protocol planning (build-order optimisation)** — greedy search identifies shared intermediate constructs across target variants, reuses databank variants as starting templates, minimises total mutagenesis reactions | [`MutagenesisProtocol`]|
| **Correction workflow (partially-failed mutagenesis)** — when sequencing of a constructed variant detects a **missing mutation**, re-iterate on the obtained product: record the mutations that sequencing actually confirmed and generate a new pathway that starts from the obtained product and introduces only the **missing** mutations. The pathway is saved as a recallable workflow so the iteration can be repeated. | [`plan_correction`], [`CorrectionDialog`] |
| **Gene assembly primer design** — design primers for PCR assembly | [https://academic.oup.com/nar/article-abstract/42/W1/W395/2435296 and https://spj.science.org/doi/abs/10.1016/j.csbj.2023.09.013] |
| **SLiCE / Gibson assembly primers** — design primers + overlaps for fragment assembly (circular or linear) | [`SLiCEPrimerDesigner`] |
| **Plasmid annotation** — auto-detect promoter/terminator/restriction/ori/marker features by regex | [`PlasmidAnnotator`] |
| **Protein utilities** — DNA→protein translation, mutation extraction from aligned FASTA (Needleman–Wunsch), 1/3-letter/FASTA formatting | [`format_protein_sequence`],
 [`find_mutations_from_alignment`] |
| **Multi-format protocol export** (HTML primary, PDF, JSON) — HTML is the primary self-contained deliverable; PDF is produced by a pure-standard-library writer (no `reportlab`); JSON is machine-readable | [`export_protocol`], [`Protocol`] |
| **Herma 10900 barcode labels** | [`LabelPrintingSystem`] |
| **Persistent variant databank** + undo, GUI-browsable, editable, deletable; supports cross-project reuse of variants | [`ConfigManager`], [`primer_io`] |
| **Colony-based mutagenesis protocol** — alternative protocol using bacterial colonies directly as PCR template, eliminating overnight culture + plasmid isolation (saves one working day per round) | [`MutagenesisProtocol`] |
| **Template validation** — sequence length mod-3 check, start/stop codon position verification, mutation-vs-Variant base residue matching, first-codon confirmation | [`primer_core.py`]|
| **Primer export** — sequences, Tm, GC content, length exported as CSV/JSON; copyable from GUI | [`primer_io`] |

### Key design parameters ([`PrimerGenerator`])
- Min primer length **30 nt**, min 3′ extension **15 nt**
- Target Tm **68 °C** (floor 55 °C), max forward/reverse Tm diff **3 °C**
- Close mutations merged within **21 nt**; a primer carries at most **6** nt changes
- GC: optimal **40–60 %**, acceptable **60–70 %**, warn otherwise
- primer3 is validated at import; if broken, Tm returns `0.0` and the GUI shows a warning banner

---

## 2. New Project & Template Validation

### 2.1 Required inputs
PriMut expects three inputs to begin a mutagenesis project:

| Input | Description |
|---|---|
| **DNA template sequence** | Full coding sequence **including the stop codon**, plus flanking regions of exactly **30 bp** upstream and downstream of the CDS. |
| **Target variant list** | One variant per line, mutations within a variant comma-separated in single-letter format (e.g. `N123G, P18A` on one line, `L58A` on the next). Mutations picked in the sequence view append to the current (last) line; a **New variant** control starts a line for another variant. Alternatively, protein sequences in a FASTA file — mutations are extracted automatically via pairwise Needleman–Wunsch alignment against the template. |
| **User-defined label** | A short identifier prefix used to generate unique construct IDs (e.g. `3FCR-4M-001`) across the protocol and databank. **Defaults to the entered PDB code or UniProt accession** (PDB preferred, e.g. `4HHB-`) and is not overridden once the user edits it. |
| **Project name** | The name of the project these variants belong to, used to group variants in the Variant Databank (§5.2). Entered here; defaults to the sequence name (PDB/UniProt) when left blank. Variants committed by this run are tagged with it (`variant.project`). |

**Setting the variant base (DNA template).** The DNA template — called the *variant base* — is set on the New Project page via a **three-route wizard** (one mutually-exclusive button group): **1 · Plasmid + gene** (upload an annotated plasmid and pick a gene; its CDS becomes the variant base, and pressing **Done** also tracks the target-mutation variants in the databank), **2 · From Database** (pick a sequence already in the local databank, or fetch one from PDB / UniProt / UniParc), or **3 · Mutation extractor** (paste a FASTA of a mutated protein and extract the mutations by pairwise alignment against the template). Each route is processed in a **dedicated view**, and setting the variant base returns to the New Project view.

**Multiple variants & automatic databank commit.** The target list supports any number of variants (one per line). The variant prefix is kept in sync with the PDB code / UniProt accession as they are entered (PDB preferred), and a manual prefix edit takes precedence. When the user **fetches, pastes, or uploads a new sequence**, PriMut first stores the variants for the *previous* sequence in the variant databank (§5), labelling each to include that sequence (e.g. `4HHB-01`, `4HHB-02`), and then clears the inputs for the new sequence. Committing is idempotent: a variant whose mutation set is already recorded under the same sequence name is not re-added, so running the workflow and changing sequence never duplicate entries.

### 2.2 Template validation
Before primer design begins, the software performs the following checks:
- Sequence length is a multiple of **3**
- **Start codon** (ATG) present at the expected position
- **Stop codon** present at the expected position (end of CDS)
- Each specified mutation **matches the variant base residue** encoded at that position
- User confirms whether the **first codon** of the CDS is correct

### 2.3 Template storage
For convenience, template sequences can be **stored inside PriMut** and re-called or deleted at any time. When a template is retrieved from **PDB** or **UniProt** (or typed in by the user), the source identifiers are captured as **provenance**: a PDB code (e.g. `4HHB`) and/or a UniProt accession (e.g. `P68871`). Both are persisted with the stored variant base sequence (`VariantBaseSequence.pdb_code` / `VariantBaseSequence.uniprot_accession`) and with every saved workflow run (§5), so any recalled sequence or workflow records where its template came from.

### 2.4 Reaction mode
- **Default:** one primer pair per mutagenesis reaction
- **Optional:** two primer pairs per reaction (reduces the number of reactions for small mutation sets)

### 2.5 Codon specification
The user may override the default codon assignment for any mutation, allowing control over the resulting DNA sequence (e.g. to avoid restriction sites or optimise codon usage).

### 2.6 Vector / plasmid insertion
The target gene (the CDS in the DNA box) can be inserted into a **vector / plasmid** at a user-chosen site, for gene-cloning and junction-spanning primer design. The user:

1. **Uploads a vector map** (GenBank, EMBL, or FASTA). The map is parsed with **Biopython** (`primut.core.plasmid_map`), which is the well-tested package reused for sequence-file parsing; the circular sequence and its annotated features (genes, CDS, promoters, …) are extracted.
2. **Selects the insertion point** on a **zoomable circular plasmid map** (the `PlasmidMapWidget`): a **scroll-wheel** rotates the plasmid (to spin it around and read the sequence), **Shift + scroll-wheel** (or **Ctrl +** / **Ctrl −**) zooms the *periphery* in/out (magnifying the DNA / protein ring), and a **click** on (or near) the rings sets the insertion position. The map draws **three concentric rings** — the annotated gene features (outer arc), the plasmid **DNA** sequence (middle arc), and the highlighted gene's **translated protein** (inner arc) — with each base / residue drawn as a small **trapezoid** oriented along the circle and each amino-acid letter placed **under the three codon bases** that encode it. There is no maintained off-the-shelf *interactive* plasmid-map widget in Python, so PriMut renders the map itself (Biopython-parsed features as coloured arcs) and provides the rotate / zoom / click interaction.
3. **Runs the workflow.** The **first and last primers** are designed against the *real vector flanking DNA* — the sequence immediately upstream and downstream of the insertion site (length configurable, default **30 bp**, matching the CDS flank convention; see Settings → Sequence → "Vector flank for gene insertion"). The forward (first) primer carries the upstream vector tail and the reverse (last) primer carries the downstream vector tail; with mutations, the upstream-most and downstream-most primer sets extend into these flanks.

**DNA is the single source of truth.** For *all* primer design — standard SDM and gene insertion — PriMut designs primers from the **nucleotide** sequence only. Amino-acid (protein) sequences are derived solely for display, mutation-coordinate convenience, and provenance; they are never used to reconstruct or drive primer DNA. The vector flanks, the gene CDS, and every primer are nucleotide strings.

---

## 3. Primer Design Details

The automated primer design is based on experience from manually designing over 150 partially overlapping primer pairs (QuickChange protocol with 3′-end extensions to overcome primer dimerisation and low amplification efficiency, while retaining intracellular circularisation via homologous sites).

### 3.1 Mutation merging
Mutations located within **21 nucleotides** of each other are merged into a single primer pair. If a merged group would introduce **more than 6 nucleotide changes**, it is split into two primers to avoid compromising primer performance.

### 3.2 Overlap selection (multi-criteria scoring)
For each mutation group, an overlap sequence of up to **15 nucleotides** is selected by a scoring algorithm that simultaneously:
1. Maximises the number of mutations included within the overlap
2. Ensures adequate flanking sequence on both sides (minimum **4 nt**, hard cutoff **2 nt**)
3. Penalises mutations falling outside the overlap region
4. Minimises deviation from a target Tm of **68 °C**

If the 15 nt overlap cannot satisfy flank constraints, the algorithm allows extensions of up to **2 additional nucleotides** before falling back to a centred overlap. The reverse primer is the reverse complement of the overlap.

### 3.3 Iterative extension
Forward and reverse extensions are added **one base at a time** until both primers reach the target Tm with a difference of ≤ **3 °C**, constrained to:
- Maximum primer length: **45 nt**
- Minimum primer length: **30 nt**

### 3.4 Multi-step builds
When a variant requires multiple sequential primer sets, each subsequent primer is designed on the **already-mutated sequence** from the previous step (not the variant base), ensuring no reverse mutation occurs throughout multi-step builds. Melting temperatures are calculated using the **nearest-neighbour method** via `primer3-py`.

---

## 3A. Third-Party Bioinformatics Library Strategy

PriMut is **not** a from-scratch bioinformatics tool. It reuses well-established, battle-tested, and performance-optimised packages for the generic bioinformatics tasks and delegates to its own code only for the PriMut-specific logic (SDM primer design, build-order optimisation, protocol planning, and GUI). This keeps the core library small, correct, and maintainable while leveraging years of optimisation in the underlying C/Rust/Cython extensions.

### 3A.1 Guiding principles

1. **Reuse over reinvent.** Any bioinformatics task that is already solved well by a maintained package (sequence I/O, translation, reverse complement, GC content, pairwise alignment, mutation detection) is delegated to that package. PriMut adds no bespoke implementation of a generic task.
2. **Performance-critical paths use compiled backends.** The packages below ship pre-compiled binary wheels (Cython / C / Rust) for CPython 3.13 on Linux, macOS, and Windows, so no compiler is required at install time and the hot paths (Tm calculation, alignment) run at native speed.
3. **Minimal, pinned dependency tree.** Only a small number of runtime dependencies are used. Each is added to `pyproject.toml` with a lower bound, resolved by `uv`, and locked in `uv.lock` for reproducible builds.
4. **Validated data models.** All data structures that cross a boundary (file I/O, JSON, the protocol model, primer sets) are **`pydantic` dataclasses**, so they are type-checked, validated at construction, and serialisable to/from JSON with a single call.
5. **Packaging with PyCrucible + `uv`.** Standalone executables are built with the PyCrucible framework driven by `uv` (a single `pyproject.toml` is the source of truth). This replaces the legacy, hard-coded PyInstaller data/binary collection with a reproducible build that automatically resolves dependencies across all three platforms.

### 3A.2 Recommended packages

| Package | Role in PriMut | Why this package | Performance / build notes |
|---|---|---|---|
| **`biopython`** (≥ 1.84) | DNA↔protein translation, reverse complement, GC content, FASTA I/O, and pairwise **Needleman–Wunsch** alignment for mutation extraction | The de-facto standard for Python bioinformatics. `Bio.Seq`/`Bio.SeqRecord`, `Bio.Align.PairwiseAligner`, and `Bio.Restriction` are mature, extensively tested, and well documented. Pre-compiled wheels ship since 1.70. | Pure-Python + optional Cython-accelerated alignment. Wheels for cp310–cp315 on Linux/macOS/Windows. |
| **`primer3-py`** (≥ 2.0) | Tm (nearest-neighbour), hairpin, GC, and primer design engine | The Python binding to the Primer3 C library. ~1000× faster than subprocess wrappers; `calc_tm` runs in ~5 µs. | C extension; manylinux / macOS / Windows wheels. |
| **`pydantic`** (≥ 2.5, v2) | Validated dataclasses for `PrimerSet`, `SLiCEPrimer`, `Protocol`, `Variant`, `ProtocolStep`, `ExportResult`, and all I/O structures | Pydantic v2 (Rust `pydantic-core` backend) is fast, type-safe, and produces JSON Schema / `model_dump()` / `model_validate_json()` for free. `pydantic.dataclasses.dataclass` keeps the `dataclass` ergonomics while adding validation. | Rust core; wheels for all platforms. |
| **`SQLModel`** (≥ 0.0.21) | ORM for the variant databank + variant base sequence store (SQLite) | SQLModel is a thin layer over **Pydantic** + **SQLAlchemy** from the FastAPI team: a single class is simultaneously a table schema, a SQLAlchemy model, and a Pydantic model — no code duplication, full type safety, and the same validated-model ergonomics used elsewhere in PriMut. | Pure-Python `py3-none-any` wheel (bundles Pydantic + SQLAlchemy); pulls in the `sqlite3` stdlib for the DB backend. |
| **`PySide6`** (≥ 6.6) | GUI (desktop application) | The official Qt for Python bindings. Modern, themable, cross-platform (Windows/macOS/Linux) event-driven UI with native SVG rendering and `QThread` background workers. | Platform-specific wheel. |

### 3A.3 Where each package is used

| PriMut module | Library used | Functions delegated |
|---|---|---|
| `core/sequence.py` | `biopython` | `Seq.reverse_complement()`, `Seq.translate(table)`, `GC_content()`, `SeqIO` for FASTA |
| `core/alignment.py` | `biopython` | `PairwiseAligner("global")` for Needleman–Wunsch; mutation extraction from the alignment |
| `core/mutation.py` | (pure Python) | Mutation parsing, grouping, splitting — PriMut-specific logic |
| `core/primer_design.py` | `primer3-py` | `calc_tm`, `calc_gc` for the iterative Tm-balancing loop |
| `core/slice_design.py` | `primer3-py` | `calc_tm` for overlap / primer extension |
| `core/plasmid_annotate.py` | `biopython` | `Bio.Restriction` for restriction-site detection (replaces the legacy regex list) |
| `protocol_model.py` | `pydantic` | `Protocol`, `Variant`, `ProtocolStep`, `ProtocolRound`, `ExistingVariant` as `pydantic` dataclasses |
| `core/primer_design.py` | `pydantic` | `PrimerSet` as a `pydantic` dataclass (validated + JSON-serialisable) |
| `core/slice_design.py` | `pydantic` | `SLiCEFragment`, `SLiCEPrimer` as `pydantic` dataclasses |
| `io/*.py` | `pydantic` + `biopython` + `SQLModel` | `model_validate_json` / `model_dump_json` for primer JSON; `SeqIO` for FASTA; `SQLModel` ORM (over SQLite) for the variant databank + Variant base store |
| `labels.py` | (pure stdlib) | Herma 10900 barcode PDF (same pure-stdlib PDF writer as the protocol) |
| `gui/*` | `PySide6` (Qt 6) | All GUI pages and dialogs |

### 3A.4 Packaging with PyCrucible

The legacy build hard-coded PyInstaller data and binary collection, which is fragile and hard to keep in sync with the dependency tree. The new setup uses **PyCrucible** (driven by `uv`):

- A single `pyproject.toml` is the source of truth for dependencies and build configuration (including the `[tool.pycrucible]` entrypoint and embed patterns).
- `uv` resolves the full dependency tree (including the C/Rust/Cython extensions of `biopython`, `primer3-py`, and `pydantic`) and locks it in `uv.lock`.
- PyCrucible (one command, no manual `.spec` file) embeds the project files plus the `uv` runtime into a small native launcher. On first run the launcher rebuilds the exact locked environment — so the compiled extensions and their data files come straight from the wheels in `uv.lock` — and starts the application. Each OS builds its own native binary (no cross-compilation).
- The GitHub Actions CI/CD pipeline produces the executables on every push to `main`, uploading them as per-platform artifacts (see §9.2).

---

## 4. Build Order Optimisation

A key feature of PriMut is determining an efficient **sequential build order** across a set of target variants:

1. **Shared-mutation identification** — the software identifies mutations common to multiple target variants
2. **Greedy search for intermediate constructs** — intermediate variants that can serve as templates for multiple downstream variants are identified, reducing total reactions compared to generating each variant independently from the variant base
3. **Databank reuse** — variants already present in the local database are detected and either:
   - **Excluded** from planning (if they match a final target, eliminating re-synthesis), or
   - **Offered as starting templates** (if they are a subset of a target's mutations, reducing steps)
4. **Default template** — when no existing database variant is a suitable starting point, the variant base sequence is used

### 4.1 Example
For a 20-variant combinatorial library (10 positions × 4 mutations each), a naive sequential workflow requires **80 reactions**. PriMut's optimisation reduces this to **46 reactions** by identifying shared intermediates and organising builds into 4 sequential rounds (4 → 8 → 12 → 20 constructs).

## 4.1. PCR gene assembly pipline 
Inspired by the work of [https://academic.oup.com/nar/article-abstract/42/W1/W395/2435296 and https://spj.science.org/doi/abs/10.1016/j.csbj.2023.09.013], PriMut also supports **PCR-based gene assembly** for larger constructs.

---

## 5. Variant Database

All constructs generated by PriMut are stored in a **local SQLite database** (`primut.db`, created in the user's output directory or a project-specific location), accessed through the **SQLModel** ORM. SQLModel is a thin, well-tested layer over **Pydantic** + **SQLAlchemy** (from the FastAPI team), so the same validated-model ergonomics used throughout PriMut apply to the database: a single class is simultaneously the table schema, a SQLAlchemy model, and a Pydantic model. SQLite itself is the Python standard library (`sqlite3`), so no database server is required. The database provides:

- **Structured queries** — search by mutation, label prefix, or mutation count using the SQLModel/SQLAlchemy query builder
- **Type safety** — rows are returned as validated SQLModel (Pydantic) instances
- **Atomicity** — all writes are transactional, preventing corruption on crash
- **Cross-project reuse** — a single database file can be shared across multiple projects

### 5.0 Schema (SQLModel)

```python
from datetime import datetime
from sqlmodel import Field, SQLModel, create_engine, Session

# Shared base for the common id/audit fields (not a table itself).
class _RecordBase(SQLModel):
    id: int | None = Field(default=None, primary_key=True)
    created_at: datetime = Field(default_factory=datetime.now)
    modified_at: datetime | None = None

class Variant(_RecordBase, SQLModel, table=True):
    """One constructed mutant in the databank (derived from a variant base)."""
    label: str = Field(unique=True, index=True)      # e.g. "3FCR-4M-001"
    mutations: str = Field(default="", index=True)    # comma-separated, e.g. "N123G, P18A"
    dna: str | None = None                            # resulting DNA sequence (optional)
    variant_base_label: str | None = None             # -> VariantBaseSequence.name
    project: str | None = Field(default=None, index=True)  # project name (New Project)

class VariantBaseSequence(_RecordBase, SQLModel, table=True):
    """A stored variant base (template) DNA sequence — the reference frame."""
    name: str = Field(unique=True, index=True)        # e.g. "3FCR_WT"
    dna: str
    protein: str | None = None                        # translated protein (optional)
    pdb_code: str | None = Field(default=None, index=True)            # e.g. "4HHB"
    uniprot_accession: str | None = Field(default=None, index=True)   # e.g. "P68871"

class Workflow(_RecordBase, SQLModel, table=True):
    """A saved, recallable run of the complete workflow (inputs + result)."""
    name: str = Field(unique=True, index=True)        # e.g. "3FCR 20250921-140322"
    dna: str                                          # variant base DNA used
    protein: str | None = None                        # translated protein (best effort)
    pdb_code: str | None = None                       # provenance: PDB code
    uniprot_accession: str | None = None              # provenance: UniProt accession
    mutations: str                                    # raw target-mutations text
    variant_prefix: str = ""                          # e.g. "3FCR-"
    max_mutations_per_step: int = 1
    protocol_mode: str = "standard"                   # "standard" | "colony_based"
    protocol_json: str | None = None                  # Protocol.to_json()
    html: str | None = None                           # rendered self-contained HTML

# Engine + schema bootstrap (one-time, idempotent)
engine = create_engine("sqlite:///primut.db", echo=False)
SQLModel.metadata.create_all(engine)
```

Tables, columns, indexes, and uniqueness constraints are all derived from the class definitions — no hand-written DDL.

**Schema migration for pre-existing databases.** SQLite's `create_all` creates missing tables but never adds columns to existing ones, so PriMut applies a lightweight forward migration on startup: for every table that has gained columns since an earlier version, `PRAGMA table_info` is compared against the model and any missing column is added with `ALTER TABLE … ADD COLUMN` (inside a transaction). Current migration set: `variantbasesequence.pdb_code`, `variantbasesequence.uniprot_accession`, and `variant.project` (the `workflow` table is simply created by `create_all`).

**Database location.** The database file is `~/.primut/primut.db` by default. The path can be overridden with the **`PRIMUT_DB_PATH`** environment variable (used by the test-suite and for portable installs).

**Saved workflows.** Every "Run Complete Workflow" from the GUI is persisted as a `Workflow` row (upserted by name, auto-named `<prefix> <YYYYmmdd-HHMMSS>` and uniquified). The row stores the complete input state — sequence, its PDB/UniProt provenance, target mutations, prefix, max-mutations-per-step, and protocol mode — plus the generated result as `protocol_json` (a `Protocol` JSON round-trip) and `html` (the rendered self-contained document). A saved workflow can be **recalled** at any time: its inputs are restored on the New Project page and its stored protocol is re-shown on the Protocol Results page without re-running the design.

> **Two models, deliberately.** A `VariantBaseSequence` (the *template* / reference frame) and a `Variant` (a *constructed mutant* built from a template) are different entities, linked by `Variant.variant_base_label → VariantBaseSequence.name`. They are **not** merged into a single table with a `kind` discriminator: that would require NULL `mutations` on every variant base row, NULL `protein` on most variants, and would turn the template→variant reference into a same-table self-join. The shared `_RecordBase` keeps the common fields DRY.

### 5.1 Cross-project reuse
At the start of a new project, PriMut queries the database to identify existing variants matching the new targets — either as final variants (no re-synthesis needed) or as intermediate templates (reducing steps). This supports the iterative nature of machine-learning-guided engineering campaigns where successive prediction rounds target overlapping mutation sets.

### 5.2 GUI management
The **Variant Databank** page is organised around **projects** (the `variant.project` name entered on the New Project page). It **first lists all available projects** with their variant counts; variants with no project are grouped under an *(unassigned)* entry.

- **Selecting a project** opens a high-performance **sequence alignment** of that project's variants: one row per variant (labelled), one column per residue, each cell coloured by a configurable scheme (§5A.4). All variants share the same variant base, so they are aligned column-for-column (each variant's sequence is the Variant base sequence with its mutations applied).
- **Full gene, DNA/Protein toggle.** By default the alignment shows each variant's full **protein** translation. A **DNA/Protein** button (next to *Clear selection*) toggles the alignment to the full **DNA (nucleotide) sequence** of each variant — the Variant base template with its codons changed — so the entire gene is visible. The toggle is disabled when no DNA is stored for the project.
- **Mutation frames.** Every column where the variants disagree with the common Variant base backbone (i.e. a mutation site) is drawn with a **red frame** around each of its cells, so the mutated positions are obvious at a glance and independent of the colour scheme.
- **Residue tooltip.** Hovering a cell shows the residue, its 1-based position, and — in protein mode — the **DNA codon** that encodes it (e.g. `N  (position 12)  ·  codon AAG`).
- **Column selection:** clicking a column **adds** it to the selection (the selected column and all previously selected ones stay highlighted, and re-clicking one removes it); Ctrl/⌘-click toggles a single column and Shift-click selects a range. The unselected columns are de-emphasised — they keep their letter and shape but lose most of their hue (a semi-transparent neutral wash), so the selection stands out. A **Clear selection** button restores the fully coloured view, and a **← All projects** button returns to the project list.
- **Performance:** the coloured grid is rendered once into a Qt `QPixmap` cache; scrolling and redrawing are a single blit, and a selection change only repaints the (cheap) fade/highlight overlay. This keeps large alignments (many variants × long sequences) responsive on Qt 6.
- Within a project the variants can still be managed: **search** by label or mutation count, **select / deselect**, **delete** (with undo), **add**, and **edit** (SQLModel `session.add()` / `session.delete()` / in-memory undo stack).

### 5.3 Undo
Since SQLModel/SQLite transactions are not suitable for a multi-step undo history, PriMut keeps an **in-memory undo stack** of row snapshots (list of `(table, id, old_row_dict)` tuples). Each mutating operation pushes the affected rows onto the stack; "Undo Last Change" reverts them via the ORM. The stack is not persisted across sessions.

### 5.4 Correction workflow (partially-failed mutagenesis)
Site-directed mutagenesis does not always succeed for every target mutation: sequencing of a constructed variant can reveal that one or more mutations are **missing**. PriMut supports re-iterating on such a product through a **correction workflow**:

1. **Record the obtained mutations.** In the Variant Databank, select the failed variant and choose **Correct mutations**. A dialog shows the variant's *intended* mutations and a box (pre-filled with the intended set) for the mutations that **sequencing actually confirmed** (the *obtained* set). The *missing* mutations — `intended − obtained` — are computed live.
2. **Generate the correction pathway.** The pathway starts from the **obtained product** (the Variant base template with the obtained mutations applied — the sequence that is physically present) and designs a new generation pathway that introduces **only the missing mutations**. The primers are designed against the obtained product (so they anneal to the sequence in the tube), and the build-order planner reuses the obtained variant as the starting template, yielding a minimal `obtained → intended` protocol.
3. **Save & re-iterate.** The pathway is saved as a **recallable workflow** (named `<variant> correction <timestamp>`) carrying the obtained template, the missing mutations, and the protocol. The corrected constructs (e.g. `<variant>-fix-01`) are also **stored in the variant databank** in the same project, carrying the full intended mutation set and the Variant base DNA. This is what makes the workflow *re-iteratable*: if the corrected product is sequenced again and further mutations are still missing, the user selects the corrected construct in the databank and corrects it again, iterating until the product carries the full intended set.

The DNA sequence is the single source of truth throughout: the obtained product's DNA is built from the Variant base template plus the obtained mutations, and all primers are nucleotide sequences. Amino-acid coordinates are used only to identify which mutations are missing.

---

## 5A. GUI Design & Colour Themes

The GUI is built with `PySide6` (the official Qt 6 bindings for Python) and is designed to be **modern, fast, reactive, and accessible**, and to run on all major desktop platforms (Windows, macOS, Linux).

### 5A.1 Design principles

1. **Modern, clean, breathable look.** The interface uses a flat, card-based layout with rounded corners and generous, resolution-scaled whitespace (page padding, card margins, and spacing all scale with the display), styled through a Qt `QPalette` plus a Qt stylesheet (QSS). Dark mode is the default; a light mode and a high-contrast mode are available, and the scheme is applied at runtime and persisted.
2. **Fast, reactive, and non-blocking.** All GUI operations are non-blocking: long-running tasks (primer design, protocol planning, alignment) run in `QThread` background workers and report results back to the GUI thread through Qt signals, so the event loop is never blocked and the UI stays responsive. Qt's native event-driven model keeps the interface reactive on all platforms.
3. **Scales with the screen resolution.** The UI is High-DPI aware (Qt `AA_EnableHighDpiScaling` / `AA_UseHighDpiPixmaps`). A base font size is derived from the primary screen's DPI (96 dpi = baseline, clamped 12–22 px) and applied as the application font and QSS `font-size`; fixed pixel dimensions (sidebar width, page padding, diagram size, text-box heights) are scaled by a DPI-derived `scale_factor` (clamped 0.9–2.0). The result is a layout that is breathable on a laptop and legibly larger on high-resolution / 4K displays, with fonts that grow with the resolution.
4. **Information hierarchy.** Each page has a clear visual hierarchy: a large title bar, secondary controls, and a primary content area. Important actions (e.g. "Run Complete Workflow") use accent-coloured buttons; destructive actions (e.g. "Delete Selection") use warning-coloured buttons.
5. **Consistent navigation.** A persistent left sidebar provides one-click access to all pages. The current page is highlighted.

### 5A.1a Application startup & selection page

The GUI is the primary way to run PriMut. The single entry point dispatches on a `--cli` flag:

- **`primut`** (no flag, also `python -m primut`) opens the desktop `QMainWindow` and runs the Qt event loop (`QApplication.exec()`). **On startup the application shows a selection (home) page** before any task, so a new user sees what the tool can do before entering data.
- **`primut --cli`** runs the headless command-line interface (the `primer` / `protocol` / `export` / `check-display` subcommands) for scripted use.

Before the window is created, PriMut runs a **pre-flight display probe** (`primut/gui/display.py::check_display`): it confirms a display is present and that Qt can open a window on it (falling back to Qt's `offscreen` platform so a headless Qt still reports success). If no usable display is available, the launcher degrades to a clear message and a non-zero exit code instead of failing deep inside Qt.

> **Why PySide6:** the GUI is built on Qt 6 rather than a Tk-based toolkit. Qt is the official, fully-supported, cross-platform (Windows/macOS/Linux) choice for modern Python desktop apps: it has a mature event-driven model, native SVG rendering (`QSvgRenderer`), first-class multithreading (`QThread` + signals), a `QPalette`/QSS theming system, and — crucially for CI — an `offscreen` platform plugin that lets the entire GUI be constructed and tested headlessly. Qt also manages its own threading and display lifecycle, so the GUI does not depend on a particular X server build.

**Diagnosing:** `primut --cli check-display` runs the probe and reports, with guidance, whether the current display can run the GUI.

- A welcome heading and a short overview of the workflow (design primers → plan a mutation build order → export a printable protocol).
- **Graphical visualisations of the design and assembly strategies**, drawn as inline SVG diagrams in a consistent, publication-inspired molecular-biology style (inspired by Wikipedia / NEB and the SLiCE and Gibson assembly literature):
  - *Primer design* — a double-stranded Variant base template with Watson–Crick base-pair rungs (A–T, G–C) and 5′/3′ direction labels, with a forward and a reverse primer whose 5′ ends introduce the mutation and whose 3′ ends extend across the site (Kunkel-style overlap-extension SDM).
  - *Build order* — a directed acyclic graph (DAG): the Variant base start is extended into a shared intermediate (dashed = built once, reused), which is then extended into the final targets; each edge is labelled with the mutation(s) added in that reaction.
  - *SLiCE / Gibson assembly* — the actual ligation operation: two fragments with complementary overlapping ends that anneal and are ligated into a continuous product, plus a circular (plasmid) ring assembly.

  The diagrams are generated by a pure, GUI-free SVG module and always pair a shape, a line style, and a text label — never colour alone — so they remain legible under the colourblind-safe palettes and readable by a molecular-biology student.
- **Clickable module selectors.** Each of the three strategy diagrams is a clickable widget: clicking a diagram opens the matching module (primer design → Primer page, build order → New Project, SLiCE → SLiCE Designer). A hover highlight and a "click a diagram to open that module" hint signal the interactivity.
- **Task cards** for each major capability (New Project, Primer Design, Build Order, SLiCE Assembly, Variant Databank, Protocol Results), each with a plain-language explanation and a button that navigates to the matching page.
- **Recent workflows.** A list of the most recent saved workflow runs (§5), refreshed each time the page is shown. Each entry shows the workflow name, timestamp, variant prefix, target mutations, and its PDB/UniProt provenance, with a **Recall** button that restores the run's inputs and re-displays its stored protocol (no re-run required).

The SVG diagrams are rasterised with Qt's native `QSvgRenderer` (no external rasteriser required), so they work on every platform. The window uses a narrow left menu with a wide content area so the diagrams render at a comfortable size. The headless CLI subcommands (`primer`, `protocol`, `export`, `check-display`) remain available for scripted use.

### 5A.2 Configurable colour schemes

The GUI supports **configurable colour schemes** that can be selected and persisted by the user:

| Scheme | Description |
|---|---|
| **Dark (default)** | Dark background, light text. Reduces eye strain in low-light lab environments. |
| **Light** | Light background, dark text. Suitable for bright environments. |
| **High Contrast** | Maximum contrast between foreground and background. For users who need stronger visual separation. |
| **Deuteranopia-safe** | Colour palette designed for red-green colourblind users (deuteranomaly / deuteranopia). Avoids red-green distinctions; uses blue/orange and pattern cues. |
| **Protanopia-safe** | Colour palette designed for red-green colourblind users (protanomaly / protanopia). |
| **Tritanopia-safe** | Colour palette designed for blue-yellow colourblind users (tritanomaly / tritanopia). |
| **Achromatopsia-safe** | Monochrome + pattern scheme for users with very limited or no colour perception. Uses patterns, shapes, and text labels in addition to greyscale. |

**How colourblind-safe schemes work:**

- Each scheme replaces the default accent colours with a palette that is **perceptually distinguishable** for the specific type of colour vision deficiency. For example, the deuteranopia-safe scheme uses **blue and orange** instead of green and red for status indicators (success / warning / error).
- **No information is conveyed by colour alone.** Every colour-coded element (GC content status, mutation status, modified variants) is also distinguished by **text labels**, **icons**, or **patterns**, so the interface is fully navigable by users who cannot perceive the colour differences.
- The colourblind-safe palettes are validated against the **CVDsim** colour vision deficiency simulation (or equivalent) to confirm that adjacent colour pairs are distinguishable under the target CVD.

### 5A.3 Colour usage in the GUI

| Element | Default (dark) | Colourblind-safe (deuteranopia) |
|---|---|---|
| GC content **optimal** (40–60 %) | Green | Blue |
| GC content **acceptable** (60–70 %) | Yellow / Amber | Orange |
| GC content **warning** (< 40 % or > 70 %) | Red | Orange + strikethrough icon |
| **Modified** variant (post-hoc edit) | Highlighted background | Dashed border + "MOD" badge |
| **Repair** variant | Highlighted background | Dotted border + "REPAIR" badge |
| **Warning** banner (primer3 unavailable) | Orange | Orange + icon |
| **Error** text | Red | Orange + "⚠" icon |
| **Success** status | Green | Blue + "✓" icon |

### 5A.4 Persistence

The selected colour scheme is stored in the `ConfigManager` (see §3A) and restored on application launch. The user can change the scheme at any time via the **Settings** page.

### 5A.5 Configurable residue & alignment colour schemes (Settings)

The **Settings** page is organised into meaningful **tabs** so each concern has its own place:

- **Appearance** — the application colour scheme (the §5A.2 palettes) with a validated, labelled palette preview.
- **Sequence** — the per-residue colour scheme for the sequence view (Classic, Hydrophobicity, CVD-safe, Monochrome) and the DNA→protein translation (genetic-code) table.
- **Alignment** — the colour scheme for the variant alignment view (§5.2).

The **alignment colour scheme** colours each cell of the alignment. Options:

| Scheme | Description |
|---|---|
| **Residue (classic)** | Colours each cell by its amino acid (classic hydrophobicity-inspired palette). |
| **Hydrophobicity** | Colours each cell by its amino acid, graded by hydrophobicity. |
| **Colourblind-safe** | A CVD-safe per-residue palette (blue/orange/yellow family). |
| **Conservation** | Colours a **column** by how variable it is across the aligned variants (conserved → one end of the gradient, fully variable → the other). |
| **Monochrome** | Evenly-spaced lightness steps; every residue differs by luminance. |

Every cell also shows its one-letter code, so no information relies on colour alone. The selected scheme is persisted in the `Config` (`alignment_color_scheme`) and applied live to any open alignment.

---

## 6. Documentation & Output

PriMut generates several output files, all saved to a **user-defined directory** specified at the start of the session:

| Output | Format | Description |
|---|---|---|
| **Main protocol** | **HTML** (primary) | Self-contained, print-ready document organised by round. For each step: parent template, mutations introduced, resulting construct ID. Opens in any browser with no network connection; can be printed to PDF directly via the browser's native print dialog. Usable directly at the bench. **Also rendered directly in the GUI** (Protocol Results page) as soon as a run finishes or a saved workflow is recalled. |
| **Protocol PDF** | PDF | Produced by a **pure-standard-library PDF writer** bundled in the package (no `reportlab`, no browser required). Renders the same [`Protocol`] model as the HTML, so both outputs always agree. A4 pages, multi-page with automatic page breaks, built-in Helvetica/Courier base-14 fonts. |
| **Protocol data** | JSON | Machine-readable protocol structure for downstream processing. |
| **Label sheet** | PDF | Herma 10900 adhesive labels pre-filled with construct identifiers, generated from selected database entries. |
| **Primer list** | CSV, JSON, TXT | Primer sequences, Tm, GC content, length. Also copyable directly from the GUI. The GUI writes `primer_sets.json` (and the Primer page lists the sets) as part of every run, in addition to the CLI exports. |

### 6.1 Output strategy

All protocol outputs are rendered from a **single serialisable data model** ([`Protocol`] in [`protocol_model.py`]so that HTML, PDF, and JSON are always consistent with each other. The public entry point is [`export_protocol`](src/primut/protocol.py:51), which:

- writes **HTML first** (the primary deliverable) to `YYYYMMDD_<prefix>_mutagenesis_protocol.html`,
- optionally writes **PDF** to `YYYYMMDD_<prefix>_mutagenesis_protocol.pdf` (via the bundled stdlib PDF writer in [`protocol_pdf.py`](src/primut/protocol_pdf.py:1)),
- optionally writes **JSON** to `YYYYMMDD_<prefix>_protocol_data.json`,
- creates the output directory if it does not exist,
- returns an [`ExportResult`](src/primut/protocol.py:37) describing the written file paths.

**Output file names** are prefixed with `YYYYMMDD_<prefix>_` (date in `YYYYMMDD` order, then the label prefix, e.g. the PDB code), so files from different runs and different sequences are distinguishable and sort chronologically. The same convention is applied to the primer export (`YYYYMMDD_<prefix>_primer_sets.json` / `.csv`). The prefix is the user's label prefix (sanitised to a safe file-name fragment); the base name (`mutagenesis_protocol.html`, `primer_sets.json`, …) is a stable suffix, so the GUI locates a run's files by globbing for that suffix and taking the most recent. See [`output_naming`](src/primut/io/output_naming.py:1).

Each format can be independently enabled or disabled (e.g. HTML-only for quick sharing, or PDF+JSON for archiving). When HTML is disabled, the first enabled non-HTML output is reported as the primary path.

The HTML document is **fully self-contained**: all CSS is inlined (no external stylesheets, no JavaScript, no web fonts), making it trivially diffable, version-controllable, and printable from any browser.

### 6.2 In-window protocol view

After a run (or a recall), the rendered HTML protocol is shown **directly in the main window** on the Protocol Results page — no browser round-trip needed. The page offers an **HTML view / Text view** toggle:

- **HTML view** renders the self-contained document with a `QWebEngineView` (Chromium) where the platform provides one, so the document looks exactly as it does in a browser. On the headless `offscreen` Qt platform (CI, servers) it transparently falls back to a `QTextBrowser`, which renders the content without CSS classes — the text content is identical, which is what the headless test-suite asserts on.
- **Text view** shows a plain-text summary of the protocol (build order, per-step reactions, primer usage).

The in-window HTML is the *same string* that is written to `mutagenesis_protocol.html` and stored on the `Workflow` row, so the on-screen document, the exported file, and the recalled protocol can never disagree. **Open HTML in browser** opens the exported file in the default browser (for printing to PDF); it targets the output directory of the most recent run. An **Export to PDF** button (with a PDF-file icon) renders the in-window protocol directly to `mutagenesis_protocol.pdf` in the current output directory via the pure-standard-library PDF writer, so a print-ready PDF is available without a browser round-trip.

---

## 7. Colony-Based Mutagenesis Protocol

In the traditional SDM workflow, after transformation, clones must be selected, inoculated into overnight cultures, and plasmids isolated (≈ **2 additional days**) before the construct is available as template for the next mutagenesis round. This is inherently rate-limiting for sequential multi-mutation builds.

PriMut provides an **alternative colony-based protocol** that uses bacterial colonies **directly as PCR template** for whole-plasmid amplification, replacing the plasmid isolation step entirely:

- Based on colony-PCR, a well-established analytical technique
- Preliminary experiments with **Q5 polymerase** showed no visible difference in amplification efficiency compared to purified plasmid template
- **Saves one full working day** per mutagenesis round
- Reduces the risk of sample mix-ups from handling additional tubes/culture vessels

The GUI allows the user to select which protocol variant (standard vs. colony-based) to include in the generated PDF.

---

## 8. Architecture

The active codebase lives under  (src layout, importable after `uv sync`). The protocol output subsystem is split into four focused modules with a clear separation of concerns:

| Module | Responsibility |
|---|---|
|  Pure, serialisable data model — [`Protocol`], [`ProtocolRound`], [`ProtocolStep`], [`Variant`] [`ExistingVariant`] GUI-free and I/O-free; the **single source of truth** from which every output format is rendered. |
|  | Self-contained HTML exporter —  produces a single HTML file with all CSS inlined (no external resources, no JavaScript, no web fonts). |
| | Pure-standard-library PDF writer — produces a valid PDF 1.4 file with multi-page support, automatic page breaks, and built-in base-14 fonts (Helvetica, Courier). No third-party dependencies. |
|  | Public facade —  is the single entry point that writes HTML, PDF, and JSON from the same model. |

The legacy `PriMut_split/` trio (`primer_core.py`, `primer_io.py`, `primer_gui.py`) and the single-file [`primer_windows.py`](src/PriMut_old/primer_windows.py:1) can be used as source of inspiration,
but do not try to reuse them directly (very important !!!) — they are **not maintained** and can be considered deprecated. The new architecture is designed for **testability, maintainability, and reproducibility**.

### Output files (selectable in the GUI)
- `mutagenesis_protocol.html` (primary), `mutagenesis_protocol.pdf`, `protocol_data.json`
- `primer_sets.json` (primer sets of the last run; written by both the GUI run and the CLI, and the source of the GUI's Primer page), `primer_list.{csv,txt,json}`, `primer_temp.csv` (editable temp), `slice_primers.csv`
- `primut.db` (SQLite database: variant databank + variant base sequences + saved workflows)
- Herma 10900 label PDF

---

## 9. Modern, `uv`-Based Build & Packaging

The legacy build hard-coded PyInstaller data and binary collection, which is fragile and hard to keep in sync with the dependency tree (especially for the C/Rust/Cython extensions of `biopython`, `primer3-py`, and `pydantic`). The new setup replaces this with [`uv`](https://github.com/astral-sh/uv) + a single `pyproject.toml` using the **PyCrucible** framework. This gives reproducible builds, automatic dependency resolution, and a single source of truth for the environment.

### 9.1 Build the standalone executable
PyCrucible (a small Rust launcher driven by `uv`) embeds the PriMut project into a single native executable. It does **not** bundle a Python interpreter or the dependencies: on **first run** the binary extracts the embedded payload, lets the embedded `uv` rebuild the environment from `uv.lock` (downloading wheels as needed), and starts the application; subsequent runs start instantly. PyCrucible builds a *native* binary only — no cross-compilation, so each OS builds for itself.

The build is configured in the `[tool.pycrucible]` section of `pyproject.toml`:

- `entrypoint` — the file executed inside the rebuilt environment (`src/primut/__main__.py`, i.e. the same code path as `primut` / `python -m primut`; runtime arguments pass through, e.g. `primut.exe --cli primer …`),
- `options.extract_to_temp` — the payload is extracted to a temporary directory (not next to the binary), so the executable also works from read-only install locations,
- `patterns` — only the package sources and `README.md` (referenced by `readme =` in `pyproject.toml` and required to build the package) are embedded; `pyproject.toml` and `uv.lock` are always included by the builder.

Build for the current platform (the `packaging` dependency group provides `pycrucible`):

```bash
uv sync --group packaging
mkdir -p dist                       # PyCrucible does not create parent directories
uv run pycrucible --embed . -o dist/primut-$(uname -s)
```

The output is a single self-contained executable (~6 MB: launcher + embedded `uv` + project files). Users run PriMut without installing Python or any dependencies; the first launch takes longer while `uv` fetches the locked dependencies.

### 9.2 GitHub Actions CI/CD pipeline for building the standalone executable
The repository includes a GitHub Actions workflow (`.github/workflows/build.yml`) that builds the standalone executable for Windows, macOS, and Linux on every push to `main` (and on demand via `workflow_dispatch`). Each matrix entry runs `uv sync --group packaging --frozen`, creates `dist/` (absent on a fresh checkout — PyCrucible does not create missing parent directories), and runs PyCrucible with the project's own `uv` (`--uv-path "$(which uv)"`). Windows output carries the `.exe` extension; each executable is uploaded as a named artifact.

```yaml
# .github/workflows/build.yml (abridged)
jobs:
  build:
    strategy:
      matrix:
        include:
          - os: ubuntu-latest
            output: primut-linux-x86_64
          - os: windows-latest
            output: primut-windows-x86_64.exe
          - os: macos-latest
            output: primut-macos-aarch64
    runs-on: ${{ matrix.os }}
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v5
        with:
          python-version: "3.13"
      - run: uv sync --group packaging --frozen
        shell: bash
      - run: mkdir -p dist
        shell: bash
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


