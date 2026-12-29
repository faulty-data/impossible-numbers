"""Rule S: pairs of series, and files, that are set aside by their headings or their file name (task D5)."""

import re
import unicodedata

CONTROL_WORDS = frozenset("""control controls ctrl ctrls vehicle vehicles baseline baselines reference references
untreated placebo placebos comparison comparisons sham shams mock mocks wt wildtype""".split())

DERIVED_WORDS = frozenset("""norm normed normalised normalized normalisation normalization scaled rescaled relative
percent percentage pct % per rate rates ratio ratios index indexed indices adjusted adj weighted centred centered
demeaned corrected converted fold log logged ln std standardised standardized z""".split())

UNIT_WORDS = frozenset("""$ € £ ¥ usd eur gbp dollar dollars cent cents k thousand thousands million millions mn bn
billion billions g mg kg lb lbs pound pounds oz ounce ounces ton tons tonne tonnes m cm mm km mi mile miles ft foot
feet inch inches yd yard yards meter meters metre metres sqft sqm acre acres hectare hectares ha l ml liter liters
litre litres gal gallon gallons sec secs second seconds min mins minute minutes hr hrs hour hours day days wk wks
week weeks mo mos month months yr yrs year years c f celsius fahrenheit kelvin mph kph kmh""".split())

MADE_UP_PREFIXES = ("simulat", "synthetic", "montecarlo", "bootstrap")
MADE_UP_STEMS = ("sim", "simul", "synth", "synthetic", "example", "template")
MADE_UP_ORDINARY = ("test", "demo", "toy", "fake", "dummy", "mock", "sample")
MADE_UP_ENDINGS = ("", "s", "data", "dat", "set", "sets", "file", "files", "run", "runs", "out", "output")

_PIECES = re.compile(r"[^\W\d_]+|\d+|[%$€£¥]")


def tokens(text) -> tuple:
    found = []
    for piece in _PIECES.findall(unicodedata.normalize("NFKC", text)):
        start = 0
        for i in range(1, len(piece)):
            if piece[i - 1].islower() and piece[i].isupper():
                found.append(piece[start:i])
                start = i
        found.append(piece[start:])
    return tuple(t.casefold() for t in found)


def squeezed(text) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKC", text).casefold() if ch.isalnum())


def is_control(words) -> bool:
    if any(w in CONTROL_WORDS for w in words):
        return True
    return any(words[i] == "wild" and words[i + 1] == "type" for i in range(len(words) - 1))


def pair_set_aside(heading_a, heading_b):
    a, b = heading_a or "", heading_b or ""
    if squeezed(a) == squeezed(b):
        return "same_heading"
    ta, tb = set(tokens(a)), set(tokens(b))
    if ta <= tb or tb <= ta:
        return "heading_within"
    if is_control(tokens(a)) and is_control(tokens(b)):
        return "shared_control"
    return None


def derived(heading) -> bool:
    return any(t in DERIVED_WORDS or t in UNIT_WORDS for t in tokens(heading or ""))


def file_set_aside(file_name):
    """Rule 6 (S5): the words of the file's own name, without folders or extension, name made-up data."""
    last = re.split(r"[/\\]", file_name)[-1]
    last = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", last)
    words = [t for t in tokens(last) if any(ch.isalpha() for ch in t)]
    data_words = MADE_UP_ENDINGS[2:]
    for k, t in enumerate(words):
        after = words[k + 1] if k + 1 < len(words) else None
        if t.startswith(MADE_UP_PREFIXES) or (t == "monte" and after == "carlo"):
            return "made_up_by_name"
        for stem in MADE_UP_STEMS:
            if t.startswith(stem) and t[len(stem):] in MADE_UP_ENDINGS:
                return "made_up_by_name"
        for word in MADE_UP_ORDINARY:
            if t.startswith(word):
                rest = t[len(word):]
                if rest in data_words:
                    return "made_up_by_name"
                if rest in ("", "s") and (len(words) == 1 or after in data_words):
                    return "made_up_by_name"
    return None
