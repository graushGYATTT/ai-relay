#!/usr/bin/env python3
"""ai-relay build loop: Claude builds, ChatGPT reviews, repeat until done.

You describe the finished project once (the "target"). Then, with no input
from you:

  1. Claude builds the project (or revises it) and writes the files.
  2. ChatGPT waits for Claude, then looks at every file, compares it with the
     target and either says DONE or writes revision instructions for Claude.
  3. Claude gets those instructions and revises. Back to step 2.

By default it drives the Claude Code and Codex programs signed in with your
Claude and ChatGPT plans, so it costs nothing extra (see cli_agents.py).
--mode api uses pay-as-you-go API keys instead.

It stops when ChatGPT says DONE, or when a safety limit is hit (rounds, money
in API mode, or waiting too long for a plan's usage limit to reset). Every
round is logged in runs/.

Usage:
    python build.py --target my-target.md --out my-game
    python build.py --target "A browser snake game in one HTML file" --out snake
    python build.py --mode api --target my-target.md --out my-game        # pay-as-you-go API keys
    python build.py --target examples/target-example.md --out demo --mock   # free test, no keys
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pathlib
import shutil
import sys

HERE = pathlib.Path(__file__).resolve().parent

# Price per 1M tokens (input, output) in US dollars. Used for the spending cap.
# Override with RELAY_BUILDER_PRICE / RELAY_REVIEWER_PRICE, e.g. "4,20".
PRICES = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-fable-5-2": (8.00, 40.00),
    "gpt-6.3-astra": (8.00, 40.00),
    "gpt-6.2-sol": (2.00, 10.00),
    "gpt-6.1-terra": (1.00, 5.00),
    "gpt-6-luna": (0.10, 0.50),
}
UNKNOWN_PRICE = (10.00, 50.00)  # cautious guess for models not in the table

# Files the reviewer and builder never need to see.
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build"}
MAX_FILE_BYTES = 200_000
MAX_PROJECT_BYTES = 1_500_000

BUILDER_PROMPT = """You are the BUILDER. You build a software project so that it matches the TARGET
description exactly. A separate REVIEWER checks your work every round and sends you
revision instructions. Follow them.

How to write files: put each file you create or change in a block like this, with the
COMPLETE file content (never a partial file or a diff):

=== FILE: relative/path/to/file.ext ===
...full file content...
=== END FILE ===

To delete a file, write a single line:  === DELETE: relative/path/to/file.ext ===
Files you don't mention stay as they are. Use only relative paths inside the project.
Keep the project small enough to run without extra setup where the target allows it.

After the file blocks, write a short NOTES section: what you changed this round and
anything the reviewer should know. Be direct, no greetings or filler."""

REVIEWER_PROMPT = """You are the REVIEWER and the boss of this project. A builder AI (Claude) writes the
code; you never write code yourself. Each round you get the TARGET description of the
finished project and every current file. Compare them carefully.

- If the project fully meets the target and has no real bugs, set status to DONE.
- Otherwise set status to REVISE and write clear, numbered, concrete instructions for the
  builder: what is missing, what is wrong (name the file), and what to change. Put the
  most important fixes first. Don't ask for things the target doesn't need.

summary: two or three plain sentences on how close the project is to the target.
Be direct, no praise or filler."""


# ---------- small helpers ----------

def load_dotenv(path: pathlib.Path) -> None:
    """Read KEY=value lines from .env so non-technical users can avoid `export`."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value


def price_for(model: str, env_var: str) -> tuple[float, float]:
    raw = os.environ.get(env_var)
    if raw:
        a, b = raw.split(",")
        return float(a), float(b)
    return PRICES.get(model, UNKNOWN_PRICE)


def cost_of(usage: dict, price: tuple[float, float]) -> float:
    return usage["input"] / 1e6 * price[0] + usage["output"] / 1e6 * price[1]


def safe_path(root: pathlib.Path, rel: str) -> pathlib.Path | None:
    """Resolve rel inside root, or None if it tries to escape the project folder."""
    rel = rel.strip().strip("`").strip()
    if not rel or rel.startswith(("/", "\\")) or ":" in rel:
        return None
    p = (root / rel).resolve()
    try:
        p.relative_to(root.resolve())
    except ValueError:
        return None
    return p


def read_project(root: pathlib.Path) -> tuple[str, list[str]]:
    """All text files in the project as one big string, plus a list of skipped files."""
    parts, skipped, total = [], [], 0
    if not root.exists():
        return "(the project folder is empty: nothing built yet)", skipped
    for p in sorted(root.rglob("*")):
        if not p.is_file() or any(d in SKIP_DIRS for d in p.relative_to(root).parts):
            continue
        rel = p.relative_to(root).as_posix()
        data = p.read_bytes()
        if len(data) > MAX_FILE_BYTES or b"\x00" in data[:4096]:
            skipped.append(rel + " (binary or too large)")
            continue
        if total + len(data) > MAX_PROJECT_BYTES:
            skipped.append(rel + " (project too large to show in full)")
            continue
        total += len(data)
        parts.append(f"=== FILE: {rel} ===\n{data.decode('utf-8', errors='replace')}\n=== END FILE ===")
    if not parts:
        return "(the project folder is empty: nothing built yet)", skipped
    return "\n\n".join(parts), skipped


def apply_builder_output(root: pathlib.Path, text: str) -> tuple[list[str], list[str], list[str]]:
    """Write the FILE blocks and apply DELETE lines. Returns (written, deleted, rejected)."""
    written, deleted, rejected = [], [], []
    lines = text.splitlines(keepends=True)
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if line.startswith("=== DELETE:") and line.endswith("==="):
            rel = line[len("=== DELETE:"):-3].strip()
            p = safe_path(root, rel)
            if p is None:
                rejected.append(rel)
            elif p.is_file():
                p.unlink()
                deleted.append(rel)
            i += 1
            continue
        if line.startswith("=== FILE:") and line.endswith("==="):
            rel = line[len("=== FILE:"):-3].strip()
            body, j, closed = [], i + 1, False
            while j < len(lines):
                if lines[j].strip() == "=== END FILE ===":
                    closed = True
                    break
                body.append(lines[j])
                j += 1
            if not closed:  # reply was cut off mid-file: don't write half a file
                rejected.append(rel + " (cut off)")
                break
            p = safe_path(root, rel)
            if p is None:
                rejected.append(rel)
            else:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("".join(body), encoding="utf-8")
                written.append(rel)
            i = j + 1
            continue
        i += 1
    return written, deleted, rejected


def parse_review(raw: str) -> dict:
    try:
        start, end = raw.index("{"), raw.rindex("}") + 1
        review = json.loads(raw[start:end])
        status = str(review.get("status", "")).upper()
        return {
            "status": "DONE" if status == "DONE" else "REVISE",
            "summary": str(review.get("summary", "")),
            "instructions": str(review.get("instructions", "")),
        }
    except ValueError:
        # Not JSON: treat the whole reply as instructions, never as DONE.
        return {"status": "REVISE", "summary": "", "instructions": raw}


# ---------- fake models for --mock ----------

def mock_builder():
    n = {"round": 0}

    def build(system: str, user: str):
        n["round"] += 1
        text = (
            f"=== FILE: index.html ===\n<!doctype html>\n<title>Demo</title>\n"
            f"<h1>Mock build, round {n['round']}</h1>\n=== END FILE ===\n\nNOTES: mock round {n['round']}."
        )
        return text, {"model": "mock", "input": 1000, "output": 500, "cut_off": False}

    return build


def mock_reviewer():
    n = {"round": 0}

    def review(system: str, user: str):
        n["round"] += 1
        status = "DONE" if n["round"] >= 3 else "REVISE"
        raw = json.dumps({"status": status, "summary": f"Mock review {n['round']}.",
                          "instructions": "1. Add the missing features from the target."})
        return raw, {"model": "mock", "input": 1000, "output": 200}

    return review


# ---------- the loop ----------

CLI_BUILDER_PROMPT = """You are the BUILDER in an automated loop. You work alone: nobody will answer
questions, so make sensible choices and keep going. Build the project in the current
folder so it matches the TARGET below exactly. Create, edit and delete files here
directly. A separate REVIEWER (ChatGPT) checks your work after every round and sends
revision instructions. Follow them.

Keep the project small enough to run without extra setup where the target allows it.
When you finish, reply with a short NOTES section: what you changed this round and
anything the reviewer should know. Be direct, no greetings or filler."""


def file_hashes(root: pathlib.Path) -> dict[str, int]:
    out = {}
    if root.exists():
        for p in root.rglob("*"):
            if p.is_file() and not any(d in SKIP_DIRS for d in p.relative_to(root).parts):
                out[p.relative_to(root).as_posix()] = hash(p.read_bytes())
    return out


def call_with_limit_waits(fn, deadline: dt.datetime):
    """Run fn(); if a subscription limit is hit, wait for the reset and try again."""
    from cli_agents import UsageLimitError, wait_for_reset

    while True:
        try:
            return fn()
        except UsageLimitError as e:
            if not wait_for_reset(e, deadline):
                raise


def run(target: str, out: pathlib.Path, max_rounds: int, max_dollars: float, mode: str,
        logs: pathlib.Path, max_wait_hours: float = 6.0) -> int:
    out.mkdir(parents=True, exist_ok=True)
    if out.resolve() in (logs.resolve(), *logs.resolve().parents) or out.resolve() == HERE:
        raise RuntimeError("--out must be its own folder, not this tool's folder or the logs folder.")

    paid = mode != "subscription"  # mock pretends to be the paid API
    if mode == "mock":
        build_fn, review_fn = mock_builder(), mock_reviewer()
        b_price = r_price = (1.0, 1.0)
        b_name = r_name = "mock"
    elif mode == "api":
        from models import BUILDER_MODEL, REVIEWER_MODEL, chatgpt_review, claude_build
        build_fn, review_fn = claude_build, chatgpt_review
        b_price = price_for(BUILDER_MODEL, "RELAY_BUILDER_PRICE")
        r_price = price_for(REVIEWER_MODEL, "RELAY_REVIEWER_PRICE")
        b_name, r_name = f"API, {BUILDER_MODEL}", f"API, {REVIEWER_MODEL}"
    else:  # subscription
        from cli_agents import claude_code_build, codex_review, find_program
        from models import REVIEW_SCHEMA
        find_program("claude"), find_program("codex")  # fail early with a clear message
        if os.environ.get("CLAUDECODE"):
            print("Warning: this looks like it was started from inside Claude Code. Claude may not be able\n"
                  "to save files from here. If rounds show 'changed 0 file(s)', run it from a plain\n"
                  "terminal window instead.\n", flush=True)
        build_fn = lambda prompt: claude_code_build(prompt, str(out.resolve()))  # noqa: E731
        review_fn = lambda system, user: codex_review(f"{system}\n\n{user}", str(out.resolve()), REVIEW_SCHEMA)  # noqa: E731
        b_price = r_price = (0.0, 0.0)
        b_name, r_name = "Claude Code, your subscription", "Codex, your subscription"

    run_dir = logs / f"{out.name}-{dt.datetime.now():%Y%m%d-%H%M%S}"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "target.md").write_text(target, encoding="utf-8")
    wait_deadline = dt.datetime.now() + dt.timedelta(hours=max_wait_hours)

    spent = 0.0
    limits = f"{max_rounds} rounds" + (f", ${max_dollars:.2f}" if paid else "")
    summary = [
        f"# Build run: {out.name}\n",
        f"- Builder: Claude ({b_name})\n- Reviewer: ChatGPT ({r_name})\n",
        f"- Project folder: {out}\n- Limits: {limits}\n\n",
        "| Round | Reviewer verdict | Files changed | Round cost | Total spent |\n|---|---|---|---|---|\n",
    ]
    feedback = None  # reviewer's last instructions
    outcome = f"Stopped: reached the limit of {max_rounds} rounds without DONE."

    def save_summary():
        (run_dir / "summary.md").write_text("".join(summary) + f"\n**Result:** {outcome}\n", encoding="utf-8")

    print(f"Builder: Claude ({b_name})   Reviewer: ChatGPT ({r_name})")
    print(f"Project folder: {out}\nLogs: {run_dir}\n")

    try:
        for rnd in range(1, max_rounds + 1):
            tag = f"round-{rnd:02d}"

            # 1) Claude builds or revises.
            if paid and spent >= max_dollars:
                outcome = f"Stopped: spending cap of ${max_dollars:.2f} reached (spent ${spent:.2f})."
                break
            before = file_hashes(out)
            if feedback is not None:
                ask = ("The REVIEWER checked the current files and asks for these revisions. "
                       "Make all of them, then add anything else the TARGET still needs.\n\n" + feedback)
            elif before:
                ask = "Some files already exist from an earlier run. Continue from them so the project meets the TARGET."
            else:
                ask = "This is round 1. Build the project from scratch so it meets the TARGET."
            print(f"--- Round {rnd}: Claude is building... ---", flush=True)
            if mode == "subscription":
                prompt = f"{CLI_BUILDER_PROMPT}\n\nTARGET (what the finished project must be):\n{target}\n\n{ask}"
                b_text, b_usage = call_with_limit_waits(lambda: build_fn(prompt), wait_deadline)
                rejected = []
            else:
                files, skipped = read_project(out)
                user = f"TARGET (what the finished project must be):\n{target}\n\nCURRENT FILES:\n{files}\n\n{ask}"
                if skipped:
                    user += "\n\n(Not shown, left untouched: " + ", ".join(skipped) + ")"
                b_text, b_usage = build_fn(BUILDER_PROMPT, user)
                _, _, rejected = apply_builder_output(out, b_text)
            after = file_hashes(out)
            changed = sum(1 for k in set(before) | set(after) if before.get(k) != after.get(k))
            b_cost = cost_of(b_usage, b_price)
            spent += b_cost
            (run_dir / f"{tag}-1-claude.md").write_text(b_text, encoding="utf-8")
            print(f"Claude changed {changed} file(s)." + (f" Cost ${b_cost:.3f}" if paid else ""))
            if rejected:
                print(f"  Skipped: {', '.join(rejected)}")
            if b_usage.get("cut_off"):
                print("  Claude's reply was cut off (too long). The reviewer will see what was saved.")
            shutil.copytree(out, run_dir / "snapshots" / tag, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns(*SKIP_DIRS))

            # 2) ChatGPT reviews what Claude made.
            if paid and spent >= max_dollars:
                summary.append(f"| {rnd} | (not reviewed) | {changed} | ${b_cost:.3f} | ${spent:.2f} |\n")
                outcome = f"Stopped: spending cap of ${max_dollars:.2f} reached before review (spent ${spent:.2f})."
                break
            files, _ = read_project(out)
            review_user = f"TARGET (what the finished project must be):\n{target}\n\nCURRENT FILES (round {rnd}):\n{files}"
            if feedback:
                review_user += f"\n\nYour instructions last round were:\n{feedback}\n\nCheck that they were done."
            notes = b_text.split("NOTES", 1)[-1][:3000] if "NOTES" in b_text else b_text[-3000:]
            review_user += f"\n\nBuilder's notes:\n{notes or '(none)'}"
            print(f"--- Round {rnd}: ChatGPT is reviewing... ---", flush=True)
            if mode == "subscription":
                r_raw, r_usage = call_with_limit_waits(lambda: review_fn(REVIEWER_PROMPT, review_user), wait_deadline)
            else:
                r_raw, r_usage = review_fn(REVIEWER_PROMPT, review_user)
            review = parse_review(r_raw)
            r_cost = cost_of(r_usage, r_price)
            spent += r_cost
            (run_dir / f"{tag}-2-chatgpt.md").write_text(
                f"**Verdict:** {review['status']}\n\n**Summary:** {review['summary']}\n\n"
                f"**Instructions for Claude:**\n\n{review['instructions']}\n", encoding="utf-8")
            print(f"ChatGPT says: {review['status']}. {review['summary']}")
            cost_cells = f"${b_cost + r_cost:.3f} | ${spent:.2f}" if paid else "included in plan | included in plan"
            summary.append(f"| {rnd} | {review['status']} | {changed} | {cost_cells} |\n")
            save_summary()

            if review["status"] == "DONE":
                outcome = f"DONE: ChatGPT approved the project after {rnd} round(s)." + (f" Total spent ${spent:.2f}." if paid else "")
                break
            feedback = review["instructions"]
            (run_dir / "last-instructions.md").write_text(feedback, encoding="utf-8")
            print()
    except Exception as e:
        outcome = f"Stopped by an error: {e}"
        save_summary()
        raise

    save_summary()
    print(f"\n{outcome}\nProject: {out}\nRound-by-round log: {run_dir / 'summary.md'}")
    return 0 if outcome.startswith("DONE") else 2


def main() -> int:
    load_dotenv(HERE / ".env")
    p = argparse.ArgumentParser(description="Claude builds, ChatGPT reviews, repeat until ChatGPT says DONE.")
    p.add_argument("--target", required=True,
                   help="What the finished project should be: a path to a text/markdown file, or the description itself.")
    p.add_argument("--out", required=True, help="Folder where the project is built (created if missing).")
    p.add_argument("--mode", choices=["subscription", "api", "mock"], default="subscription",
                   help="subscription (default): use the Claude Code and Codex programs with your plans, no extra cost. "
                        "api: pay-as-you-go API keys. mock: fake AIs for a free test.")
    p.add_argument("--mock", action="store_true", help="Same as --mode mock.")
    p.add_argument("--max-rounds", type=int, default=8, help="Stop after this many rounds (default: 8).")
    p.add_argument("--max-dollars", type=float, default=5.0,
                   help="API mode only: stop once this much has been spent, in US$ (default: 5).")
    p.add_argument("--max-wait-hours", type=float, default=6.0,
                   help="Subscription mode: how long to keep waiting for usage limits to reset (default: 6).")
    p.add_argument("--logs", default="runs", help="Folder for round-by-round logs (default: runs).")
    a = p.parse_args()
    mode = "mock" if a.mock else a.mode

    tpath = pathlib.Path(a.target)
    target = tpath.read_text(encoding="utf-8") if tpath.is_file() else a.target
    if not target.strip():
        print("Error: the target description is empty.", file=sys.stderr)
        return 1
    if mode == "api" and not os.environ.get("OPENAI_API_KEY"):
        print("Error: missing OPENAI_API_KEY. Put it in a .env file (see .env.example).", file=sys.stderr)
        return 1
    try:
        return run(target, pathlib.Path(a.out), a.max_rounds, a.max_dollars, mode, pathlib.Path(a.logs), a.max_wait_hours)
    except KeyboardInterrupt:
        print("\nStopped by you. Files and logs so far are kept; run the same command to continue.")
        return 130
    except Exception as e:  # keep the CLI friendly
        print(f"Error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
