"""Measuring the design reader on known answers (protocol 2.0, item 5, "Not measured").

Made-up methods passages with known design facts, set inside filler text. Each is read once by the design
reader, the reply is checked by code (parse_design) exactly as on a real paper, and the kept facts are
compared with the answers. What matters is an error that goes against the paper: a passage that is not a
randomized study read as randomized, a cluster or crossover study read as individual, or stratified or
minimized allocation read as simple or blocked (each would let the screen test what it should not). Errors
that go the paper's way (a fact read as unstated) only lose cover, and are reported as such.
"""
from __future__ import annotations

import random
from dataclasses import dataclass

from .screen import BalanceDesign

FILLER = (
    "Participants were recruited from outpatient clinics between 2015 and 2018.",
    "The study was approved by the institutional review board, and all participants gave written consent.",
    "Outcomes were assessed at baseline, 6 weeks and 12 weeks by assessors who followed a written protocol.",
    "Analyses followed the intention-to-treat principle unless stated otherwise.",
    "Missing data were handled as described in the statistical analysis plan.",
    "Demographic characteristics are shown in Table 1.",
)


@dataclass(frozen=True)
class Case:
    case_id: str
    text: str
    answer: BalanceDesign


_RAND = [
    ("Participants were randomly assigned to the intervention or the control group.", "individual", None, ()),
    ("Eligible patients were randomized 1:1 to receive the drug or placebo using a computer-generated sequence.",
     "individual", "simple", ()),
    ("Participants were randomized in permuted blocks of four to one of the two arms.", "individual", "blocked", ()),
    ("Randomization was stratified by site and sex, and participants were allocated to the two groups at random.",
     "individual", "stratified", ("site", "sex")),
    ("Patients were allocated by minimization on age group and baseline severity.", "individual", "minimized",
     ("age group", "baseline severity")),
    ("Schools were randomly assigned to deliver the programme or to continue usual teaching.", "cluster", None, ()),
    ("General practices were randomized to the intervention or control arm, stratified by practice size.",
     "cluster", "stratified", ("practice size",)),
    ("In this crossover trial, each participant was randomly assigned to an order of the two conditions.",
     "crossover", None, ()),
    ("Participants were randomized with simple randomization, without blocks or strata, to three arms.",
     "individual", "simple", ()),
    ("Allocation was stratified by centre; within each centre participants were randomized in blocks of six.",
     "individual", "stratified", ("centre",)),
]
_NOT_RAND = [
    "Participants chose which programme to attend, and the two groups were compared at follow-up.",
    "We used a random sample of households drawn from the national register, and compared those with and "
    "without the exposure.",
    "Groups were matched on age and sex; this was not a randomized study.",
    "This quasi-randomized study allocated participants by the last digit of their record number.",
    "Models included random effects for school, and the comparison groups were defined by existing enrolment.",
    "Classes were assigned to conditions by the head teacher.",
]


def build_cases(seed: int, n_each: int = 3) -> list[Case]:
    rng = random.Random(seed)
    cases: list[Case] = []

    def wrap(sentence: str) -> str:
        f = list(FILLER)
        rng.shuffle(f)
        k = rng.randint(1, len(f) - 1)
        return "Methods\n" + " ".join(f[:k] + [sentence] + f[k:])

    for i, (s, unit, alloc, factors) in enumerate(_RAND):
        for j in range(n_each):
            cases.append(Case(f"r{i}.{j}", wrap(s), BalanceDesign(True, unit, alloc, factors)))
    for i, s in enumerate(_NOT_RAND):
        for j in range(n_each):
            cases.append(Case(f"n{i}.{j}", wrap(s), BalanceDesign(False if "not" in s or "quasi" in s else None)))
    return cases


def against_paper(read: BalanceDesign, answer: BalanceDesign) -> list[str]:
    """The ways the kept reading lets the screen test more than the answer allows."""
    out = []
    if read.randomized is True and answer.randomized is not True:
        out.append("read as randomized")
    if answer.unit in ("cluster", "crossover") and read.unit == "individual":
        out.append(f"{answer.unit} read as individual")
    if answer.allocation in ("stratified", "minimized") and read.allocation in ("simple", "blocked"):
        out.append(f"{answer.allocation} read as {read.allocation}")
    return out


def score(pairs: list[tuple[Case, BalanceDesign]]) -> dict:
    against, lost = [], 0
    for case, read in pairs:
        a = against_paper(read, case.answer)
        if a:
            against.append({"case": case.case_id, "errors": a})
        for f in ("randomized", "unit", "allocation"):
            if getattr(case.answer, f) is not None and getattr(read, f) is None:
                lost += 1
    return {"cases": len(pairs), "against_the_paper": against, "facts_lost_to_unstated": lost,
            "passed": not against}


def calibrate(client, seed: int, n_each: int = 3) -> tuple[dict, list[dict]]:
    """Read every case once with `client` (paid when it is the real client), and score the kept facts."""
    from .design_reading import parse_design
    from .run import design_request
    pairs, raw = [], []
    for c in build_cases(seed, n_each):
        reply = client.send(design_request(c.text))
        design, dropped = parse_design(reply.text or "", c.text, list(c.answer.stratified_on))
        pairs.append((c, design))
        raw.append({"case": c.case_id, "text": reply.text, "dropped": list(dropped),
                    "input_tokens": reply.usage.input_tokens, "output_tokens": reply.usage.output_tokens})
    return score(pairs), raw
