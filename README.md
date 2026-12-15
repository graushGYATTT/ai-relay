# ai-relay

A small bridge that lets **Claude** and **ChatGPT** work together in a loop.
One AI is the **boss**, the other is the **worker**:

1. The boss breaks your goal into steps and gives one instruction at a time.
2. The worker does that step and returns only the result.
3. The boss reviews it and gives the next instruction, or says `DONE`.

Both models are told to skip filler (no greetings, praise or recaps), so each turn says only what's done and what's left. The experiment: does a strict boss/worker split finish tasks with fewer tokens than one long chat?

## Setup

Requires Python 3.10+.

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=...   # or: ant auth login
export OPENAI_API_KEY=...
```

## Usage

```bash
# Claude is boss, ChatGPT is worker (default)
python relay.py "Write a Python function that checks if a string is a palindrome, with tests"

# Swap roles and allow more rounds
python relay.py --boss chatgpt --rounds 10 "Outline a beginner guide to Git"

# Try the loop with fake models, no keys needed
python relay.py --mock "anything"
```

Every run saves a Markdown transcript in `runs/`.

Models can be changed with `RELAY_CLAUDE_MODEL` and `RELAY_OPENAI_MODEL`.

## Roadmap

- [ ] Track token usage per run and compare against a single-model baseline
- [ ] Let the boss assign roles dynamically (planner, coder, reviewer)
- [ ] Resume a saved run
- [ ] Long-running mode with a token budget

## License

MIT
