"""The five pilot checks, keyed by type."""
from __future__ import annotations

from typing import Callable

from ..model import Table
from ..params import Params
from .base import CheckResult, CheckType
from .binary_sd import check_binary_sd
from .counts import check_counts
from .grim import check_grim
from .stars import check_stars
from .test_stats import check_test_stats

CHECKS: dict[CheckType, Callable[[Table, Params], CheckResult]] = {
    CheckType.STARS: check_stars,
    CheckType.TEST_STAT: check_test_stats,
    CheckType.BINARY_SD: check_binary_sd,
    CheckType.GRIM: check_grim,
    CheckType.COUNTS: check_counts,
}
