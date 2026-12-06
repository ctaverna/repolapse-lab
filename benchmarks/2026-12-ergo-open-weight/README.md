# Ergo and four open-weight rivals build the same city (December 2026)

The kit behind the article *"Five open-weight models, one challenge: turn 40 years of Git history
into a city. Watch what Amazon's Ergo built"* (link added on publication). Everything needed to
check the numbers or run the test again: the brief, the review messages, the harness, the
checker, and what every model left behind.

**This folder is frozen.** It holds what produced the article's numbers, and it does not change
after publication: the article links to the tag `2026-12-ergo-open-weight`, so the link keeps
showing this exact version even as the rest of the repository moves on.

## The test in one paragraph

One brief ([`prompt.md`](prompt.md)) asks for `skyline.py`, a terminal program that replays the
history of a Git repository as an animated city skyline. Five open-weight models on Amazon
Bedrock got it in the same minimal harness, with no help: one attempt alone (round 1), then one
code review in the same format for everyone and a second attempt (round 2). Claude Opus 5.5 ran
the same two rounds in Claude Code, as a yardstick only, out of the ranking. Each program was
judged by an automated checker against what `git` itself reports, and by a 60-second recording in
a 120×40 terminal.

## Results

| Model | Round 1, alone | After one review | Total |
|---|---|---|---|
| **Ergo 1.0** | ✅ $0.96 · 17 min | ✅ $0.85 · 17 min | **$1.81** · 34 min |
| **Kimi K3.1 Pro Highspeed** | ✅ $1.81 · 8 min | ✅ $1.03 · 4 min | $2.84 · **12 min** |
| GLM-5 | ❌ $5.16 · 21 min, out of budget | ✅ $3.73 · 13 min | $8.89 · 34 min |
| Mistral Large 3 | ❌ $0.77 · 13 min | ❌ $0.52 · 45 min | $1.29 · 58 min |
| DeepSeek V3.2 | ❌ $0.54 · 15 min | ❌ $1.72 · 45 min | $2.26 · 60 min |
| *Opus 5.5 (yardstick, Claude Code)* | ✅ $3.45 · 17 min | ✅ $4.56 · 19 min | $8.01 · 36 min |

✅ a program that works, ❌ one that does not. Costs at Bedrock list price, recomputed from the
token counts; Opus at Anthropic list price. To recompute the Bedrock rows:

```bash
cd harness && SKYLINE_RUNS=../results python3 costs.py
```

A working program is not just "the checker passes": the GIF also has to show the animation.
GLM-5 round 1 has the right numbers but the wrong duration, and ran out of budget; Mistral and
DeepSeek do not pass the checker in either round (DeepSeek's round 2 no longer starts).

## The models

| Model | Maker | Bedrock model ID | Total / active parameters | $ per M tokens (in / out / cache read / cache write) |
|---|---|---|---|---|
| Ergo 1.0 | Amazon | `global.amazon.ergo-1.0` | 1.1T / 55B | 1.00 / 3.00 / 0.03 / 1.25 |
| GLM-5 | Z.AI | `zai.glm-5` | 744B / 40B | 1.00 / 3.20 / no cache |
| DeepSeek V3.2 | DeepSeek | `deepseek.v3.2` | 685B / 37B | 0.62 / 1.85 / no cache |
| Mistral Large 3 | Mistral AI | `mistral.mistral-large-3-675b-instruct` | 675B / 41B | 0.50 / 1.50 / no cache |
| Kimi K3.1 Pro Highspeed | Moonshot AI | `global.moonshotai.kimi-k3.1` | 2.8T / 104B | 4.00 / 20.00 / 0.20 / 5.00 |

Prices from the AWS Price List API, us-east-1, 3 December 2026; Kimi is not in the API, so its
prices come from its Bedrock model card and match the AWS bill. "No cache" means prompt caching
did not engage for that model on Bedrock in this setup. The prices the harness uses are in
`PRICES` in [`harness/run_one.py`](harness/run_one.py).

On Bedrock, `global.moonshotai.kimi-k3.1` is **Kimi K3.1 Pro Highspeed**, the fast variant. Amazon
compares Ergo with the standard **Kimi K3.1 Pro**, which Bedrock does not sell, so this test
neither confirms nor contradicts Amazon's comparison.

## Setup

- **Harness:** [pi](https://pi.dev) 1.5.0, non-interactive, identical for every model:

  ```bash
  pi -p --model amazon-bedrock/<MODEL_ID> --mode json --no-session \
     --no-extensions --no-skills --no-context-files --no-mcp --no-prompt-templates "<message>"
  ```

  Each model gets read, bash, edit and write, and its default settings (no forced thinking level).
  Ergo was not in pi's catalogue yet: [`harness/pi-models.json`](harness/pi-models.json) is the
  `~/.pi/agent/models.json` used, which adds it and raises Mistral Large 3's output limit (see the
  corrections below).
- **Isolation:** every run starts in a fresh folder that holds only a copy-on-write copy of a Go
  clone at `./go`. Round 2 starts from a copy of the model's own round-1 folder.
- **Budget:** $5 and 45 minutes per attempt. A watchdog in `run_one.py` prices the tokens from
  pi's log every 10 seconds and stops the agent once a limit is crossed, so a run can end a few
  cents over.
- **No help:** the message and nothing else. No answers, no fixes. If the program does not run,
  the run has failed.
- **Opus 5.5** ran in Claude Code, outside this harness, with the same messages. Its numbers come
  from Claude Code's own log (`results/opus-*/usage.json`).

## Judgement

- **Checker** ([`harness/check_plain.py`](harness/check_plain.py)): runs the program in plain mode
  on Go, from the first commit to 2012-03-29 (12,795 commits), and compares every frame with
  `git`: author counts equal to `git shortlog -sn`, 3,340 files at the end (`git ls-tree` of the
  last commit), last frame on the last commit, a scale that never decreases and never grows more
  than 25% per frame, floors equal to `ceil(files / scale)`. Soft checks (reported, not blocking):
  12 to 30 buildings, a billboard of at most 10, frames equal to duration × fps. It was tested on
  a minimal reference implementation, [`harness/selftest/skyline.py`](harness/selftest/skyline.py)
  (plain mode only).
- **Recording** ([`harness/record.sh`](harness/record.sh)): [VHS](https://github.com/charmbracelet/vhs),
  120×40 terminal (FontSize 16, 1250×800), the same command for everyone:
  `uv run skyline.py go --until 2012-03-29 --duration 60`.
- **Code analysis** ([`harness/code_quality.py`](harness/code_quality.py)): static measures of every program,
  none of them executed. ruff 0.17.6 with a fixed rule set, its findings split into cosmetic
  (whitespace, old typing syntax), likely defects (undefined or unused names, unused loop
  variables, blind or bare excepts) and the rest; radon for lines, cyclomatic complexity and
  maintainability index; and a count of functions, type hints, docstrings and tests. It needs
  only [uv](https://docs.astral.sh/uv/): `cd harness && uv run code_quality.py`.

## Round 2: the review

Every model got one review in the same format, [`review/TEMPLATE.md`](review/TEMPLATE.md): the
results of the checker, what we saw in the recording item by item, each tied to the line of the
brief it violates, and what works and should stay. No hints about how to fix anything. The
findings for each model are in `review/<model>.md`; the exact message each model received is
`results/<run>-r2/message.md` (`harness/compose_review.py` builds the same message for Opus).

## What is in here

```
prompt.md                  the brief, identical for every model
review/                    the review template and the findings for each model
harness/
  run_one.py               one run: fresh folder, pi, watchdog, checker, run.json
  check_plain.py           the checker
  costs.py                 recompute every cost from the token counts
  code_quality.py          static analysis of every program (ruff, radon)
  compose_review.py        the review message, for runs outside pi (Opus)
  record.sh, record.tape.tmpl   the 120x40 recording
  pi-models.json           pi's model catalogue additions
  selftest/skyline.py      the reference implementation the checker was tested on
results/<run>/
  message.md               the exact message the model received
  run.json                 time, tokens, cost, stop reason, tool calls, checker report
  skyline.py, README.md    what the model left in its folder (DeepSeek also wrote other files)
results/opus-1, opus-r2/   Opus: message, program, usage.json and check.json
```

Run names: `<model>-<attempt>` for round 1, with `-r2` for round 2 after the review.

Not included: pi's raw JSON logs (several MB each, full of local paths) and the recordings.

## Run it again

You need an AWS account with access to these models on Bedrock, pi, [uv](https://docs.astral.sh/uv/),
and Python 3.12 or later. The harness uses `cp -c` (copy-on-write clones, macOS APFS); on Linux
replace it with `cp --reflink=auto`.

```bash
export SKYLINE_RUNS=~/skyline-runs                 # where the runs go
git clone --filter=blob:none https://github.com/golang/go.git "$SKYLINE_RUNS/go-ref"
# (the article's runs used a clone whose HEAD was 19e48c05, 2026-09-07; the test stops at
#  2012-03-29, so any later clone gives the same 12,795 commits)

cd harness
AWS_PROFILE=<your profile> python3 run_one.py global.amazon.ergo-1.0 ergo-1
# round 2, after writing review/<model>.md:
AWS_PROFILE=<your profile> python3 run_one.py global.amazon.ergo-1.0 ergo-1-r2 \
    --from-run ergo-1 --review ../review/ergo.md
./record.sh "$SKYLINE_RUNS/ergo-1/work" ergo-1.gif
```

One attempt per model is an honest look at one task, not a benchmark with statistical value:
running it more times, or on other models, is exactly what this kit is for.

### Differences from the code that ran

The harness is the one that produced the results, with three changes so that it runs outside the
author's Mac: `run_one.py` takes the AWS profile from your environment instead of a named local
profile, and runs `pi` from your `PATH` (`PI_BIN` overrides it); `costs.py` rounds minutes to the
nearest one, as the article does, instead of truncating them. The `cmd` in each `run.json` had the
author's local path before `go`, now removed.

## Corrections to the protocol, made during the test

- **The end date.** `git log --until 2012-03-28` means "28 March at the current time of day", so
  the number of commits changed with the time of the run (12,795 before midnight, 12,788 after).
  The checker and the recording use `--until 2012-03-29` instead, a day with no commits: 12,795
  commits at any hour, the last one "tag weekly.2012-03-27 and go1". The brief did not change.
- **Mistral Large 3's output limit.** pi's catalogue gave Mistral Large 3 8,192 output tokens per
  response, while Bedrock accepts more. In the first attempt (`mistral-1`) the last rewrite of
  `skyline.py` stopped at exactly 8,192 tokens: a truncated file with no entry point, which the
  model declared finished. The limit was raised to 32,768 (`pi-models.json`, still less than the
  other models) and the attempt repeated as `mistral-2`. `mistral-1` is kept here as a failure
  caused by the harness, not counted in the results.
