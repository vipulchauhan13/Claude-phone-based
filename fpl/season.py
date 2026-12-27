"""Replay the season from GW1 under real transfer, price and chip rules, using only data known at each deadline.
usage: season.py DATA_DIR [runs=24]     Chip weeks vary by run, fixed in advance, so no run is chosen with hindsight."""
import sys, copy, json, glob, random, os
from concurrent.futures import ProcessPoolExecutor
import numpy as np, pulp
from model import load, Model
from solver import QUOTA, XI
D = sys.argv[1]; N = int(sys.argv[2]) if len(sys.argv) > 2 else 24
LAST, HZ, DEC = 16, 4, .85
boot, fixtures, P0, rows = load(D)
at = {}
for r in rows: at.setdefault(r["gw"], {}).setdefault(r["pid"], []).append(r)
# Pre-season view: last season's points and what the starting price implies.
fit = {}
for pos in QUOTA:
    h = [p["past"] for p in P0.values() if p["pos"] == pos and p["past"]]
    fit[pos] = np.polyfit([x["start_cost"] for x in h], [x["total_points"] / 38 for x in h], 1)


def project(g):
    """EP[player][week] and player table as known at the deadline of gameweek g."""
    Q = copy.deepcopy({i: P0[i] for i in at[g]})
    for i in Q: Q[i].update(price=at[g][i][0]["price"], team=at[g][i][0]["team"])
    pre = {}
    for i, p in Q.items():
        e = max(.3, np.polyval(fit[p["pos"]], p["price"])); pre[i] = .5 * e + .5 * p["past"]["total_points"] / 38 if p["past"] else .6 * e
    weeks = [w for w in range(g, g + HZ)]; w = min(1, (g - 1) / 5)
    M = Model(Q, [r for r in rows if r["pid"] in Q], g) if g > 1 else None
    EP = {i: {k: (1 - w) * pre[i] for k in weeks} for i in Q}
    if M:
        for f in fixtures:
            if f["event"] in weeks:
                for i, p in Q.items():
                    if p["team"] in (f["team_h"], f["team_a"]):
                        h = p["team"] == f["team_h"]; EP[i][f["event"]] += w * M.ep(i, f["team_a"] if h else f["team_h"], h)
    return Q, EP


def pick(Q, EP, weeks, budget, squad=None, sell=None, ft=0, chip=None):
    tot = {i: sum(EP[i][k] for k in weeks) for i in EP}; pool = set(squad or ())
    for pos in QUOTA:
        c = [i for i in EP if Q[i]["pos"] == pos]
        pool |= set(sorted(c, key=lambda i: -tot[i])[:24]) | set(sorted(c, key=lambda i: (Q[i]["price"], -tot[i]))[:5]) | set(sorted(c, key=lambda i: -tot[i] / Q[i]["price"])[:10])
    I = sorted(pool); m = pulp.LpProblem("s", pulp.LpMaximize); V = lambda n: pulp.LpVariable.dicts(n, [(i, k) for i in I for k in weeks], cat="Binary")
    s, x, c = pulp.LpVariable.dicts("s", I, cat="Binary"), V("x"), V("c"); obj = []
    for n, k in enumerate(weeks):
        b = 1 if chip == "bb" and n == 0 else .1
        for i in I:
            e = EP[i][k] * DEC ** n; obj += [e * b * s[i], e * (1 - b) * x[i, k], e * (2 if chip == "tc" and n == 0 else 1) * c[i, k]]
            m += x[i, k] <= s[i]; m += c[i, k] <= x[i, k]
        m += pulp.lpSum(x[i, k] for i in I) == 11; m += pulp.lpSum(c[i, k] for i in I) == 1
        for pos, (lo, hi) in XI.items():
            t = pulp.lpSum(x[i, k] for i in I if Q[i]["pos"] == pos); m += t >= lo; m += t <= hi
    cost = {i: (sell[i] if sell and i in sell else Q[i]["price"]) for i in I}
    m += pulp.lpSum(cost[i] * s[i] for i in I) <= budget
    for pos, q in QUOTA.items(): m += pulp.lpSum(s[i] for i in I if Q[i]["pos"] == pos) == q
    for t in {Q[i]["team"] for i in I}: m += pulp.lpSum(s[i] for i in I if Q[i]["team"] == t) <= 3
    if squad:   # each transfer must be worth ~1 point (value of saving it); beyond the free ones it costs 4 more
        t = pulp.lpSum(s[i] for i in I if i not in squad); h = pulp.LpVariable("h", 0); m += h >= t - ft; obj += [-1.0 * t, -4 * h]
    m += pulp.lpSum(obj); m.solve(pulp.PULP_CBC_CMD(msg=0, timeLimit=6, gapRel=.003, threads=1))
    return [i for i in I if s[i].value() and s[i].value() > .5]


def points(Q, EP, g, squad, chip):
    e = lambda i: EP[i][g]; pts = {i: sum(r["pts"] for r in at[g][i]) for i in squad}; on = {i: any(r["min"] for r in at[g][i]) for i in squad}
    best = None                                              # best legal XI by forecast, never by result
    for d in range(3, 6):
        for mi in range(2, 6):
            fw = 10 - d - mi
            if 1 <= fw <= 3:
                x = [i for pos, n in ((1, 1), (2, d), (3, mi), (4, fw)) for i in sorted((j for j in squad if Q[j]["pos"] == pos), key=lambda j: -e(j))[:n]]
                if best is None or sum(map(e, x)) > sum(map(e, best)): best = x
    cap, vice = sorted(best, key=lambda i: -e(i))[:2]; k = cap if on[cap] else vice
    bench = sorted(set(squad) - set(best), key=lambda i: -e(i)); xi = list(best)
    if chip == "bb": xi = list(squad)
    else:
        for i in best:
            if on[i]: continue
            for b in bench:
                t = [j for j in xi if j != i] + [b]; n = {q: sum(Q[j]["pos"] == q for j in t) for q in XI}
                if on[b] and all(lo <= n[q] <= hi for q, (lo, hi) in XI.items()): xi = t; bench.remove(b); break
    return sum(pts[i] for i in xi) + pts[k] * (2 if chip == "tc" else 1), k


def run(a):
    seed, PR = a; rnd = random.Random(seed); log = []
    # Pre-committed plan. Wildcard once some data exists; the other three in different random weeks.
    wc = rnd.randint(4, 9); w = rnd.sample([k for k in range(3, LAST + 1) if k != wc], 3); plan = {wc: "wc", w[0]: "bb", w[1]: "tc", w[2]: "fh"}
    if seed < 0: plan = {}
    squad, bought, bank, ft, tot = [], {}, 0, 0, 0
    for g in range(1, LAST + 1):
        Q, EP = PR[g]; weeks = list(range(g, g + HZ)); chip = plan.get(g); hit = 0
        price = lambda i: Q[i]["price"] if i in Q else at[max(k for k in at if k < g and i in at[k])][i][0]["price"]
        for i in squad:
            if i not in Q: Q = {**Q, i: {**P0[i], "price": price(i)}}; EP = {**EP, i: {k: 0 for k in weeks}}; at[g].setdefault(i, [])
        sell = {i: bought[i] + (price(i) - bought[i]) // 2 if price(i) > bought[i] else price(i) for i in squad}; wealth = bank + sum(sell.values())
        if g == 1: new = pick(Q, EP, weeks, 1000); bank = 1000 - sum(Q[i]["price"] for i in new); bought = {i: Q[i]["price"] for i in new}; squad = new; play = squad; ft = 0
        elif chip == "fh": play = pick(Q, EP, [g], wealth, sell=sell)
        else:
            new = pick(Q, EP, weeks, wealth, squad=None if chip == "wc" else squad, sell=sell, ft=ft, chip=chip)
            t = [i for i in new if i not in squad]
            if chip != "wc": hit = 4 * max(0, len(t) - ft); ft = max(0, ft - len(t))
            bank = wealth - sum(sell.get(i, Q[i]["price"]) for i in new); bought = {i: bought.get(i, Q[i]["price"]) if i in squad else Q[i]["price"] for i in new}; squad = play = new
        assert bank >= 0 and len(play) == 15
        s, k = points(Q, EP, g, play, chip); tot += s - hit; ft = min(5, ft + 1); log.append((g, s - hit, chip, hit, P0[k]["name"], tot))
    return seed, tot, plan, log


if __name__ == "__main__":
    with ProcessPoolExecutor(os.cpu_count()) as x:
        PR = dict(zip(range(1, LAST + 1), x.map(project, range(1, LAST + 1))))
        R = list(x.map(run, [(s, PR) for s in [-1] + list(range(N))]))
    pr = sorted((h[3], h[6]) for f in glob.glob(D + "/mg/*.json") for h in json.load(open(f))["hist"] if h[0] == LAST and len(h) > 6 and h[6])
    rank = lambda t: int(np.interp(t, [a for a, _ in pr], [b for _, b in pr]))
    for s, t, plan, log in R: print("no chips" if s < 0 else f"run {s:2d}", t, f"rank ~{rank(t):,}", plan, "hits", sum(l[3] for l in log), [l[1] for l in log])
    T = np.array([r[1] for r in R[1:]]); print("sample managers", len(pr), "median", np.median([a for a, _ in pr]), "best sampled", pr[-1])
    for q in (10, 25, 50, 75, 90): v = np.percentile(T, q); print(f"P{q}: {v:.0f} rank ~{rank(v):,}")
    print("mean", T.mean(), "min", T.min(), rank(T.min()), "max", T.max(), rank(T.max())); print(R[1][3])
