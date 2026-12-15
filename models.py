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


# ---------- build/review loop (build.py) ----------
# These return usage too, so build.py can keep a running cost total.

BUILDER_MODEL = os.environ.get("RELAY_BUILDER_MODEL", CLAUDE_MODEL)
REVIEWER_MODEL = os.environ.get("RELAY_REVIEWER_MODEL", "gpt-6.2-sol")

REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["DONE", "REVISE"]},
        "summary": {"type": "string"},
        "instructions": {"type": "string"},
    },
    "required": ["status", "summary", "instructions"],
    "additionalProperties": False,
}


def claude_build(system: str, user: str) -> tuple[str, dict]:
    """One builder turn. Streams because the reply can hold whole files."""
    import anthropic

    client = anthropic.Anthropic()  # ANTHROPIC_API_KEY or `ant auth login`
    with client.beta.messages.stream(
        model=BUILDER_MODEL,
        max_tokens=64000,
        system=system,
        messages=[{"role": "user", "content": user}],
        output_config={"effort": "high"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    ) as stream:
        resp = stream.get_final_message()
    if resp.stop_reason == "refusal":
        raise RuntimeError("Claude declined this request.")
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    usage = {
        "model": BUILDER_MODEL,
        "input": resp.usage.input_tokens,
        "output": resp.usage.output_tokens,
        "cut_off": resp.stop_reason == "max_tokens",
    }
    return text, usage


def chatgpt_review(system: str, user: str) -> tuple[str, dict]:
    """One reviewer turn. Returns raw JSON text (status/summary/instructions)."""
    from openai import OpenAI

    client = OpenAI()  # OPENAI_API_KEY
    resp = client.responses.create(
        model=REVIEWER_MODEL,
        instructions=system,
        input=user,
        text={"format": {"type": "json_schema", "name": "review", "schema": REVIEW_SCHEMA, "strict": True}},
    )
    usage = {
        "model": REVIEWER_MODEL,
        "input": resp.usage.input_tokens if resp.usage else 0,
        "output": resp.usage.output_tokens if resp.usage else 0,
    }
    return resp.output_text.strip(), usage
