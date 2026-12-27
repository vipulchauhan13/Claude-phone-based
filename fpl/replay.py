"""Replay whole seasons with the learned forecasts under real budget, transfer and chip rules.
usage: replay.py ML.pkl RANKS.json 'SEASONS,comma' ['{"option": value}' ...]"""
import sys, json, pickle, os, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np, highspy
from solver import QUOTA, XI

BASE = dict(hz=4, dec=.8, tv=1.0, bench=.12, thr=.8, pool=22, hit=4.0)


def optimise(Q, EP, weeks, budget, o, squad=None, sell=None, ft=0, chip=None):
    tot = {i: sum(EP[i][k] * o["dec"] ** n for n, k in enumerate(weeks)) for i in EP}; pool = set(squad or ())
    for pos in QUOTA:
        c = [i for i in EP if Q[i]["pos"] == pos]
        pool |= set(sorted(c, key=lambda i: -tot[i])[:o["pool"]]) | set(sorted(c, key=lambda i: (Q[i]["price"], -tot[i]))[:5]) | set(sorted(c, key=lambda i: -tot[i] / Q[i]["price"])[:8])
    I = sorted(pool); h = highspy.Highs(); h.setOptionValue("output_flag", False); h.setOptionValue("threads", 1); h.setOptionValue("mip_rel_gap", .002); h.setOptionValue("time_limit", 5.0)
    s = {i: h.addBinary() for i in I}; obj = 0
    for n, k in enumerate(weeks):
        x, c = {i: h.addBinary() for i in I}, {i: h.addBinary() for i in I}; b = 1 if chip == "bb" and n == 0 else o["bench"]; d = o["dec"] ** n
        for i in I:
            e = EP[i][k] * d; obj += e * b * s[i] + e * (1 - b) * x[i] + e * (2 if chip == "tc" and n == 0 else 1) * c[i]
            h.addConstr(x[i] <= s[i]); h.addConstr(c[i] <= x[i])
        h.addConstr(sum(x.values()) == 11); h.addConstr(sum(c.values()) == 1)
        for pos, (lo, hi) in XI.items():
            t = sum(x[i] for i in I if Q[i]["pos"] == pos); h.addConstr(t >= lo); h.addConstr(t <= hi)
    h.addConstr(sum(((sell or {}).get(i, Q[i]["price"])) * s[i] for i in I) <= budget)
    for pos, q in QUOTA.items(): h.addConstr(sum(s[i] for i in I if Q[i]["pos"] == pos) == q)
    for t in {Q[i]["team"] for i in I}: h.addConstr(sum(s[i] for i in I if Q[i]["team"] == t) <= 3)
    if squad:
        t = sum(s[i] for i in I if i not in squad); z = h.addVariable(lb=0); h.addConstr(z >= t - ft); obj -= (0 if chip == "wc" else o["tv"]) * t + (0 if chip == "wc" else o["hit"]) * z
    h.maximize(obj); return [i for i in I if h.val(s[i]) > .5], h.getObjectiveValue()


def xi_of(Q, EP, k, sq):
    e = lambda i: EP[i][k]; P = {p: sorted((j for j in sq if Q[j]["pos"] == p), key=lambda j: -e(j)) for p in QUOTA}
    c = [P[1][:1] + P[2][:d] + P[3][:m] + P[4][:10 - d - m] for d in range(3, 6) for m in range(2, 6) if 1 <= 10 - d - m <= 3]
    b = max(c, key=lambda x: sum(map(e, x))); return b, sorted(set(sq) - set(b), key=lambda i: -e(i)), sorted(b, key=lambda i: -e(i))[:2]


def real(Q, EP, g, sq, res, chip):
    r = {i: res.get((g, i), []) for i in sq}; pts = {i: sum(x[0] for x in v) for i, v in r.items()}; on = {i: any(x[1] for x in v) for i, v in r.items()}
    best, bench, (c, v) = xi_of(Q, EP, g, sq); xi = list(best)
    if chip == "bb": xi = list(sq)
    else:
        for i in best:
            if not on[i]:
                for b in bench:
                    t = [j for j in xi if j != i] + [b]; n = {q: sum(Q[j]["pos"] == q for j in t) for q in XI}
                    if on[b] and all(lo <= n[q] <= hi for q, (lo, hi) in XI.items()): xi = t; bench.remove(b); break
    k = c if on[c] else v; return sum(pts[i] for i in xi) + pts[k] * (2 if chip == "tc" else 1), Q[k]["name"]


def windows(s, last):
    """chip -> [(first week, last week)], by season rules. The 2024-25 manager chip is not used."""
    if s >= "2025-26": return {c: [(1 if c in ("bb", "tc") else 2, 19), (20, 38)] for c in ("wc", "fh", "bb", "tc")}
    return dict(wc=[(2, 19 if s != "2022-23" else 16), (20 if s != "2022-23" else 17, 38)], fh=[(2, 38)], bb=[(1, 38)], tc=[(1, 38)])


def play(a):
    s, o, path = a; o = {**BASE, **o}; D = pickle.load(open(path, "rb"))[s]; last = max(D["EP"]); left = {c: list(w) for c, w in windows(s, last).items()}
    cap = 5 if s >= "2024-25" else 2; bought, squad, bank, ft, tot, log, ever = {}, [], 0, 0, 0, [], {}
    for g in range(1, last + 1):
        Q, EP = dict(D["info"][g]), dict(D["EP"][g]); wk = [w for w in range(g, min(38, g + o["hz"] - 1) + 1)]
        if not any(k[0] == g for k in D["res"]) : ft = min(cap, ft + 1); log.append((g, 0, None, 0, "", tot)); continue
        ever.update(Q)
        for i in squad:
            if i not in Q: Q[i] = ever[i]; EP[i] = {k: 0.0 for k in range(g, g + 5)}
        pr = lambda i: Q[i]["price"]; sell = {i: bought[i] + (pr(i) - bought[i]) // 2 if pr(i) > bought[i] else pr(i) for i in squad}; W = bank + sum(sell.values()); chip, hit = None, 0
        if g == 1: new, _ = optimise(Q, EP, wk, 1000, o); W = 1000
        else:
            new, v0 = optimise(Q, EP, wk, W, o, squad, sell, 5 if s == "2022-23" and g == 17 else ft)
            val = {}; e = lambda i: EP[i][g]; b, bn, (c, _) = xi_of(Q, EP, g, new); opened = {c_: [w for w in ws if w[0] <= g <= w[1]] for c_, ws in left.items()}
            if opened["tc"]: val["tc"] = e(c)
            if opened["bb"]: val["bb"] = sum(map(e, bn))
            if opened["fh"]: f, _ = optimise(Q, EP, [g], W, o, sell=sell); fb, _, (fc, _) = xi_of(Q, EP, g, f); val["fh"] = sum(map(e, fb)) + e(fc) - sum(map(e, b)) - e(c)
            if opened["wc"]: w, v1 = optimise(Q, EP, wk, W, o, squad, sell, 0, "wc"); val["wc"] = v1 - v0
            # A chip is played when its forecast gain clears a bar that falls to zero as its window closes.
            need = dict(tc=9.0, bb=14.0, fh=14.0, wc=16.0); sc = {}
            n_left = sum(len(v) for v in opened.values())
            for c_, v in val.items():
                end = opened[c_][0][1]; span = end - opened[c_][0][0] + 1; room = end - g - (n_left - 1); fr = max(0, min(1, room / (.6 * span)))
                sc[c_] = v / (need[c_] * o["thr"] * (.35 + .65 * fr)) if room > 0 else 5 + v / need[c_]
            if g > 2 and sc and max(sc.values()) >= 1:
                chip = max(sc, key=sc.get); left[chip].remove(opened[chip][0])
                if chip == "wc": new = w
                elif chip == "bb": new, _ = optimise(Q, EP, wk, W, o, squad, sell, ft, "bb")
            t = len(set(new) - set(squad))
            if chip not in ("wc", "fh"): free = 15 if s == "2022-23" and g == 17 else ft; hit = 4 * max(0, t - free); ft = max(0, ft - t)
        if chip == "fh": sq = f
        else:
            bank = W - sum(sell.get(i, pr(i)) for i in new); bought = {i: bought[i] if i in bought else pr(i) for i in new}; squad = sq = new
        assert bank >= 0 and len(sq) == 15
        p, c = real(Q, EP, g, sq, D["res"], chip); tot += p - hit
        if g > 1: ft = min(cap, ft + 1)
        else: ft = 1
        if s == "2025-26" and g == 15: ft = 5
        log.append((g, p - hit, chip, hit, c, tot))
    return s, o, tot, log


if __name__ == "__main__":
    path, ranks, ss = sys.argv[1], json.load(open(sys.argv[2])), sys.argv[3].split(","); opts = [json.loads(x) for x in sys.argv[4:]] or [{}]; t0 = time.time()
    with ProcessPoolExecutor(os.cpu_count()) as x: R = list(x.map(play, [(s, o, path) for o in opts for s in ss]))
    for k, o in enumerate(opts):
        line, q = [], []
        for s, _, tot, log in R[k * len(ss):(k + 1) * len(ss)]:
            v = sorted(ranks[s.replace("-", "/")]); r = float(np.exp(np.interp(tot, [a for a, _ in v], [np.log(b) for _, b in v]))); n = max(b for _, b in v); q.append(100 * r / n); line.append(f"{s} {tot} top {100*r/n:.1f}%")
            if len(opts) == 1: print(s, [(l[0], l[1], l[2]) for l in log if l[2]], "hits", sum(l[3] for l in log), [l[1] for l in log])
        print(o, "|", " | ".join(line), "| mean pts %.0f" % np.mean([r[2] for r in R[k * len(ss):(k + 1) * len(ss)]]))
    print(round(time.time() - t0), "s")
