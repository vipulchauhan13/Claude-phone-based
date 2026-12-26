"""Walk-forward test: rebuild the model before each past gameweek, then score it on what happened.
usage: backtest.py DATA_DIR"""
import sys, glob, json, copy
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from model import load, Model
from solver import solve

D = sys.argv[1]
boot, fixtures, P, rows = load(D)


def corr(a, b):
    r = lambda v: np.argsort(np.argsort(v)); return np.corrcoef(r(a), r(b))[0, 1]


def one(g):
    M = Model(P, rows, g)
    now = {r["pid"]: r for r in rows if r["gw"] == g}
    past = {}
    for r in rows:
        if r["gw"] < g: past.setdefault(r["pid"], []).append(r)
    Q = copy.deepcopy(P); ep, form, act = {}, {}, {}
    for i, r in now.items():
        Q[i].update(price=r["price"], team=r["team"]); M.P = Q
        ep[i] = M.ep(i, r["opp"], r["home"]); form[i] = np.mean([x["pts"] for x in past.get(i, [])[-4:]] or [0]); act[i] = r["pts"]
    likely = [i for i in ep if M.R[i]["pst"] > .6]
    v = lambda d: np.array([d[i] for i in likely])
    out = [g, len(likely), v(ep).mean(), v(act).mean(), np.sqrt(np.mean((v(ep) - v(act)) ** 2)),
           np.sqrt(np.mean((v(form) - v(act)) ** 2)), corr(v(ep), v(act)), corr(v(form), v(act))]
    top = lambda e: {i: {g: e[i]} for i in sorted(e, key=lambda i: -e[i])[:170] + sorted(e, key=lambda i: Q[i]["price"])[:60]}
    mins = {i: r["min"] for i, r in now.items()}
    for e in (ep, form):
        r = solve(Q, top(e), [g]); xi, bench = list(r["xi"][g]), sorted(set(r["squad"]) - set(r["xi"][g]), key=lambda i: -e[i])
        cap = r["cap"][g]
        if not mins[cap]: cap = max((i for i in xi if mins[i]), key=lambda i: e[i])
        # simple auto-subs: same position first, else any outfielder keeping 3 DEF / 1 FWD
        for i in [i for i in xi if not mins[i]]:
            for b in bench:
                t = [j for j in xi if j != i] + [b]; n = [sum(Q[j]["pos"] == q for j in t) for q in (1, 2, 3, 4)]
                if mins[b] and n[0] == 1 and n[1] >= 3 and n[2] >= 2 and n[3] >= 1: xi = t; bench.remove(b); break
        out.append(sum(act[i] for i in xi) + act[cap])
    return out


if __name__ == "__main__":
    field = {}
    for f in glob.glob(D + "/mg/*.json"):
        for h in json.load(open(f))["hist"]: field.setdefault(h[0], []).append(h[1])
    with ProcessPoolExecutor(4) as x: R = list(x.map(one, range(5, 17)))
    print("GW  n   pred act | RMSE model form | rankcorr model form | squad model form | field mean p99 | model pctile")
    for r in R:
        F = np.array(field[r[0]]); r += [F.mean(), np.percentile(F, 99), (F < r[8]).mean() * 100]
        print(f"{r[0]:2d} {r[1]:3d} {r[2]:5.2f} {r[3]:5.2f} | {r[4]:.2f} {r[5]:.2f} | {r[6]:.3f} {r[7]:.3f} | {r[8]:3d} {r[9]:3d} | {r[10]:.1f} {r[11]:.0f} | {r[12]:.1f}")
    print("MEAN", np.round(np.mean(R, 0), 3))
