"""Tunable thresholds. The defaults here must match protocol/protocol.toml."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, fields
from pathlib import Path


@dataclass(frozen=True)
class Params:
    eps: float = 1e-9
    exception_min_flags: int = 3
    exception_min_share: float = 0.5
    exception_min_flags_for_share: int = 2
    coherence_max_relation_failures: int = 1
    default_significance_line: float = 0.05
    gate1_min_hit_rate: float = 0.80
    wilson_z: float = 1.959963984540054
    review_understated: bool = True
    missing_allowance: float = 0.10
    assume_wald_ci: bool = True
    # Loosened rules (draft section for protocol 1.3). Each flag that rests on one names it.
    assumed_star_legend_when_unstated: bool = True
    parens_unstated_test_all_readings: bool = True
    percent_base_unstated_test_both: bool = True
    binary_from_row_label: bool = True
    binary_from_row_label_max_sd: float = 0.6
    binary_unknown_n: int = 30
    tier2_candidate_on_crossing: bool = True
    # Values not possible for the sample size or the printed range (draft section,
    # design note possible-values): rules A, B and C.
    sd_against_printed_range: bool = True
    percent_of_whole_people: bool = True
    percent_n_from_column_head: bool = True
    sd_of_whole_numbers: bool = True

    def __post_init__(self) -> None:
        def bad(name: str) -> ValueError:
            return ValueError(f"invalid value for {name}: {getattr(self, name)!r}")

        def is_num(v: object) -> bool:
            return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v

        def is_int(v: object) -> bool:
            return isinstance(v, int) and not isinstance(v, bool)

        if not (is_num(self.eps) and 0 <= self.eps <= 1e-6):
            raise bad("eps")
        if not (is_int(self.exception_min_flags) and self.exception_min_flags >= 2):
            raise bad("exception_min_flags")
        if not (is_int(self.exception_min_flags_for_share)
                and 1 <= self.exception_min_flags_for_share <= self.exception_min_flags):
            raise bad("exception_min_flags_for_share")
        if not (is_num(self.exception_min_share) and 0 < self.exception_min_share <= 1):
            raise bad("exception_min_share")
        if not (is_int(self.coherence_max_relation_failures) and self.coherence_max_relation_failures >= 0):
            raise bad("coherence_max_relation_failures")
        if not (is_num(self.default_significance_line) and 0 < self.default_significance_line < 1):
            raise bad("default_significance_line")
        if not (is_num(self.gate1_min_hit_rate) and 0 < self.gate1_min_hit_rate <= 1):
            raise bad("gate1_min_hit_rate")
        if not (is_num(self.wilson_z) and 0 < self.wilson_z <= 5):
            raise bad("wilson_z")
        if not isinstance(self.review_understated, bool):
            raise bad("review_understated")
        if not (is_num(self.missing_allowance) and 0 <= self.missing_allowance <= 0.5):
            raise bad("missing_allowance")
        for name in ("assume_wald_ci", "assumed_star_legend_when_unstated", "parens_unstated_test_all_readings",
                     "percent_base_unstated_test_both", "binary_from_row_label", "tier2_candidate_on_crossing",
                     "sd_against_printed_range", "percent_of_whole_people", "percent_n_from_column_head",
                     "sd_of_whole_numbers"):
            if not isinstance(getattr(self, name), bool):
                raise bad(name)
        if not (is_num(self.binary_from_row_label_max_sd) and 0 < self.binary_from_row_label_max_sd <= 1):
            raise bad("binary_from_row_label_max_sd")
        if not (is_int(self.binary_unknown_n) and self.binary_unknown_n >= 2):
            raise bad("binary_unknown_n")


# The parameters as protocol 1.2.1 froze them: every loosened rule off.
STRICT_1_2_1 = dict(review_understated=False, assume_wald_ci=False, assumed_star_legend_when_unstated=False,
                    parens_unstated_test_all_readings=False, percent_base_unstated_test_both=False,
                    binary_from_row_label=False, binary_unknown_n=2, tier2_candidate_on_crossing=False,
                    sd_against_printed_range=False, percent_of_whole_people=False,
                    percent_n_from_column_head=False, sd_of_whole_numbers=False)


def load_params(path: Path) -> Params:
    with open(path, "rb") as fh:
        data = tomllib.load(fh)
    table = data.get("params", {})
    known = {f.name for f in fields(Params)}
    unknown = sorted(set(table) - known)
    if unknown:
        raise ValueError(f"unknown parameter(s) in [params]: {', '.join(unknown)}")
    return Params(**table)
