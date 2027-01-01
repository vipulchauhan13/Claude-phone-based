---
name: fpl
description: Run the Fantasy Premier League team for the next gameweek - scouts, statistical model, optimiser and red-team check. Use when the user asks for an FPL squad, captain, transfers or chip advice.
---
Work in `fpl/`. Put downloaded data in the session scratchpad, never in the repository.

1. **Data:** `pip install -r requirements.txt`, then `python3 fetch.py EMPTY_DIR`. Note the next deadline.
2. **Scouts (parallel agents):** two availability-and-morale scouts (ten clubs each) and one market analyst (1X2 odds, analyst views, blanks/doubles). Scouts must cite dated sources, label fact/quote/rumour, and never guess emotions without a public quote or event. Each returns start chances for the next three gameweeks.
3. **Overrides:** write `scouting/gwNN.json` in the format of `gw18.json`. Emotion enters only through start chance.
4. **Quant:** run `backtest.py`, `calibrate.py`, and `plan.py DATA scouting/gwNN.json --first NN`. `--budget` is in tenths of a million. Use `lock` / `ban` lists (player ids) in the overrides for what-ifs.
   Main forecast: `live.py HIST_DIR DATA scouting/gwNN.json NN squad.json` (see README for the history files). Use `plan.py` as a second opinion; prefer players both methods like.
5. **Red team:** rerun with the most owned omitted player locked in and with start chances varied. Prefer the pick that survives; report near-ties as near-ties.
6. **Report:** squad, XI, captain, vice, bench order, chip, probabilities, and what to recheck before the deadline.

`plan.py` builds a squad from scratch; it does not price transfers or hits. For an existing team, compare its squad with the output and take the largest gains that fit the free transfers.
The current squad, purchase prices, bank, free transfers and chips are in `fpl/squad.json`: pass it to `live.py`, and update it after every confirmed change.
Never promise a finishing percentile. Never log in to or change the user's FPL account.
