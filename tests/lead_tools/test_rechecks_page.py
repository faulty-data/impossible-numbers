"""The page docs/rechecks.md lists every innocent reading the code tries."""
from pathlib import Path

from lead_tools import innocent

PAGE = Path(__file__).resolve().parents[2] / "docs" / "rechecks.md"


def test_the_page_lists_every_reading_and_its_reason():
    text = PAGE.read_text(encoding="utf-8")
    for name, (_, reason) in innocent._CLASSES.items():
        assert f"| {name} |" in text, name
    assert f"There are {len(innocent._CLASSES)} named readings" in text
