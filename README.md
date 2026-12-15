# ai-relay

A small bridge that lets **Claude** and **ChatGPT** work together in a loop.
One AI is the **boss**, the other is the **worker**:

1. The boss breaks your goal into steps and gives one instruction at a time.
2. The worker does that step and returns only the result.
3. The boss reviews it and gives the next instruction, or says `DONE`.

Both models are told to skip filler (no greetings, praise or recaps), so each turn says only what's done and what's left. The experiment: does a strict boss/worker split finish tasks with fewer tokens than one long chat?

## Build loop: Claude builds, ChatGPT reviews (`build.py`)

You write down once what the finished project should be. Then the two AIs take turns with no input from you:

1. **Claude builds** the project (or revises it) and saves the files in a folder.
2. **ChatGPT waits** until Claude is finished, then reads every file, compares it with your description and either says **DONE** or writes a numbered list of fixes for Claude.
3. Claude makes the fixes, and ChatGPT checks again. This repeats until ChatGPT says DONE.

So ChatGPT is the boss and Claude does the work.

There are two ways to run it:

| Mode | Uses | Costs |
|---|---|---|
| **Subscription** (default) | The Claude Code and Codex programs on your computer, signed in with your Claude and ChatGPT plans | Nothing extra: it counts against your plans' usage limits |
| **API** (`--mode api`) | Pay-as-you-go API keys | Billed per use, with a spending cap |

### Subscription mode: one-time setup

You need a paid Claude plan (Pro or higher) and a paid ChatGPT plan (Plus or higher).

1. **Python 3.10 or newer.** Check with `python --version`. Get it from [python.org](https://www.python.org/downloads/) if it's missing (on Windows, tick "Add Python to PATH" during install).
2. **Install Claude Code** (Claude's program for building software). Open a terminal and paste:
   - Mac or Linux: `curl -fsSL https://claude.ai/install.sh | bash`
   - Windows (PowerShell): `irm https://claude.ai/install.ps1 | iex`

   Then type `claude`, press Enter and sign in with your Claude account in the browser window that opens. Type `/exit` to leave.
3. **Install Codex** (ChatGPT's program for software). It needs [Node.js](https://nodejs.org) (the "LTS" download). Then paste:
   `npm install -g @openai/codex`

   Then type `codex login` and choose **Sign in with ChatGPT**.
4. **Get this tool:** download this repo (green **Code** button > **Download ZIP**, then unzip) and open a terminal in that folder.

That's it: no API keys needed in this mode.

### Run it

1. Write what the finished project should look like in a text file. Be specific: features, screens, controls, look. See [`examples/target-example.md`](examples/target-example.md).
2. Run:

```bash
python build.py --target my-target.md --out my-game
```

(On a Mac, type `python3` in place of `python`.)

Watch the terminal: each round shows how many files Claude changed and what ChatGPT said. When it ends, your project is in the `my-game` folder.

Try it first with fake AIs (instant, uses nothing): `python build.py --target examples/target-example.md --out demo --mock`

### When a plan's usage limit is hit

Both plans have usage limits that reset after a few hours. If Claude or ChatGPT hits one, the loop **pauses** and prints when it will try again, then carries on by itself. It keeps waiting for up to 6 hours in total (change with `--max-wait-hours 10`, or `--max-wait-hours 0` to stop right away).

If it stops, nothing is lost: run the same command again later, and Claude continues from the files already in the folder.

What Claude may do: in subscription mode Claude Code can create and edit files **only inside the `--out` folder**. Anything else (like running programs) is automatically refused, because nobody is there to approve it. ChatGPT only reads the files; it can't change anything.

### Safety limits

| Limit | Default | Change it with |
|---|---|---|
| Rounds (one round = Claude builds + ChatGPT reviews) | 8 | `--max-rounds 12` |
| Waiting for usage limits to reset (subscription mode) | 6 hours | `--max-wait-hours 10` |
| Money spent (API mode only, estimated from token counts) | $5 | `--max-dollars 10` |

Press `Ctrl+C` to stop at any time; files and logs so far are kept.

### Logs

Each run gets a folder in `runs/` with:

- `summary.md`: a table with each round's verdict, files changed and (in API mode) cost.
- `round-01-1-claude.md`, `round-01-2-chatgpt.md`, ...: what each AI said each round.
- `snapshots/round-01/`, ...: a copy of the project after every round, so you can go back to an earlier version.

### API mode (pay as you go)

Use this if you'd rather not use your plans' limits. These keys are billed separately from any subscription, so add a few dollars of credit to each account first.

1. **Claude key:** at [platform.claude.com](https://platform.claude.com), add credit under Billing, then create a key under Settings > API keys. It starts with `sk-ant-`.
2. **ChatGPT key:** at [platform.openai.com](https://platform.openai.com), add credit under Billing, then create a key at [API keys](https://platform.openai.com/api-keys). It starts with `sk-`.
3. Install the libraries: `pip install -r requirements.txt`
4. Make a copy of `.env.example` named `.env`, open it in Notepad or TextEdit, and paste your two keys after the `=` signs. The `.env` file stays on your computer: git ignores it, so it is never uploaded.
5. Run: `python build.py --mode api --target my-target.md --out my-game`

It stops before the next step once the money limit (`--max-dollars`, default $5) is reached, so one last step can take it slightly over.

### Models

- **Subscription mode** uses each program's default model. To pick one, set `RELAY_CLAUDE_CLI_MODEL` (for example `opus`) or `RELAY_CODEX_CLI_MODEL` in `.env`.
- **API mode** uses `claude-opus-5-5` and `gpt-6.2-sol`. Change them with `RELAY_BUILDER_MODEL` and `RELAY_REVIEWER_MODEL`. Prices for the spending limit are in `PRICES` at the top of `build.py`. For a model not listed there, the tool assumes a high price to stay safe; set the real one with `RELAY_BUILDER_PRICE=4,20` (input, output in $ per million tokens). Claude runs with refusal fallback turned on (`fallbacks: "default"`): if Claude's safety checks decline a request, Anthropic retries it on a fallback Claude model automatically.

## Boss/worker chat (`relay.py`)

The original mode: one AI gives step-by-step instructions and the other carries them out, for tasks whose result is text rather than a project folder.

### Setup

Requires Python 3.10+.

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=...   # or: ant auth login
export OPENAI_API_KEY=...
```

### Usage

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
