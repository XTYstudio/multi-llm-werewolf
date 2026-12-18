# Six-Player Benchmark Analysis

The dataset contains 30 live OpenRouter games with five models. One model occupied two seats per game. Each model played 12 werewolf seats, 12 villager seats, six seer seats, and six witch seats.

| File | Contents |
| --- | --- |
| role-win-rates.csv | Team wins by model and role, with seat counts and intervals |
| village-voting.csv | Votes for wolves by village-aligned players, with and without abstentions in the denominator |
| wolf-survival.csv | Mean observed survival day and counts of wolves alive at game end |
| model-performance.png / .pdf | English summary figure |

## Reproduction

From the project directory, with the original batch journal and the project environment available, run:

```sh
.venv/bin/python analyze_batch.py logs/live-30-seed42 --output analysis
Rscript plot_batch.R analysis
```

The analysis reads local journals. Plotting uses base R.

## Metrics

- **Role win rate** divides seats on the winning team by seats assigned that role. A draw counts as zero wins for both teams.
- **Village vote hit rate** divides ballots targeting a werewolf by non-abstaining ballots cast by villagers, seers, and witches. The table also includes the rate over all eligible ballots, treating abstentions as misses. Each day contributes a new ballot for each living player if voting takes place.
- **Mean wolf survival** averages the game day of each wolf's exit or the final day if the wolf survives. Night 1 deaths announced on Day 1 count as Day 1. This measures time observed within games, with follow-up ending at game completion.

## Uncertainty and limitations

The 95% percentile bootstrap resamples the six five-game schedule blocks with replacement, using 20,000 replicates and seed 42. Each block keeps all outcomes and ballots from its games together and preserves the model rotation. Ratios are recomputed from pooled counts in each replicate. The percentiles are 2.5% and 97.5%.

Six blocks give limited information about uncertainty. When all blocks have the same outcome for a role, resampling can yield a zero-width interval, as with the 0/6 and 6/6 witch outcomes. Such intervals describe the bootstrap's behavior and provide little information about future performance. Intervals are descriptive and pointwise. Team outcomes, opponents, and game rules all influence the estimates.

The analysis includes rounds resumed after API throttling, two marked requests for an extra short response, and two complete speeches restored verbatim from original responses that omitted a private field.
