"""Offline tests for build.py: no API keys, no network.  Run: python -m pytest tests"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import build  # noqa: E402


def test_writes_files_and_deletes(tmp_path):
    (tmp_path / "old.txt").write_text("x")
    text = (
        "=== FILE: index.html ===\n<h1>hi</h1>\n=== END FILE ===\n"
        "=== FILE: js/game.js ===\nlet a = 1;\n=== END FILE ===\n"
        "=== DELETE: old.txt ===\nNOTES: done"
    )
    written, deleted, rejected = build.apply_builder_output(tmp_path, text)
    assert written == ["index.html", "js/game.js"] and deleted == ["old.txt"] and not rejected
    assert (tmp_path / "js/game.js").read_text() == "let a = 1;\n"
    assert not (tmp_path / "old.txt").exists()


def test_blocks_paths_outside_project(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    text = ("=== FILE: ../evil.txt ===\nx\n=== END FILE ===\n"
            "=== FILE: /etc/x ===\nx\n=== END FILE ===\n"
            "=== DELETE: ../../important ===\n")
    written, deleted, rejected = build.apply_builder_output(proj, text)
    assert not written and not deleted and len(rejected) == 3
    assert not (tmp_path / "evil.txt").exists()


def test_cut_off_file_is_not_written(tmp_path):
    text = "=== FILE: a.txt ===\nfull\n=== END FILE ===\n=== FILE: b.txt ===\nhalf of"
    written, _, rejected = build.apply_builder_output(tmp_path, text)
    assert written == ["a.txt"] and rejected == ["b.txt (cut off)"]
    assert not (tmp_path / "b.txt").exists()


def test_review_parsing():
    ok = build.parse_review(json.dumps({"status": "done", "summary": "s", "instructions": ""}))
    assert ok["status"] == "DONE"
    assert build.parse_review("not json, please fix the score")["status"] == "REVISE"


def test_spending_cap_stops_loop(tmp_path):
    # Mock rounds cost $0.003 each; a $0.004 cap must stop before round 2 finishes.
    code = build.run("target", tmp_path / "p", 8, 0.004, "mock", tmp_path / "logs")
    assert code == 2
    summary = next((tmp_path / "logs").glob("*/summary.md")).read_text()
    assert "spending cap" in summary


def test_mock_loop_finishes(tmp_path):
    assert build.run("target", tmp_path / "p", 8, 5, "mock", tmp_path / "logs") == 0
    assert (tmp_path / "p" / "index.html").exists()
