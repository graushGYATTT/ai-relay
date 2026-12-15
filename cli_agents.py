"""Subscription mode: drive the Claude Code and Codex programs on your computer.

Both programs sign in with your normal subscriptions (Claude Pro/Max and
ChatGPT Plus/Pro), so the loop uses your plan's usage limits instead of paid
API credit. When a plan's limit is hit, we wait for it to reset and carry on.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import tempfile
import time

CLAUDE_CLI_MODEL = os.environ.get("RELAY_CLAUDE_CLI_MODEL", "")  # empty = Claude Code's default
CODEX_CLI_MODEL = os.environ.get("RELAY_CODEX_CLI_MODEL", "")    # empty = Codex's default
CALL_TIMEOUT_S = int(os.environ.get("RELAY_CALL_TIMEOUT_MIN", "60")) * 60

LIMIT_RE = re.compile(
    r"usage limit|hit your limit|limit reached|rate limit|rate_limit|too many requests|"
    r"quota|try again (at|in|later)|resets? (at|in)|\b429\b",
    re.IGNORECASE,
)


class UsageLimitError(RuntimeError):
    """The subscription's usage limit was hit. resume_at is a guess at when it resets (or None)."""

    def __init__(self, who: str, message: str, resume_at: dt.datetime | None = None):
        super().__init__(f"{who} hit its usage limit: {message.strip()[:300]}")
        self.who, self.resume_at = who, resume_at


def find_program(name: str) -> str:
    path = shutil.which(name)
    if not path:
        hint = {
            "claude": "Install Claude Code (https://code.claude.com), then run `claude` once to sign in.",
            "codex": "Install Codex: `npm install -g @openai/codex`, then run `codex login` to sign in.",
        }[name]
        raise RuntimeError(f"Can't find the `{name}` program. {hint}")
    return path


def _resume_time(text: str) -> dt.datetime | None:
    """Pull a reset time out of a limit message, if it has one we can read."""
    m = re.search(r"\|(\d{10})\b", text)  # Claude Code's "limit reached|<unix time>" form
    if m:
        return dt.datetime.fromtimestamp(int(m.group(1)))
    m = re.search(r"in (\d+)\s*(second|minute|hour)s?", text, re.IGNORECASE)
    if m:
        unit = {"second": 1, "minute": 60, "hour": 3600}[m.group(2).lower()]
        return dt.datetime.now() + dt.timedelta(seconds=int(m.group(1)) * unit)
    m = re.search(r"(\d{1,2}):(\d{2})\s*([ap]\.?m\.?)?", text, re.IGNORECASE)
    if m and re.search(r"(try again|reset)", text, re.IGNORECASE):
        h, mi = int(m.group(1)), int(m.group(2))
        if m.group(3):
            h = h % 12 + (12 if m.group(3).lower().startswith("p") else 0)
        if h < 24 and mi < 60:
            t = dt.datetime.now().replace(hour=h, minute=mi, second=0, microsecond=0)
            return t if t > dt.datetime.now() else t + dt.timedelta(days=1)
    return None


def claude_code_build(prompt: str, project_dir: str) -> tuple[str, dict]:
    """Run Claude Code inside the project folder; it edits the files itself."""
    cmd = [
        find_program("claude"), "-p",
        "--output-format", "json",
        "--permission-mode", "acceptEdits",   # may create and edit files in the project folder
        "--permission-prompts", "none",       # nobody is there to click "allow": deny anything else
        "--no-session-persistence",
    ]
    if CLAUDE_CLI_MODEL:
        cmd += ["--model", CLAUDE_CLI_MODEL]
    env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}  # run as its own session, not nested
    proc = subprocess.run(cmd, input=prompt, cwd=project_dir, capture_output=True, env=env,
                          text=True, encoding="utf-8", errors="replace", timeout=CALL_TIMEOUT_S)
    out = proc.stdout.strip()
    try:
        data = json.loads(out[out.index("{"):]) if "{" in out else {}
    except ValueError:
        data = {}
    result = str(data.get("result", "")) or out or proc.stderr
    if data.get("is_error") or proc.returncode != 0:
        text = f"{result}\n" + "\n".join(proc.stderr.strip().splitlines()[-15:])
        if data.get("api_error_status") == 429 or LIMIT_RE.search(text):
            raise UsageLimitError("Claude", result or proc.stderr, _resume_time(text))
        raise RuntimeError(f"Claude Code failed: {text.strip()[:500]}")
    usage = {"model": data.get("model", "claude-code"), "input": 0, "output": 0,
             "cost_estimate": float(data.get("total_cost_usd") or 0)}
    return result, usage


def codex_review(prompt: str, project_dir: str, schema: dict) -> tuple[str, dict]:
    """Run Codex read-only on the project folder and get its JSON verdict back."""
    with tempfile.TemporaryDirectory() as tmp:
        schema_path = os.path.join(tmp, "schema.json")
        last_path = os.path.join(tmp, "last.txt")
        with open(schema_path, "w", encoding="utf-8") as f:
            json.dump(schema, f)
        cmd = [
            find_program("codex"), "exec",
            "--sandbox", "read-only",         # the reviewer may look, never change
            "--skip-git-repo-check",
            "--ephemeral",
            "--color", "never",
            "--cd", project_dir,
            "--output-schema", schema_path,
            "--output-last-message", last_path,
        ]
        if CODEX_CLI_MODEL:
            cmd += ["--model", CODEX_CLI_MODEL]
        cmd.append("-")  # read the prompt from stdin (no length or quoting problems)
        proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=CALL_TIMEOUT_S)
        last = ""
        if os.path.exists(last_path):
            with open(last_path, encoding="utf-8", errors="replace") as f:
                last = f.read().strip()
    if proc.returncode != 0 or not last:
        # Only the end of the log: earlier lines can echo our own prompt back.
        text = "\n".join(f"{proc.stderr}\n{proc.stdout}".strip().splitlines()[-15:])
        if LIMIT_RE.search(text):
            raise UsageLimitError("ChatGPT (Codex)", "\n".join(text.splitlines()[-5:]), _resume_time(text))
        raise RuntimeError(f"Codex failed: {text.strip()[-500:]}")
    return last, {"model": "codex", "input": 0, "output": 0, "cost_estimate": 0.0}


def wait_for_reset(err: UsageLimitError, deadline: dt.datetime, check_every_min: int = 15) -> bool:
    """Sleep until the limit should have reset. False if that is past the deadline."""
    now = dt.datetime.now()
    wake = err.resume_at + dt.timedelta(minutes=2) if err.resume_at else now + dt.timedelta(minutes=check_every_min)
    wake = max(wake, now + dt.timedelta(minutes=1))  # never retry in a tight loop
    if wake > deadline:
        return False
    print(f"\n{err}\nPausing until about {wake:%H:%M}, then trying again. Press Ctrl+C to stop "
          "(your files are kept; run the same command later to continue).", flush=True)
    time.sleep(max(0.0, (wake - now).total_seconds()))
    return True
