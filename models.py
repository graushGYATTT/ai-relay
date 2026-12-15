"""Prompts and model adapters for ai-relay. Each adapter takes (system, history) and returns text."""
from __future__ import annotations

import os

CLAUDE_MODEL = os.environ.get("RELAY_CLAUDE_MODEL", "claude-opus-5-5")
OPENAI_MODEL = os.environ.get("RELAY_OPENAI_MODEL", "gpt-5")

NO_FLUFF = (
    "Be direct. No greetings, no praise, no restating the task, no closing remarks. "
    "Only say what is done and what still needs to be done."
)

BOSS_PROMPT = (
    "You are the BOSS in a two-AI work loop. Your goal: {goal}\n"
    "Each turn, either give the WORKER exactly one clear, concrete next instruction, "
    "or, if the goal is fully met, reply with the single word DONE on the first line "
    "followed by the final result.\n"
    "When you review the worker's output, point out concrete problems only. " + NO_FLUFF
)

WORKER_PROMPT = (
    "You are the WORKER in a two-AI work loop. Do exactly what the BOSS asks and "
    "return only the work product. If an instruction is unclear, say what is missing "
    "in one line. " + NO_FLUFF
)


def claude_chat(system: str, history: list[dict]) -> str:
    import anthropic

    client = anthropic.Anthropic()  # ANTHROPIC_API_KEY or `ant auth login`
    resp = client.beta.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=16000,
        system=system,
        messages=history,
        output_config={"effort": "medium"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("Claude declined this request.")
    return "".join(b.text for b in resp.content if b.type == "text").strip()


def chatgpt_chat(system: str, history: list[dict]) -> str:
    from openai import OpenAI

    client = OpenAI()  # OPENAI_API_KEY
    resp = client.responses.create(model=OPENAI_MODEL, instructions=system, input=history)
    return resp.output_text.strip()


def mock_chat_factory(name: str):
    """Fake model so the loop can be tested offline."""
    state = {"n": 0}

    def chat(system: str, history: list[dict]) -> str:
        state["n"] += 1
        if system.startswith("You are the BOSS"):
            if state["n"] >= 3:
                return "DONE\nFinal result accepted."
            return f"Instruction {state['n']}: do the next step of the goal."
        return f"[{name} worker] completed: {history[-1]['content'][:60]}"

    return chat


ADAPTERS = {"claude": claude_chat, "chatgpt": chatgpt_chat}
