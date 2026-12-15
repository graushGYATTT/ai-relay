"""Subscription mode with fake `claude` and `codex` programs: no sign-in, no network."""
import datetime as dt
import json
import os
import pathlib
import stat
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import build  # noqa: E402
import cli_agents  # noqa: E402

pytestmark = pytest.mark.skipif(os.name == "nt", reason="fake programs are shell scripts")

FAKE_CLAUDE = r"""#!/usr/bin/env python3
import json, os, sys
prompt = sys.stdin.read()
flag = os.environ.get("FAKE_LIMIT_FILE")
if flag and os.path.exists(flag):
    os.remove(flag)
    print(json.dumps({"type": "result", "is_error": True, "api_error_status": 429,
                      "result": "Claude AI usage limit reached|1"}))
    sys.exit(1)
assert "--permission-mode" in sys.argv and "acceptEdits" in sys.argv
n = len([f for f in os.listdir(".") if f.startswith("v")]) + 1
open(f"v{n}.txt", "w").write(prompt[-200:])
open("index.html", "w").write(f"<h1>version {n}</h1>")
print(json.dumps({"type": "result", "is_error": False, "result": f"NOTES: made version {n}",
                  "total_cost_usd": 0.5}))
"""

FAKE_CODEX = r"""#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
assert args[0] == "exec" and "read-only" in args and args[-1] == "-"
prompt = sys.stdin.read()
out = args[args.index("--output-last-message") + 1]
json.load(open(args[args.index("--output-schema") + 1]))
done = "version 2" in prompt
json.dump({"status": "DONE" if done else "REVISE", "summary": "checked",
           "instructions": "" if done else "1. Make version 2."}, open(out, "w"))
"""


@pytest.fixture
def fake_bin(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, body in (("claude", FAKE_CLAUDE), ("codex", FAKE_CODEX)):
        p = bindir / name
        p.write_text(body.replace("#!/usr/bin/env python3", "#!" + sys.executable))
        p.chmod(p.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ["PATH"])
    monkeypatch.setattr(cli_agents.time, "sleep", lambda s: None)  # don't really wait
    return tmp_path


def test_subscription_loop_runs_to_done(fake_bin):
    code = build.run("a page", fake_bin / "proj", 5, 5, "subscription", fake_bin / "logs")
    assert code == 0
    assert (fake_bin / "proj" / "index.html").read_text() == "<h1>version 2</h1>"
    summary = next((fake_bin / "logs").glob("*/summary.md")).read_text()
    assert "DONE" in summary and "included in plan" in summary
    # Round 2's prompt carried the reviewer's instructions.
    assert "Make version 2" in (fake_bin / "proj" / "v2.txt").read_text()


def test_usage_limit_waits_then_continues(fake_bin, monkeypatch):
    flag = fake_bin / "limit"
    flag.write_text("x")
    monkeypatch.setenv("FAKE_LIMIT_FILE", str(flag))
    assert build.run("a page", fake_bin / "proj", 5, 5, "subscription", fake_bin / "logs") == 0
    assert not flag.exists()  # the limit was hit once, waited, then retried


def test_usage_limit_past_deadline_stops(fake_bin, monkeypatch):
    flag = fake_bin / "limit"
    flag.write_text("x")
    monkeypatch.setenv("FAKE_LIMIT_FILE", str(flag))
    with pytest.raises(cli_agents.UsageLimitError):
        build.run("a page", fake_bin / "proj", 5, 5, "subscription", fake_bin / "logs", max_wait_hours=0)


def test_missing_program_message(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(RuntimeError, match="codex login"):
        cli_agents.find_program("codex")


def test_reset_time_parsing():
    assert cli_agents._resume_time("limit reached|1900000000") == dt.datetime.fromtimestamp(1900000000)
    soon = cli_agents._resume_time("Please try again in 30 minutes")
    assert dt.timedelta(minutes=29) < soon - dt.datetime.now() <= dt.timedelta(minutes=30)
    t = cli_agents._resume_time("You've hit your usage limit. Try again at 3:05 PM.")
    assert (t.hour, t.minute) == (15, 5)
    assert cli_agents._resume_time("no time here") is None


def test_warns_when_started_inside_claude_code(fake_bin, monkeypatch, capsys):
    monkeypatch.setenv("CLAUDECODE", "1")
    build.run("a page", fake_bin / "proj", 5, 5, "subscription", fake_bin / "logs")
    assert "plain" in capsys.readouterr().out
