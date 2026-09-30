"""
Correction workflow for partially-failed mutagenesis.

When a constructed variant is sequenced and some of the target mutations turn
out to be **missing** (the mutagenesis only partially succeeded), PriMut offers a
*correction* pathway: re-iterate on the obtained product by starting from the
mutations that sequencing actually confirmed and designing a new generation
pathway that introduces only the **missing** mutations.

This module is pure logic (no I/O, no GUI) and reuses the existing, well-tested
machinery:

- :func:`primut.core.mutation.apply_mutations` builds the obtained product's
  DNA (the Variant base template with the obtained mutations applied) — the sequence the
  correction actually starts from.
- :class:`~primut.core.primer_design.PrimerGenerator` designs the primers for
  the missing mutations *relative to the obtained product*, so the primers
  anneal to the sequence that is physically present.
- :class:`~primut.core.build_order.BuildOrderPlanner` turns the obtained product
  (treated as an existing template) + the intended target into a minimal
  correction protocol.

The DNA sequence is the single source of truth throughout; amino-acid
coordinates are only used to identify which mutations are missing.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from primut.core.mutation import Mutation, apply_mutations, mutation_position, parse_mutation
from primut.core.primer_design import PrimerGenerator, PrimerSet
from primut.protocol_model import Protocol


@dataclass
class CorrectionPlan:
    """
    The result of planning a correction for a partially-failed variant.

    Attributes:
        intended_label: the label of the variant that failed to fully mutate.
        intended_mutations: the full target mutation set (protein coordinates).
        obtained_mutations: the mutations sequencing actually confirmed.
        missing_mutations: the intended mutations that are absent from the
            obtained product (the correction target).
        needs_correction: ``False`` when nothing is missing (the product is
            already correct) and no pathway is generated.
        template_dna: the obtained product's DNA (Variant base + obtained mutations) —
            the sequence the correction pathway starts from.
        primer_sets: primer pairs designed for the missing mutations, relative
            to :attr:`template_dna`.
        protocol: the correction generation pathway (obtained → intended).

    """

    intended_label: str
    intended_mutations: list[str] = field(default_factory=list)
    obtained_mutations: list[str] = field(default_factory=list)
    missing_mutations: list[str] = field(default_factory=list)
    needs_correction: bool = False
    template_dna: str = ""
    primer_sets: list[PrimerSet] = field(default_factory=list)
    protocol: Protocol | None = None


def _normalize(mutations: list[str] | str) -> list[str]:
    """
    Normalise a mutation list (or a comma-joined string) to uppercase strings.

    :param mutations: mutation strings, or a single comma-joined string.
    :return: the uppercase mutation strings (order preserved, blanks dropped).
    """
    if isinstance(mutations, str):
        raw = list(mutations.split(","))
    else:
        raw = list(mutations)
    return [m.strip().upper() for m in raw if m.strip()]


def missing_mutations(intended: list[str] | str, obtained: list[str] | str) -> list[str]:
    """
    Return the intended mutations that are absent from the obtained set.

    A mutation is "missing" when it is in ``intended`` but not in ``obtained``
    (compared by their ``"A123B"`` string form). The result is sorted by
    protein position for a stable, readable ordering.

    :param intended: the full target mutation set.
    :param obtained: the mutations sequencing confirmed.
    :return: the missing mutations, sorted by position.
    """
    intended_set = set(_normalize(intended))
    obtained_set = set(_normalize(obtained))
    missing = list(intended_set - obtained_set)
    return sorted(missing, key=mutation_position)


def _parse_mutations(mutations: list[str]) -> list[Mutation]:
    """
    Parse a list of mutation strings into :data:`Mutation` tuples.

    :param mutations: the mutation strings.
    :return: the parsed mutation tuples.
    :raises ValueError: if any mutation string is malformed.
    """
    return [parse_mutation(m) for m in mutations]


def plan_correction(
    intended_label: str,
    intended_mutations: list[str] | str,
    obtained_mutations: list[str] | str,
    variant_base_dna: str,
    *,
    variant_prefix: str | None = None,
    max_mutations_per_step: int = 1,
    mode: str = "standard",
    flank_size_bases: int = 30,
) -> CorrectionPlan:
    """
    Plan a correction pathway for a partially-failed variant.

    The correction starts from the **obtained** product (the Variant base template with the
    obtained mutations applied) and designs a new generation pathway that
    introduces only the **missing** mutations to reach the intended target.

    :param intended_label: the label of the variant to correct.
    :param intended_mutations: the full target mutation set.
    :param obtained_mutations: the mutations sequencing confirmed present.
    :param variant_base_dna: the Variant base template DNA (flanks + CDS + stop).
    :param variant_prefix: label prefix for the correction constructs (defaults
        to ``"<intended_label>-fix-"``).
    :param max_mutations_per_step: primer groups to batch per reaction.
    :param mode: the protocol mode (``standard`` or ``colony_based``).
    :param flank_size_bases: CDS flank length (matches the template convention).
    :return: a :class:`CorrectionPlan` (``needs_correction`` is ``False`` when
        nothing is missing).
    """
    from primut.core.build_order import BuildOrderPlanner

    intended = _normalize(intended_mutations)
    obtained = _normalize(obtained_mutations)
    missing = missing_mutations(intended, obtained)
    prefix = variant_prefix if variant_prefix is not None else f"{intended_label}-fix-"

    if not missing:
        # The product already carries every intended mutation — nothing to fix.
        return CorrectionPlan(
            intended_label=intended_label,
            intended_mutations=intended,
            obtained_mutations=obtained,
            missing_mutations=[],
            needs_correction=False,
            template_dna="",
            primer_sets=[],
            protocol=None,
        )

    # The obtained product's DNA: the Variant base template with the obtained mutations
    # applied. This is the sequence physically present and the correction starts
    # from here, so the primers anneal to it (not to the Variant base).
    obtained_parsed = _parse_mutations(obtained)
    template_dna = apply_mutations(variant_base_dna, obtained_parsed, flank_size_bases // 3)

    # Design primers for the missing mutations relative to the obtained product.
    generator = PrimerGenerator(flank_size_bases=flank_size_bases)
    primer_sets = generator.generate_primers(template_dna, missing)

    # Build the correction pathway: the obtained product is the existing template
    # and the intended set is the target, so the planner adds only the missing
    # mutations in (batched) steps from the obtained product to the intended one.
    planner = BuildOrderPlanner(
        variant_input=[intended],
        max_mutations_per_step=max_mutations_per_step,
        variant_prefix=prefix,
        primer_sets=[ps.__dict__ for ps in primer_sets],
        existing_databank={intended_label: ",".join(obtained)} if obtained else None,
        skip_databank=False,
        mode=mode,
    )
    protocol = planner.plan()

    return CorrectionPlan(
        intended_label=intended_label,
        intended_mutations=intended,
        obtained_mutations=obtained,
        missing_mutations=missing,
        needs_correction=True,
        template_dna=template_dna,
        primer_sets=primer_sets,
        protocol=protocol,
    )


def correction_constructs(plan: CorrectionPlan) -> list[tuple[str, list[str]]]:
    """
    Return the new constructs a correction creates, as ``(label, mutations)`` pairs.

    These are the corrected products (the protocol's new variants, e.g.
    ``V-01-fix-01``) — *not* the obtained base template. Storing them in the
    variant databank is what makes the correction **re-iteratable**: a corrected
    product can be sequenced, and if it still fails, corrected again.

    :param plan: a :class:`CorrectionPlan`.
    :return: ``(label, mutation-list)`` pairs, in the protocol's order.
    """
    if plan.protocol is None:
        return []
    return [(v.label, list(v.mutations)) for v in plan.protocol.all_variants]


def correction_parent_map(plan: CorrectionPlan) -> dict[str, str]:
    """
    Map each corrected construct to the parent variant it was generated from.

    This is the **parent dependency** that makes the mutagenesis tree traceable:
    for every new construct the correction creates, which existing template it was
    mutated from (the obtained product, or an earlier correction step). Stored on
    each variant's ``parent`` field so the tree can be reconstructed later.

    :param plan: a :class:`CorrectionPlan`.
    :return: ``{construct_label: parent_label}`` for each protocol step.
    """
    if plan.protocol is None:
        return {}
    return {step.new_variant: step.parent_variant for round_ in plan.protocol.rounds for step in round_.steps}
