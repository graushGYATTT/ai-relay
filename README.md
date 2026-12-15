# ai-relay

**Make ChatGPT the boss of Claude.** Describe the project you want once. Then Claude builds it, ChatGPT reviews it against your description and sends back fixes, and the two keep going with no help from you until ChatGPT signs off.

It runs on the **Claude and ChatGPT subscriptions you already have**, so it costs nothing extra. A pay-as-you-go API mode is there too.

```mermaid
flowchart LR
    T["📝 Your target<br/>(what the finished<br/>project should be)"] --> C
    C["🛠️ Claude builds<br/>or revises the files"] --> G
    G{"🔍 ChatGPT reviews<br/>files vs. target"}
    G -- "REVISE + numbered fixes" --> C
    G -- "DONE" --> P["✅ Finished project"]
```

## Why

AI coding assistants are good at building and bad at judging their own work. ai-relay splits the two jobs between rival AIs:

- **Claude is the builder.** It writes and edits the actual files.
- **ChatGPT is the reviewer.** It only reads. Every round it compares the project with your target, then either approves it or writes concrete, numbered instructions.
- **You do nothing in between.** ChatGPT waits until Claude is finished, Claude waits for ChatGPT's verdict, and the loop runs until the project is done or a safety limit is hit.

## What a run looks like

```text
$ python build.py --target examples/target-example.md --out star-catcher
Builder: Claude (Claude Code, your subscription)   Reviewer: ChatGPT (Codex, your subscription)
Project folder: star-catcher
Logs: runs/star-catcher-20261215-051200

--- Round 1: Claude is building... ---
Claude changed 1 file(s).
--- Round 1: ChatGPT is reviewing... ---
ChatGPT says: REVISE. <ChatGPT's two or three sentences on what's missing>

--- Round 2: Claude is building... ---
...
ChatGPT says: DONE. <ChatGPT's summary>

DONE: ChatGPT approved the project after 2 round(s).
```

Every round is saved: what each AI said, plus a snapshot of the project after each round so you can go back.

## Features

- **No extra cost:** uses your Claude (Pro or higher) and ChatGPT (Plus or higher) plans through the official Claude Code and Codex programs.
- **Fully hands-off:** if a plan's usage limit runs out, the loop pauses until it resets and then carries on by itself.
- **Safe by default:** Claude can only edit files inside the project folder, ChatGPT can only read them, and anything that needs approval is refused.
- **Safety limits:** a cap on rounds, on waiting time and, in API mode, on money.
- **Full logs:** a summary table, every message, and a snapshot of the project after each round.
- **Free test mode:** `--mock` runs the whole loop with fake AIs in a second.

## Quick start

### 1. Install the tools (one time)

You need a paid Claude plan (Pro or higher) and a paid ChatGPT plan (Plus or higher).

1. **Python 3.10 or newer.** Check with `python3 --version`. Get it from [python.org](https://www.python.org/downloads/) if it's missing (on Windows, tick "Add Python to PATH" during install).
2. **Claude Code**, Claude's program for building software. Open a terminal and paste:
   - Mac or Linux: `curl -fsSL https://claude.ai/install.sh | bash`
   - Windows (PowerShell): `irm https://claude.ai/install.ps1 | iex`

   Then type `claude`, press Enter and sign in with your Claude account in the browser window that opens. Type `/exit` to leave.
3. **Codex**, ChatGPT's program for software. It needs [Node.js](https://nodejs.org) (the "LTS" download). Then paste:
   `npm install -g @openai/codex`

   Then type `codex login` and choose **Sign in with ChatGPT**.
4. **ai-relay itself:** `git clone https://github.com/graushGYATTT/ai-relay.git`, or use the green **Code** button > **Download ZIP** and unzip it.

You don't need any API keys for this.

### 2. Describe your project

Write what the finished project should be in a text file. Be specific about features, screens, controls and look, because ChatGPT judges "done" against exactly this. See [`examples/target-example.md`](examples/target-example.md) for a small browser game.

### 3. Run it

Open a **plain terminal window** (Terminal on Mac, PowerShell on Windows; not inside Claude Code or an editor's AI chat), go to the ai-relay folder and run:

```bash
python3 build.py --target my-target.md --out my-project
```

(On Windows, type `python` in place of `python3`.)

When it finishes, your project is in the `my-project` folder.

To try the loop first with fake AIs (instant, uses nothing):

```bash
python3 build.py --target examples/target-example.md --out demo --mock
```

## Options

| Option | Default | What it does |
|---|---|---|
| `--target` | (required) | Path to your description file, or the description itself in quotes |
| `--out` | (required) | Folder where the project is built (created if missing) |
| `--max-rounds` | 8 | Stop after this many rounds (one round = Claude builds + ChatGPT reviews) |
| `--max-wait-hours` | 6 | How long to keep waiting for usage limits to reset. `0` stops right away |
| `--mode` | `subscription` | `subscription`, `api` (pay as you go) or `mock` (fake AIs) |
| `--max-dollars` | 5 | API mode only: stop once this much has been spent |
| `--logs` | `runs` | Where the round-by-round logs go |

Press `Ctrl+C` to stop at any time; files and logs so far are kept. To continue later, run the same command again and Claude picks up from the files already in the folder.

## When a usage limit runs out

Both plans have usage limits that reset after a few hours. If Claude or ChatGPT hits one, the loop prints when it will try again, waits, and then carries on. It waits for up to `--max-wait-hours` in total. If it gives up, nothing is lost: run the same command later.

## Logs

Each run gets a folder in `runs/` with:

- `summary.md`: a table with each round's verdict, files changed and (in API mode) cost.
- `round-01-1-claude.md`, `round-01-2-chatgpt.md`, ...: what each AI said each round.
- `snapshots/round-01/`, ...: a copy of the project after every round.

## Troubleshooting

- **Claude doesn't save any files ("Claude changed 0 file(s)").** Start ai-relay from a plain terminal window, not from inside Claude Code, the Claude desktop app or an editor's AI chat. Running it inside another AI session can block Claude Code from saving files. ai-relay prints a warning when it detects this.
- **"Can't find the `claude` program" or "the `codex` program".** Finish step 1 of the quick start, then open a new terminal window so it picks up the new programs.
- **"Not logged in".** Run `claude` (then `/exit`) or `codex login` once to sign in again.
- **It pauses for a long time.** That's a usage limit. Let it wait, or press `Ctrl+C` and run the same command once your limits reset.

## How it works

Each round:

1. ai-relay runs Claude Code in your project folder (`claude -p`) with your target and ChatGPT's last instructions. Claude Code may create and edit files there and nothing else.
2. ai-relay collects every file and sends them, with the target and Claude's notes, to Codex (`codex exec --sandbox read-only`). Codex has to answer in a fixed JSON format: `DONE` or `REVISE`, a short summary, and numbered instructions.
3. On `REVISE`, those instructions go back to Claude for the next round.

The code is small: [`build.py`](build.py) is the loop, [`cli_agents.py`](cli_agents.py) runs the two programs and handles usage limits, and [`models.py`](models.py) holds the API-mode calls.

## API mode (pay as you go)

Use this if you'd rather not use your plans' limits. API keys are billed separately from any subscription, so add a few dollars of credit to each account first.

1. **Claude key:** at [platform.claude.com](https://platform.claude.com), add credit under Billing, then create a key under Settings > API keys.
2. **ChatGPT key:** at [platform.openai.com](https://platform.openai.com), add credit under Billing, then create a key at [API keys](https://platform.openai.com/api-keys).
3. Install the libraries: `pip install -r requirements.txt`
4. Copy `.env.example` to a new file named `.env` and paste your two keys after the `=` signs. `.env` is ignored by git, so it is never uploaded.
5. Run: `python3 build.py --mode api --target my-target.md --out my-project`

It uses `claude-opus-5-5` and `gpt-6.2-sol` by default (change with `RELAY_BUILDER_MODEL` and `RELAY_REVIEWER_MODEL` in `.env`), and stops before the next step once `--max-dollars` is reached, so the last step can take it slightly over. Prices are in `PRICES` at the top of `build.py`. Claude runs with refusal fallback on (`fallbacks: "default"`): if Claude's safety checks decline a request, Anthropic retries it on a fallback Claude model.

In subscription mode you can pick models with `RELAY_CLAUDE_CLI_MODEL` (for example `opus`) and `RELAY_CODEX_CLI_MODEL`.

## Bonus: boss/worker chat (`relay.py`)

The original experiment: one AI breaks a goal into steps and gives one instruction at a time, the other carries them out, and both are told to skip filler. It's for tasks whose result is text rather than a project folder, and it uses API keys (from `.env`, or `ant auth login` for Claude).

```bash
python3 relay.py "Write a Python function that checks if a string is a palindrome, with tests"
python3 relay.py --boss chatgpt --rounds 10 "Outline a beginner guide to Git"
python3 relay.py --mock "anything"   # fake models, no keys
```

## Running the tests

```bash
pip install pytest
python3 -m pytest tests
```

The tests use fake versions of both AIs and programs, so they need no accounts or network.

## Roadmap

- [ ] Let ChatGPT run the project (for example open the game in a browser) before judging it
- [ ] Pick which AI builds and which reviews
- [ ] Resume a stopped run with the reviewer's last instructions
- [ ] Compare token use against a single-model baseline

## License

[MIT](LICENSE)
