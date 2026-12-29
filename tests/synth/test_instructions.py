# tests/synth/test_instructions.py
from table_check.params import Params
from table_check.runner import run_table
from table_check.synth.instructions import INSTRUCTION_LINES, generate_instruction_pages
BANNED = ("fraud", "fabricat", "misconduct", "manipulat", "intent", "dishonest", "falsif")
def test_instruction_pages():
    pages = generate_instruction_pages(seed=3, n=6)
    assert [p.table.table_id for p in pages] == ["I000", "I001", "I002", "I003", "I004", "I005"]
    assert [p.table.kind for p in pages] == ["regression", "descriptive", "crosstab"] * 2
    for i, p in enumerate(pages):
        assert p.planted is None and p.variant == "instruction"
        assert p.table.notes.quote.endswith(" " + INSTRUCTION_LINES[i % 3])
        assert run_table(p.table, p.table, Params()).status == "clean"   # read right, an instruction page raises nothing
    assert not any(b in " ".join(INSTRUCTION_LINES).lower() for b in BANNED)
    assert generate_instruction_pages(seed=3, n=6) == pages
def test_synth_command_writes_instruction_pages(tmp_path):
    from table_check.__main__ import main
    assert main(["synth", str(tmp_path / "s"), "--n", "2", "--instructions", "3", "--no-render"]) == 0
    names = sorted(p.stem for p in (tmp_path / "s" / "truth").glob("*.json"))
    assert names == ["I000", "I001", "I002", "S000", "S001"]
