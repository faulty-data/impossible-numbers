"""The values and word lists of ``protocol/claim_check.toml``, made ready for matching."""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PROTOCOL = Path(__file__).resolve().parents[2] / "protocol" / "claim_check.toml"


@dataclass(frozen=True)
class Linking:
    """Part B's values: [claim_check.linking]."""
    max_tokens: int
    papers_per_kind: int
    seed: int
    mark_re: re.Pattern        # B4a: a mark that counts, once the legends are taken out
    mark_word_re: re.Pattern   # the words of a mark, wherever they stand
    legend_re: re.Pattern      # "ns = not significant"
    footnote_re: re.Pattern    # "a Not significant.", with the sign that ties it to its row
    both_marks_re: re.Pattern
    other_test_re: re.Pattern
    equivalence_re: re.Pattern
    header_rest_re: re.Pattern  # what follows the ratio's name in a header row: lower, upper, p
    guard_allows: frozenset    # B4e: hold-back words of part A that do not stop a sentence in part B
    guard_adds_re: re.Pattern  # B4e: phrases that stop a sentence in part B though part A lacks them
    effect_sign_re: re.Pattern
    legend_line_re: re.Pattern          # B4i: a whole line that only explains signs
    cut_before_re: re.Pattern           # B4f
    crude_re: re.Pattern                # B4g
    crude_or_adjusted_re: re.Pattern
    adjusted_name_re: re.Pattern        # "aOR"
    primary_re: re.Pattern              # B4g: with a word of not_adjusted_re, the paper may rest on its crude result
    not_adjusted_re: re.Pattern         # B4h and B4j: words that make a table's results crude ones
    max_flagged_in_100: int
    min_caught_in_100: int


@dataclass(frozen=True)
class Settings:
    version: str
    alpha: float
    estimate_window: int
    interval_window: int
    max_sentence: int
    interval_level: float
    ratio_names: tuple[str, ...]
    hold_back: tuple[str, ...]
    abbreviations: frozenset[str]
    ratio_re: re.Pattern
    interval_name_re: re.Pattern
    level_re: re.Pattern
    effect_re: re.Pattern
    hold_back_re: re.Pattern
    bayesian_re: re.Pattern
    label_re: re.Pattern
    linking: Linking


def _literal(phrase: str) -> str:
    """The phrase as a pattern: a space or hyphen inside it matches either, and a space may stand before ``%``."""
    parts = [re.escape(p).replace("%", r"\s*%") for p in re.split(r"[\s-]+", phrase)]
    return r"[\s-]+".join(parts)


def _start(phrase: str) -> str:
    """What may not stand before the phrase, so that it starts a word or a number."""
    if phrase[0].isdigit():
        return r"(?<![\w.])"
    if phrase[0] == ".":
        return r"(?<!\d)"
    return r"(?<![^\W_])" if phrase[0].isalnum() else ""


def _whole(phrase: str) -> str:
    return _start(phrase) + _literal(phrase) + (r"(?![^\W_])" if phrase[-1].isalnum() else "")


def _any(parts) -> str:
    return "(?:" + "|".join(sorted(parts, key=len, reverse=True)) + ")"


# What may stand between the column names of a header row: "Lower 95% CI", "(95% CI: lower, upper)".
_COLUMN_FILLER = (r"(?:[\s,;:()\[\]|]|\d+(?:\.\d+)?\s*%|(?<![^\W_])(?:CI|C\.I\.|CL|confidence|intervals?|limits?|bounds?)"
                  r"(?![^\W_])){0,24}")


def _linking(t: dict) -> Linking:
    words = "(?i:" + _any(_literal(w) for w in t["mark_words"]) + ")"
    units = _any(re.escape(w) for w in t["marks_not_after_a_digit"])
    others = [re.escape(w) for w in t["marks_short"] if w not in t["marks_not_after_a_digit"]]
    short = _any([re.escape(w) for w in t["marks_short"]])
    start, end = r"(?<![\w.-])", r"(?!\w)"
    signs = "[" + re.escape("".join(t["effect_signs"])) + "]"
    explained = (rf"(?:{signs}{{1,4}}\s*[pP](?:[\s-]*values?)?\s*[<\u2264]\s*0?\.\d+"
                 rf"|{short}\s*[=:]\s*{words}{end}|{words}\s*[=:]\s*{short}{end})")
    lower, upper = (_any(_whole(w) for w in t[k]) for k in ("header_lower", "header_upper"))
    return Linking(
        max_tokens=t["max_tokens"], papers_per_kind=t["papers_per_kind"], seed=t["seed"],
        mark_re=re.compile(rf"{start}(?:{_any([words, *others])}{end}|(?<!\d)(?<!\d ){units}(?![\w/-]))(?!\s*[=:])"),
        mark_word_re=re.compile(rf"{start}(?:{words}|{short}){end}"),
        legend_re=re.compile(
            rf"{start}(?:{short}{end}\s*(?:[=:,;-]|(?:means|indicates|denotes|stands for|is|for)\b)?\s*{words}{end}"
            rf"|{words}\s*[=:]\s*{short}{end}"
            rf"|{short}\s*[=:]\s*[pP](?:[\s-]*values?)?\s*(?:>=?|\u2265)\s*[\d.]+)"),
        footnote_re=re.compile(rf"(?<!\S)(?P<sign>[a-oq-z])\s+{words}{end}"),
        both_marks_re=re.compile(signs +
                                 r"|(?<![A-Za-z])[pP](?:[\s-]*values?)?\s*(?:=\s*)?[<\u2264]", re.I),
        other_test_re=re.compile(_any(_whole(w) for w in t["other_test_words"]), re.I),
        equivalence_re=re.compile(_any(_start(w) + _literal(w) for w in t["equivalence_stems"]), re.I),
        guard_allows=frozenset(w.lower() for w in t["guard_allows"]),
        guard_adds_re=re.compile(_any(_whole(w) for w in t["guard_adds"]), re.I),
        header_rest_re=re.compile(rf"{_COLUMN_FILLER}{lower}{_COLUMN_FILLER}{upper}{_COLUMN_FILLER}"
                                  r"(?<![^\W_])p(?:[\s-]*values?)?(?![^\W_])", re.I),
        effect_sign_re=re.compile(signs),
        legend_line_re=re.compile(rf"(?:(?i:notes?)\s*[.:]\s*)?{explained}(?:\s*[,;.]?\s*{explained})*\s*\.?"),
        cut_before_re=re.compile(_any(_whole(w) for w in t["cut_before_words"]), re.I),
        crude_re=re.compile(_any(_whole(w) for w in t["crude_words"]), re.I),
        crude_or_adjusted_re=re.compile(
            r"(?<!-)" + _any(_whole(w) for w in t["crude_words"] + t["adjusted_words"]), re.I),
        adjusted_name_re=re.compile(_any(_whole(w) for w in t["adjusted_names"])),
        primary_re=re.compile(_any(_whole(w) for w in t["primary_words"]), re.I),
        not_adjusted_re=re.compile(_any(_whole(w) for w in t["not_adjusted_words"]), re.I),
        max_flagged_in_100=t["max_flagged_in_100"], min_caught_in_100=t["min_caught_in_100"],
    )


def load_settings(path: Path | str = DEFAULT_PROTOCOL) -> Settings:
    with open(path, "rb") as f:
        t = tomllib.load(f)["claim_check"]
    short, long = t["ratio_names_short"], t["ratio_names_long"]
    not_log = "".join(rf"(?<!\b{re.escape(w)}[\s-])" for w in t["log_words"])
    name = _any(re.escape(n) for n in short) + "|(?i:" + _any(_literal(n) for n in long) + ")"
    interval = _any(re.escape(n) for n in t["interval_names"]) + "s?(?![^\\W_])"
    hold = tuple(t["hold_back"]) + tuple(t["hold_back_added"]) + tuple(t["hold_back_trial"])
    labels = _any(_literal(x) for x in t["labels"])
    caps = _any(_literal(x.upper()) for x in t["labels"])
    return Settings(
        version=t["version"], alpha=t["alpha"], estimate_window=t["estimate_window"],
        interval_window=t["interval_window"], max_sentence=t["max_sentence"], interval_level=t["interval_level"],
        ratio_names=tuple(short) + tuple(long), hold_back=tuple(t["hold_back"]),
        abbreviations=frozenset(a.lower() for a in t["abbreviations"]),
        ratio_re=re.compile(rf"(?<![^\W_])(?i:{not_log})(?:{name})s?(?![^\W_])"),
        interval_name_re=re.compile(rf"(?<![^\W\d_]){interval}", re.I),
        level_re=re.compile(rf"(?<![\w.])(\d+(?:\.\d+)?)\s*%[\s-]*{interval}", re.I),
        effect_re=re.compile("|".join([_start(x) + _literal(x) for x in t["effect_stems"]]
                                      + [_whole(x) for x in t["effect_words"]]), re.I),
        hold_back_re=re.compile("|".join(_whole(x) for x in sorted(hold, key=len, reverse=True)), re.I),
        bayesian_re=re.compile("|".join(_start(x) + _literal(x) for x in t["bayesian_stems"]), re.I),
        label_re=re.compile(rf"(?:(?i:{labels})(?:\s*[:.]\s*|$)|{caps}\s+(?=[A-Z0-9]))"),
        linking=_linking(t["linking"]),
    )
