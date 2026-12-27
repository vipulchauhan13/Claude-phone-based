# FPL team

Picks a Fantasy Premier League squad from official data, bookmaker odds and sourced team news. Ask Claude Code for `/fpl`, or:

    pip install -r requirements.txt
    python3 fetch.py DATA_DIR
    python3 backtest.py DATA_DIR
    python3 plan.py DATA_DIR scouting/gw18.json

**Evidence so far (2026/27, GW5-16, no future data used, no chips, no team news):** 58.5 points a week against 51.2 for 1,200 randomly sampled managers. The 702-point total sits around the 90th percentile of that sample. It has **not** shown a top-1% result.

**Full-season replay (`season.py`, GW1-16, real transfer, price and chip rules, no team news):** over 24 pre-set chip schedules the median total is 951 points, about rank 1.8 million of 11.4 million (top 16%). Range 899-996, or about rank 3.6 million to 0.7 million. Without any chips it is 833, about average.

**Improved method (`learn.py`, `replay.py`, `live.py`):** forecasts learned from past seasons, including price, ownership and pre-deadline transfers, with chips played by forecast value. Settings were chosen on 2022/23-2025/26. Six near-identical settings give:

- Past four seasons (used for tuning): mostly top 1-9%, worst top 15%.
- 2026/27 GW1-16 (kept for the final test): 974-1,014 points, median 1,004, about top 5%. The top-1% line was about 1,049.

The 2026/27 test has now been used, so further tuning against it would not be a fair test. Past-season replays know the final fixture calendar, including double gameweeks, which flatters them slightly.

History: put `SEASON-merged_gw.csv`, `-players_raw.csv`, `-fixtures.csv` and `-teams.csv` for 2021-22 to 2025-26 from github.com/vaastav/Fantasy-Premier-League in one folder, then:

    python3 learn.py HIST_DIR DATA_DIR ml.pkl
    python3 replay.py ml.pkl RANKS.json 2022-23,2023-24
    python3 live.py HIST_DIR DATA_DIR scouting/gwNN.json NN [squad.json]

**Limits**
- The backtest picked a fresh £100m team every week, which real transfer rules do not allow.
- Simulated top-1% chances are optimistic: rivals in the simulation make no transfers.
- Projections of 5+ points have run high (5.5 predicted, 4.9 actual, 71 cases, within noise).
- Start chances from scouts are judgement, not measured probabilities.
