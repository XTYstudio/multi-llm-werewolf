# Multi-LLM Werewolf

[简体中文](README.zh.md)

A Python command-line game and a small experiment in how language models play Werewolf. The nine-player Fox game is the interactive demo. The 30-game, six-player benchmark compares five models under the same seat and role rotation.

## Quick start

Use Python 3.11 or later. From the project directory, create a virtual environment and install the project and its test dependency.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[test]'
python -m pytest -q
```

The tests use fake players or mocked model responses. The commands below use no model API.

## Demo the nine-player Fox game

```sh
# Play as Player 1 with eight fake players.
python run_game.py --config config.nine.yaml --human-seat 1 --seed 4113161649

# Watch a complete game with nine fake players.
python run_game.py --config config.nine.yaml --dry-run --seed 4113161649
```

In the interactive game, enter a listed number to vote or use an ability, and type your speech in English. The game displays your role and the events your seat is allowed to see. The CLI uses English speech for English logs. Translation during the original chat demo was handled outside the CLI.

### Rules

| Lineup | Roles |
| --- | --- |
| Six seats | 2 Werewolves, 1 Seer, 1 Witch, 2 Villagers |
| Nine seats | 2 Werewolves, 1 Seer, 1 Witch, 4 Villagers, 1 Fox |

- **Night.** Wolves discuss and nominate a target. If they disagree after two rounds, the engine picks between the final nominations at random. The Seer checks one living player. The Witch has one antidote and one poison per game, can use one potion per night, and cannot save themselves.
- **Day.** The host announces overnight deaths without causes. Only first-night victims get overnight last words. Living players speak in a seeded random order, then submit private ballots that are revealed together. Players may abstain. A tie eliminates nobody. A player voted out gives last words.
- **Win conditions.** The village wins when all wolves are gone. Wolves win when they match or outnumber the living village. The Fox survives a wolf attack and dies if checked by the Seer, poisoned, or voted out. The Fox is excluded from the parity count and wins alone if alive when either other team would win. A game still undecided after ten days is a draw.

### Use live models for the demo

Copy [the environment template](.env.example) to `.env` and set `OPENROUTER_API_KEY` there. Keep the key in that file. Then run:

```sh
if [ ! -f .env ]; then cp .env.example .env; fi
python run_game.py --config config.nine.yaml --live --strict-ai --seed 4113161649
```

The [demo configuration](config.nine.yaml) seats the human at Player 1. GPT occupies seats 2 and 7, Claude seat 3, Gemini seats 4 and 8, DeepSeek seats 5 and 9, and Kimi seat 6. Model prompts identify players by seat number. The recorded demo ended on Day 2 with a Fox win. OpenRouter reported **$0.3791** for **51 requests and 111,994 tokens**. A new run can cost a different amount.

## Six-player benchmark

The 30 live games finished **15 village wins, 15 werewolf wins, and zero draws**. OpenRouter reported **$0.5452**, **918 requests** including retries and rejected requests, and **932,932 tokens**. One model occupied two seats each game. The rotation gave each model 36 seat appearances, with 12 as a wolf, 12 as a villager, 6 as a seer, and 6 as a witch.

| Model | Wolf wins | Villager wins | Seer wins | Witch wins | Overall wins | Village vote hit rate | Mean wolf survival |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| GPT-5.4 Mini | 3/12 | 6/12 | 3/6 | 0/6 | 12/36 | 17/29 | 1.83 days |
| Claude Haiku 5.5 | 8/12 | 7/12 | 2/6 | 4/6 | 21/36 | 17/21 | 2.08 days |
| Gemini 3.1 Flash Lite | 7/12 | 6/12 | 2/6 | 4/6 | 19/36 | 17/21 | 1.92 days |
| DeepSeek V4.1 Flash | 6/12 | 6/12 | 3/6 | 6/6 | 21/36 | 23/30 | 1.83 days |
| Kimi K2.6 | 6/12 | 5/12 | 5/6 | 1/6 | 17/36 | 17/25 | 1.83 days |

The vote hit rate is the share of non-abstaining village ballots that targeted a wolf. DeepSeek led when abstentions were counted in the denominator, with 23 hits across 31 ballots. Wolf survival is recorded on the day of elimination or the final day if the wolf remains alive.

![Six panels showing role win rates, village vote hit rates, and wolf survival with 95% bootstrap intervals](analysis/model-performance.png)

[Figure PDF](analysis/model-performance.pdf) · [Role win rates CSV](analysis/role-win-rates.csv) · [Village voting CSV](analysis/village-voting.csv) · [Wolf survival CSV](analysis/wolf-survival.csv) · [Analysis methods](analysis/README.md)

## Reproduce the experiment

### Verify the engine and regenerate the published figure

```sh
python -m pytest -q
python run_batch.py --games 30 --seed 42 --dry-run
Rscript plot_batch.R analysis
```

The dry run verifies the rotation and game flow with fake players. The plotting command uses base R and the published CSV tables.

### Recompute statistics from journals

For the original results, use the original batch directory if you have access to it. The same command also accepts a compatible completed live batch of 30 games. The analyzer expects the batch's `schedule.json` and the 30 game directories. The original raw journals are local and excluded from the repository by `.gitignore`.

```sh
python analyze_batch.py logs/live-30-seed42 --output analysis
Rscript plot_batch.R analysis
```

### Collect a new live batch

With `.env` configured as above and enough OpenRouter credit, run:

```sh
python run_batch.py --games 30 --seed 42 --live --output logs/new-live-30-seed42
python analyze_batch.py logs/new-live-30-seed42 --output analysis-new
Rscript plot_batch.R analysis-new
```

The [six-seat configuration](config.yaml) supplies the model IDs, output and request caps, and the Kimi reasoning setting. Use an unused output directory for a new batch. Reusing the same directory skips completed games and stops at an incomplete journal for inspection. The runner defaults to one worker. Higher concurrency can trigger provider rate limits.

## Design and limitations

- A shared event log marks events as public, faction-only, or private to one seat. Models receive the history filtered for their own seat. Tests cover wolf chat, Seer results, and other visibility rules.
- The full JSONL journals include settings, seeds, requests, responses, model IDs, timestamps, token usage, and results. They can also contain private game information and speech. Keep raw journals local and review any material before publishing it.
- Seeds reproduce role assignments, the benchmark schedule, and engine randomness given the same actions. Live model replies can vary with sampling, provider routing, and model updates. The recorded batch recovered from rate limiting, used two labeled extra requests after truncated answers, and restored two complete original speeches that lacked a private reasoning field.
- The 95% intervals use a percentile bootstrap over six blocks of five games. The small number of blocks and shared team outcomes limit what can be inferred. A 0/6 or 6/6 record can yield a zero-width interval. The results describe these models and settings in this experiment.
- The nine-player Fox game is a single demonstration. The six-player results use a different roster and model configuration.

## Project files

| File | Purpose |
| --- | --- |
| [run_game.py](run_game.py) | Runs one local, simulated, or live game |
| [run_batch.py](run_batch.py) | Builds and runs the balanced six-player schedule |
| [werewolf/](werewolf/) | Game rules, event visibility, player interfaces, model adapter, and logging |
| [analyze_batch.py](analyze_batch.py) | Extracts metrics and builds confidence intervals from journals |
| [plot_batch.R](plot_batch.R) | Renders the English benchmark figure from CSV tables |
| [tests/](tests/) | Tests rules, information isolation, model handling, and batch rotation |
