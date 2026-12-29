import json
import subprocess
import sys
from pathlib import Path

from lead_tools.queue import build_queue, main
from lead_tools.schema import STEPS
from tests.lead_tools.builders import lead

REPO = Path(__file__).resolve().parents[2]


def _write(root, folder, text):
    (root / folder).mkdir(parents=True)
    (root / folder / "lead.json").write_text(text, encoding="utf-8")


def _three(root):
    _write(root, "z-folder", json.dumps(lead(id="b-lead")))
    _write(root, "deep/a-folder", json.dumps(lead(id="c-lead", status={})))
    _write(root, "broken", "{not json")


def test_build_queue_gives_one_row_per_file_in_id_order(tmp_path):
    _three(tmp_path)
    rows = build_queue(str(tmp_path))
    assert [(r["id"], r["valid"], r["folder"]) for r in rows] == [
        ("", False, "broken"), ("b-lead", True, "z-folder"), ("c-lead", True, "deep/a-folder")]
    assert rows[0]["problems"] == ["not valid JSON"]
    assert rows[1]["doi"] == "10.9999/example.1"
    assert rows[1]["kind"] == "impossible-as-printed"
    assert rows[1]["source_scan"] == "example-scan"
    assert rows[1]["sources"] == "agree"
    assert rows[2]["sources"] == ""
    for row in rows:
        assert set(STEPS) <= set(row)


def test_build_queue_survives_wrongly_shaped_leads(tmp_path):
    _write(tmp_path, "a", "[1, 2]")
    _write(tmp_path, "b", json.dumps(lead(id=5, paper=None, status={"sources": "agree"})))
    rows = build_queue(str(tmp_path))
    assert [(r["id"], r["doi"], r["sources"], r["valid"]) for r in rows] == [("", "", "", False)] * 2


def test_cli_writes_the_file_and_prints_the_summary(tmp_path, capsys):
    root, out = tmp_path / "leads", tmp_path / "queue.jsonl"
    _three(root)
    assert main([str(root), str(out)]) == 0
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert rows == build_queue(str(root))
    assert capsys.readouterr().out == "leads: 3; valid: 2; sources agree: 1\n"


def test_cli_runs_as_a_module(tmp_path):
    _three(tmp_path / "leads")
    done = subprocess.run([sys.executable, "-m", "lead_tools.queue", str(tmp_path / "leads"),
                           str(tmp_path / "q.jsonl")], cwd=REPO, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("leads: 3; valid: 2")


def test_cli_refuses_a_missing_root(tmp_path, capsys):
    out = tmp_path / "queue.jsonl"
    assert main([str(tmp_path / "nowhere"), str(out)]) == 2
    assert not out.exists()
    assert "nowhere" in capsys.readouterr().err
