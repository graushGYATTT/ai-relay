#!/usr/bin/env python3
"""ai-relay: a boss/worker loop between Claude and ChatGPT.

One model is the BOSS: it breaks the goal into steps, gives one instruction
at a time and reviews the result. The other is the WORKER: it does exactly
what it's told. Both are told to skip filler, so the loop stays short and
cheap. The loop ends when the boss says DONE or the round limit is hit.

Usage:
    python relay.py "Write a Python function that checks if a string is a palindrome"
    python relay.py --boss chatgpt --rounds 8 "Plan a 3-day study schedule for algebra"
    python relay.py --mock "anything"     # no API keys needed, for testing the loop
"""
from __future__ import annotations

import argparse
import datetime as dt
import pathlib
import sys

from models import ADAPTERS, BOSS_PROMPT, WORKER_PROMPT, mock_chat_factory


# ---------- the loop ----------

def run(goal: str, boss: str, worker: str, rounds: int, mock: bool, log_dir: pathlib.Path) -> str:
    boss_chat = mock_chat_factory(boss) if mock else ADAPTERS[boss]
    worker_chat = mock_chat_factory(worker) if mock else ADAPTERS[worker]
    boss_system = BOSS_PROMPT.format(goal=goal)

    # Each model keeps its own view of the conversation: its turns are "assistant".
    boss_hist: list[dict] = [{"role": "user", "content": f"Goal: {goal}\nGive the first instruction."}]
    worker_hist: list[dict] = []
    log = [f"# ai-relay run\n\n- Goal: {goal}\n- Boss: {boss}\n- Worker: {worker}\n"]

    for i in range(1, rounds + 1):
        instruction = boss_chat(boss_system, boss_hist)
        boss_hist.append({"role": "assistant", "content": instruction})
        log.append(f"\n## Round {i}\n\n**Boss ({boss}):**\n\n{instruction}\n")
        print(f"\n--- Round {i} | BOSS ({boss}) ---\n{instruction}")

        if instruction.splitlines()[0].strip().upper().startswith("DONE"):
            print("\nBoss marked the goal DONE.")
            break

        worker_hist.append({"role": "user", "content": instruction})
        output = worker_chat(WORKER_PROMPT, worker_hist)
        worker_hist.append({"role": "assistant", "content": output})
        log.append(f"\n**Worker ({worker}):**\n\n{output}\n")
        print(f"\n--- Round {i} | WORKER ({worker}) ---\n{output}")

        boss_hist.append({"role": "user", "content": f"Worker output:\n{output}\n\nReview it and give the next instruction, or DONE."})
    else:
        print(f"\nStopped after {rounds} rounds without DONE.")

    log_dir.mkdir(exist_ok=True)
    path = log_dir / f"run-{dt.datetime.now():%Y%m%d-%H%M%S}.md"
    path.write_text("".join(log))
    print(f"\nTranscript saved to {path}")
    return str(path)


def main() -> int:
    from build import HERE, load_dotenv

    load_dotenv(HERE / ".env")
    p = argparse.ArgumentParser(description="Boss/worker loop between Claude and ChatGPT.")
    p.add_argument("goal", help="What you want the two AIs to get done.")
    p.add_argument("--boss", choices=ADAPTERS, default="claude", help="Which AI gives instructions (default: claude).")
    p.add_argument("--rounds", type=int, default=6, help="Max boss/worker rounds (default: 6).")
    p.add_argument("--mock", action="store_true", help="Use fake models, no API keys needed.")
    p.add_argument("--logs", default="runs", help="Folder for transcripts (default: runs).")
    a = p.parse_args()
    worker = "chatgpt" if a.boss == "claude" else "claude"
    try:
        run(a.goal, a.boss, worker, a.rounds, a.mock, pathlib.Path(a.logs))
    except Exception as e:  # keep the CLI friendly
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
