# Primer Design Pipeline — Rules & Heuristics

A complete extraction of the design rules, heuristics, and hard-coded thresholds from the
legacy pipeline in `src/PriMut_old/` (`primer_core.py`, `primer_gui.py`, `primer_io.py`).
This document is a reference for the rules themselves; the legacy code remains the source
of truth for exact behaviour.

The pipeline has four independent design stages:

1. **SDM primer design** (`PrimerGenerator`) — site-directed-mutagenesis primer pairs per mutation group.
2. **SLiCE / Gibson assembly primer design** (`SLiCEPrimerDesigner`) — junction primers for fragment assembly.
3. **Protocol planning / build order** (`MutagenesisProtocol`) — which variants to build in which order.
4. **Mutation extraction** (`needleman_wunsch` / `find_mutations_from_alignment`) — deriving a mutation list from an aligned variant protein.

---

## 1. Input parsing & validation

### 1.1 Sequence format
- The DNA template must contain **only `A T G C`** (`re.fullmatch(r"[ATGC]+", dna)`).
- The length must be **a multiple of 3**.
- The sequence must be **at least 66 bases** = `2 × flank (30) + 6` (minimum one start + one stop codon for the CDS).
- Newlines are stripped; the sequence is upper-cased before use.

### 1.2 Flank convention (the 30 bp template contract)
- The template DNA is the **full CDS including the stop codon**, plus **exactly 30 bp upstream and 30 bp downstream** flank.
- `flank_size_bases = 30`, `flank_size_codons = 10` (30 // 3).
- **Start codon check:** the codon at `dna[30:33]` (first codon after the upstream flank) is reported to the user with its amino acid — the user must **manually confirm the reading frame** (the app does not require ATG, it only surfaces the first codon).
- **Stop codon check:** `dna[-33:-30]` (the codon immediately before the last 30 bases) **must** be a stop codon (`TAA`, `TAG`, `TGA`); otherwise the sequence is rejected.
- **Coding position → DNA index:** protein position `p` (1-based) maps to DNA index `((p - 1) + flank_size_codons) * 3`. This offset is applied everywhere (validation, mutation application, codon start/ends).

### 1.3 Mutation parsing
- Format: one-letter AA + position + one-letter AA, e.g. `K49R`.
- GUI validation regex: `^[ACDEFGHIKLMNPQRSTVWY]\d+[ACDEFGHIKLMNPQRSTVWY]$` (standard 20 AAs only; `*`/`X` are rejected).
- **No duplicate mutations** within one variant line.
- One variant per line; mutations within a line are comma-separated.
- **Mutation ↔ wild-type check:** every mutation must match the WT residue encoded by the corresponding codon; a mismatch raises an error naming the codon and the WT residue.

---

## 2. Codon selection (minimal-diff rule)

- `get_best_codon(amino_acid, original_codon)`:
  - If the **original codon** codes for the target amino acid → **keep it** (silent context preserved).
  - Otherwise → the **first codon in the standard genetic-code table order** that codes for the target amino acid.
- Consequence: a mutation changes the **minimum number of nucleotides** possible (usually 1, sometimes 2), and the choice is deterministic (table order, not frequency/optimisation).
- `count_nt_changes` counts the actual nucleotide differences between WT and mutated sequence (used for the split rule below).

---

## 3. Mutation grouping (which mutations share a primer pair)

- **Merge rule:** mutations are sorted by position, then greedily grouped while the distance between a mutation and the **last mutation of the current group** is **≤ 21 nt** (`max_distance_nt = 21`, i.e. ≤ 7 codons apart).
- **Split rule:** each merged group is re-split so that the **actual number of nucleotide changes** (after codon selection) is **≤ 6** per primer pair (`max_nt_changes = 6`). Splitting is greedy in position order.
- Rationale: a merged group with >6 nt changes would compromise primer performance (too many mismatches vs. the template).
- **Per-variant generation (workflow rule):** primer design is invoked **once per variant**, never with all variants in a single call. The generator flattens its input and merges nearby mutations, so a single combined call would let mutations from *different* variants merge into the same primer group merely because they sit close in the sequence.
- **Deduplication:** primer sets are de-duplicated by the `(forward_primer, reverse_primer)` pair before saving, since different variants can produce identical pairs.

---

## 4. Overlap optimisation (where the mutation sits in the primer)

The overlap is the part of the primer that carries the mutations and anneals to the *mutant* sequence. It is found by a scored window search (`_find_optimal_overlap`).

### 4.1 Window constraints
- Overlap length: **15 nt** target (`MAX_OVERLAP_LEN = 15`).
- **Hard cutoff:** a window is rejected unless it has **≥ 2 nt** of flanking sequence on *both* sides of the mutations (`crit_flank_limit = 2`).
- **Soft target:** **≥ 4 nt** of flank on both sides (`min_inside_flank = 4`); each missing nt below 4 costs a penalty of **50** (`penalty_per_missing = 50`) in the score.
- The window must contain **at least one** mutation.

### 4.2 Scoring function (higher is better)

For a candidate window: `count` = mutations inside; `rev_flank` = template nt **upstream (5′) of the first mutation** (`first_inside − start_pos`); `fwd_flank` = template nt **downstream (3′) of the last mutation** (`end_pos − (last_inside + 3)`); `total_wt_nt` = overlap nt not part of a mutation codon; `ext_span` = span (max−min) of the mutation positions that fall **outside** the window; `overlap_tm` = Tm of the overlap:

```
score = count * 1000
      + fwd_flank * 1.5        # forward_flank_weight  (nt downstream of the last mutation)
      + rev_flank * 2.0        # reverse_flank_weight  (nt upstream of the first mutation — weighted heavier)
      + total_wt_nt * 0.5      # wt_inside_weight
      - ext_span * 10          # mutations left outside the overlap are bad
      - flank_penalty          # 50 per nt below the 4-nt soft target, per side
      - abs(overlap_tm - 68.0) # pull the overlap Tm toward 68 °C
      - start_pos * 0.2        # upstream_bias_weight: slight preference for earlier (5′-ward) windows
```

Interpretation of the priorities encoded by the weights:
1. **Maximise the number of mutations in the overlap** (×1000 dominates everything).
2. **Keep the overlap Tm near 68 °C**.
3. **Adequate flanking** on both sides (reverse slightly more important than forward).
4. **Include mutations rather than leaving them out** (extension span penalty).
5. Prefer a slightly more **upstream** window as a tie-breaker.

### 4.3 Search stages (fallback ladder)
1. **Stage 1:** search all 15-nt windows; take the best that satisfies the soft target (≥ 4 nt both sides).
2. **Stage 2:** if none, search **16-nt** and **17-nt** windows (up to **+2 nt** extension) and take the overall best score.
3. **Fallback:** centre a 15-nt window between the first and last mutation (clamped to the sequence bounds); no scoring.

---

## 5. Primer construction & Tm balancing

### 5.1 Building the pair
- **Forward primer** = `overlap + 15 nt` of template immediately **downstream** of the overlap (`MIN_EXTENSION_LEN = 15`).
- **Reverse primer** = `reverse_complement(overlap) + reverse_complement(15 nt)` of template immediately **upstream**.
- The reverse primer is the **reverse complement** of the overlap + upstream template.

### 5.2 Iterative one-base extension (Tm balancing)
- **Target Tm: 68.0 °C** (`TARGET_TM`). (`MIN_TM = 55.0` is defined as a floor but is **not referenced** by the balancing loop — the loop drives both primers up to the 68 °C target.)
- **Pair balance: |Tm(fwd) − Tm(rev)| ≤ 3.0 °C** (`MAX_TM_DIFF`).
- Loop (max **30 attempts**): while `tm_diff > 3.0` or `fwd_tm < 68.0` or `rev_tm < 68.0`:
  - Extend the **lower-Tm primer by exactly one base** (the extension grows into the template: forward extends 3′-ward/downstream, reverse extends 5′-upstream of the overlap).
  - Stop early when either primer reaches **45 nt** (`MAX_PRIMER_LEN = 45`) or the extension would leave the template.
- **Primer length bounds: 30 nt minimum (`MIN_PRIMER_LEN = 30`, achieved by overlap + 15-nt extension), 45 nt maximum.**
- Tm is computed with **primer3 `calc_tm` (nearest-neighbour)**; values are rounded to 2 decimals.

### 5.3 Sequential multi-step builds (no reverse mutation)
- When a variant needs several primer pairs (because of the grouping/splitting rules), each subsequent pair is designed on the **already-mutated sequence** from all previous steps (the full cumulative mutation set is applied before the overlap search). This guarantees no step re-introduces the wild-type codon of an earlier mutation.
- Each primer set records `depends_on` = the id of the previous set, so the build order is explicit.

### 5.4 GC content status (reporting, not design)
- **40–60 %**: `optimal` (no message).
- **> 60–70 %**: `acceptable` ("GC content slightly high").
- **> 70 %**: `warning` ("GC content too high").
- **< 40 %**: `warning` ("GC content too low").
- GC % is rounded to 1 decimal. Statuses are stored per primer and per overlap but do **not** drive the design loop (Tm does).

---

## 6. SLiCE / Gibson assembly primer design

`SLiCEPrimerDesigner` designs junction primers for fragment assemblies (e.g. gene insertion into a plasmid backbone).

### 6.1 Parameters (defaults, all user-configurable in the GUI)
- Overlap length range: **15–25 bp** (`overlap_length_range = (15, 25)`).
- Overlap Tm range: **55–65 °C** (`overlap_tm_range = (55, 65)`).
- Primer Tm target: **60.0 °C**; acceptable primer Tm range **58–62 °C**.

### 6.2 Overlap discovery
- For each junction, compare the **3′-end of the upstream fragment** with the **5′-end of the downstream fragment**.
- Search overlap lengths **longest first (25 → 15)**; take the **first (longest) exact match** whose Tm lies inside **55–65 °C**.
- Fallback: the shortest overlap (capped at the min length and both fragment lengths) even if its Tm is out of range.

### 6.3 Primer composition
- **Forward primer** = junction overlap + binding sequence; the binding part is extended from the fragment start **from 15 nt up to 30 nt** until its Tm ≥ 58 °C (the min of the primer Tm range).
- **Reverse primer** = `RC(next-junction overlap) + RC(binding)`, binding extended from the fragment end the same way.
- So every primer = **overlap (5′) + ~15–30 nt specific binding (3′)**.

### 6.4 Assembly validation rules
- Any fragment **< 50 bp** is flagged ("very short").
- Every junction must have: an overlap of **≥ 15 bp**, with Tm **≥ 55 °C** (low-Tm issue) and **≤ 65 °C** (high-Tm issue).

---

## 7. Protocol planning & build order (variant sequencing)

`MutagenesisProtocol.run()` decides which existing variant each target variant is built from, and in which rounds.

### 7.1 Rules
- **Variant identity key:** a variant is identified by its mutation set, canonicalised as mutations **sorted by position**, comma-joined (case-insensitive; tuple and string mutations both normalised).
- **Reuse:** if a target's mutation set already exists in the variant databank, it is **reused as-is** — no new build step is generated (it is listed as a pre-existing variant instead).
- **Base/parent selection (`get_base_variant`):** the parent of a target variant is the **largest existing variant whose mutation set is a subset of the target** — i.e. the most-mutated direct ancestor. The build adds only the *delta* mutations.
- **Primer-group selection per mutation:** for each target mutation, candidate primer groups must (a) have **all** of their mutations inside the target variant and (b) contain **at least one mutation not yet present** in the current build. The chosen group is the one covering the **most target mutations** (tie-break: the **largest** group).
- **Batching:** at most **`max_mutations_per_step` primer groups** (default **1** in the GUI) are combined into one round/step; each step produces one intermediate variant.
- **Round numbering:** a step is filed under the round equal to the **total mutation count of the resulting variant** — i.e. rounds correspond to "variants with N mutations", so all one-mutation intermediates sit in round 1, all two-mutation ones in round 2, etc.
- **Variant labelling:** `prefix + 2-digit sequence number` (e.g. `3FCR-01`); the next number is `max(existing numbers for this prefix) + 1`.
- **Databank persistence & undo:** the full pre-write databank state is deep-copied onto an undo stack before each run; "undo" restores the last snapshot and removes the generated primer/protocol files.
- **`list_existing_as_steps` mode** ("skip databank"): ignores the stored databank, starts from `wildtype`, and lists every intermediate as an explicit step.

### 7.2 Variant hierarchy (for failure handling / display)
- `build_variant_hierarchy`: for each variant, the parent is the **largest strict-subset** variant in the databank (most-mutated ancestor); used to reason about which intermediate failed when a build does not work out.

---

## 8. Mutation extraction (alignment-based)

Used by the "Mutation extractor" route (paste a FASTA of variant proteins; derive the mutation list).

- **Reference protein** = translation of the WT DNA **with the 30 bp flanks removed** (`dna[30:-30]`); the reference DNA must be **> 60 bp**.
- **Alignment:** Needleman–Wunsch **global** alignment with scoring **match +2, mismatch −1, gap −2**.
- **Mutation reporting:** only **substitutions** are reported (mismatched aligned column → `R{ref_pos}V`); **indels are not reported** as mutations (gaps are skipped).
- **Identity** = matched positions / aligned (non-gap) positions; returned but **not thresholded** in the legacy pipeline (all extracted lines are accepted).
- Variants with zero mutations yield an empty line and are reported as "all sequences identical to ref".

---

## 9. Plasmid feature annotation (regex heuristics)

`PlasmidAnnotator` scans a loaded plasmid with fixed patterns (used to label the circular map):

| Feature type | Pattern | Meaning |
|---|---|---|
| promoter | `TTGACA.{15,19}TATAAT` | bacterial −35/−10 promoter |
| promoter | `TATA[AT]A[AT]` | TATA box |
| terminator | `AAAAAA` | poly-A signal |
| terminator | `TTTTTT` | transcription terminator |
| restriction_site | `GAATTC` / `GGATCC` / `AAGCTT` / `CTGCAG` / `GTCGAC` / `GCTAGC` / `CATATG` / `GGTCTC` / `CACCTGC` | EcoRI / BamHI / HindIII / PstI / SalI / NheI / NdeI / BsaI / AarI |
| ori | `TTGAGA[GT]ACAGC` | ColE1 origin |
| ori | `AATGATACGGCGAC` | pBR322 origin |
| marker | `ATG[ATGC]{300,900}(TAG\|TAA\|TGA)` | resistance gene (ORF 300–900 bp) |

Matches are returned sorted by start position.

---

## 10. Label printing (Herma 10900)

- Layout per A4 page: **7 columns × 27 rows** of labels.
- Label size **25.3 mm × 9.9 mm**; horizontal spacing **2.5 mm**; top margin **13.5 mm**; left margin **10.3 mm**; font **5.5 pt** Helvetica.
- Variants are sorted (natural alphanumeric sort — `A9` before `A10`) and placed row-major from a user-chosen start row/column, continuing onto further pages as needed.

---

## 11. Tm calculation & robustness

- Tm is always **primer3 `calc_tm`** (nearest-neighbour method) — no oligo/dTm fallback.
- primer3 is **validated once at import** with a known sequence (`calc_tm("ATGCG…") > 10 °C`); if the import or the check fails, a module flag disables Tm (all values reported as **0.0**) and the GUI shows a persistent **warning banner** telling the user to reinstall `primer3-py`.
- Reverse complement handles `N` (passed through, upper-cased output).

---

## 12. Master table of constants

| Constant | Value | Meaning |
|---|---|---|
| `flank_size_bases` | 30 | upstream/downstream flank in the template DNA |
| `flank_size_codons` | 10 | flank in codons (30 // 3) |
| `MIN_PRIMER_LEN` | 30 | minimum primer length (nt) |
| `MAX_PRIMER_LEN` | 45 | maximum primer length (nt) |
| `MIN_EXTENSION_LEN` | 15 | specific-binding extension added to the overlap (nt) |
| `TARGET_TM` | 68.0 | target primer Tm (°C) for SDM primers |
| `MIN_TM` | 55.0 | minimum acceptable primer Tm (°C) |
| `MAX_TM_DIFF` | 3.0 | maximum |Tm difference| within a pair (°C) |
| `MAX_OVERLAP_LEN` | 15 | mutation-carrying overlap length (nt) |
| `max_distance_nt` | 21 | merge distance between mutations (nt; ≤ 7 codons) |
| `max_nt_changes` | 6 | max nucleotide changes per primer pair |
| `min_inside_flank` | 4 | soft target: template flank inside the overlap, per side (nt) |
| `crit_flank_limit` | 2 | hard cutoff: minimum flank inside the overlap, per side (nt) |
| `forward_flank_weight` | 1.5 | overlap score weight per nt downstream of the last mutation |
| `reverse_flank_weight` | 2.0 | overlap score weight per nt upstream of the first mutation |
| `wt_inside_weight` | 0.5 | overlap score weight per WT nt inside the overlap |
| `penalty_per_missing` | 50 | overlap score penalty per flank nt below the 4-nt target |
| `upstream_bias_weight` | 0.2 | overlap score penalty per nt of window start position |
| mutation-count weight | 1000 | overlap score weight per mutation inside the window |
| extension-span penalty | 10 | overlap score penalty per nt of mutation span left outside the window |
| Tm-balancing attempts | 30 | max one-base extension iterations per pair |
| GC optimal | 40–60 % | no warning |
| GC acceptable | 60–70 % | "slightly high" |
| GC warning | > 70 % or < 40 % | "too high" / "too low" |
| SLiCE overlap length | 15–25 bp | searched longest-first |
| SLiCE overlap Tm | 55–65 °C | acceptance window for a junction overlap |
| SLiCE primer Tm | 60 target, 58–62 range | junction-primer binding-region Tm |
| SLiCE binding extension | 15–30 nt | extended until Tm ≥ 58 °C |
| SLiCE min fragment | 50 bp | "very short" warning threshold |
| NW scoring | +2 / −1 / −2 | match / mismatch / gap (mutation extraction) |
| max_mutations_per_step | 1 (GUI default) | primer groups combined per build round |
| min template length | 66 bp | 2×30 flank + 6 (one start + one stop codon) |
| label grid (Herma 10900) | 7 × 27 | columns × rows per A4 page |
