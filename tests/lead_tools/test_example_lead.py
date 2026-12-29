"""The example lead in examples/ is valid and stands on the example paper."""
import json
import shutil
from pathlib import Path

from lead_tools.schema import validate_lead
from lead_tools.steps import main

ROOT = Path(__file__).resolve().parents[2]


def test_the_example_lead_runs_through_the_code_steps(tmp_path, capsys):
    lead = tmp_path / "lead.json"
    shutil.copy(ROOT / "examples" / "lead.json", lead)
    assert validate_lead(json.loads(lead.read_text(encoding="utf-8"))) == []
    assert main([str(lead), "--xml", str(ROOT / "examples" / "paper-with-errors.xml")]) == 0
    out = capsys.readouterr().out
    assert "recompute: stands: 1 of 1 claims" in out and "main_claim: linked" in out
    done = json.loads(lead.read_text(encoding="utf-8"))
    assert done["claim_results"][0]["innocent"] == "clean"
