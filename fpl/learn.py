"""Learned points forecasts. Every feature is known at the deadline: past matches, price, ownership, transfers so far.
usage: learn.py HIST_DIR DATA_DIR OUT.pkl   (HIST_DIR: vaastav season CSVs named 2024-25-merged_gw.csv etc.)"""
import sys, json, math, pickle
from collections import defaultdict
from pathlib import Path
import numpy as np, pandas as pd

LIVE = None      # set to the next gameweek to forecast from the latest results; None keeps the fixed GW1-16 test
SEASONS = ["2021-22", "2022-23", "2023-24", "2024-25", "2025-26", "2026-27"]   # first is warm-up only, last is the final test
POS = {"GK": 1, "GKP": 1, "DEF": 2, "MID": 3, "FWD": 4}
COL = dict(total_points="pts", minutes="min", starts="start", expected_goals="xg", expected_assists="xa", expected_goals_conceded="xgc",
           saves="sv", bonus="bonus", bps="bps", ict_index="ict", defensive_contribution="dc", goals_scored="g", assists="a", value="price",
           selected="sel", transfers_balance="net")


def season(s, H, D):
    """rows (one per player per fixture), fixture list, both keyed by stable player code and team name."""
    if s != SEASONS[-1]:
        d = pd.read_csv(f"{H}/{s}-merged_gw.csv", on_bad_lines="skip", low_memory=False); d = d[d.position.isin(POS)].copy()
        raw = pd.read_csv(f"{H}/{s}-players_raw.csv"); d["code"] = d.element.map(dict(zip(raw.id, raw.code))); d["pos"] = d.position.map(POS); d["gw"] = d.GW
        T = pd.read_csv(f"{H}/{s}-teams.csv"); N = dict(zip(T.id, T.name)); F = pd.read_csv(f"{H}/{s}-fixtures.csv").to_dict("records")
        d["name"] = d.name
    else:
        b = json.load(open(f"{D}/bootstrap-static.json")); N = {t["id"]: t["name"] for t in b["teams"]}; F = json.load(open(f"{D}/fixtures.json")); L = []; fx0 = {x["id"]: x for x in F}
        for p in b["elements"]:
            for h in json.load(open(f"{D}/el/{p['id']}.json"))["history"]:
                f = fx0[h["fixture"]] if LIVE else None
                if (f["finished"] or f["finished_provisional"]) if LIVE else h["round"] <= 16: L.append(dict(h, code=p["code"], pos=p["element_type"], gw=h["round"], name=p["web_name"]))
        d = pd.DataFrame(L)
    fx = {f["id"]: f for f in F}
    if "expected_goals" not in d: d["expected_goals"], d["expected_assists"], d["expected_goals_conceded"], d["starts"] = d.goals_scored * .9, d.assists * .8, d.goals_conceded, (d.minutes >= 60) * 1
    if "defensive_contribution" not in d: d["defensive_contribution"] = 0
    d = d.rename(columns=COL).drop_duplicates(["code", "fixture"]); d["home"] = d.was_home.astype(str) == "True"
    d["team"] = [N[fx[f]["team_h"] if h else fx[f]["team_a"]] for f, h in zip(d.fixture, d.home)]; d["opp"] = [N[fx[f]["team_a"] if h else fx[f]["team_h"]] for f, h in zip(d.fixture, d.home)]
    d["dch"] = ((d.pos == 2) & (d.dc >= 10)) | ((d.pos > 2) & (d.dc >= 12)); d["dch"] = d.dch * 1.0
    d["base"] = d.pts - (2 * d.dch if s >= "2025-26" else 0)
    for c in list(COL.values()): d[c] = pd.to_numeric(d[c], errors="coerce").fillna(0)
    fl = [(int(f["event"]), N[f["team_h"]], N[f["team_a"]]) for f in F if f["event"] == f["event"] and f["event"]]
    keep = ["code", "name", "gw", "pos", "team", "opp", "home", "fixture", "base", "dch"] + list(COL.values())
    return d[keep], fl


MF = ["base", "min", "start", "xg", "xa", "xgc", "sv", "bonus", "bps", "ict", "dch"]
HLS = (2.0, 6.0, 20.0)


def snapshots(H, D):
    """state as of each deadline -> S[season][gw][code] = dict(pos, team, price, name, f=[...]); team ratings; results."""
    num = {}; den = {}; last = {}; ts = defaultdict(lambda: [1.15 * 4, 1.65 * 4, 4.0]); out = {}
    for s in SEASONS:
        d, fl = season(s, H, D); gws = sorted(d.gw.unique()); S = {}; info = {}; teams = {t for _, h, a in fl for t in (h, a)}
        for c in den: num[c] *= .5; den[c] = den[c] * .5; last[c] = last[c][-6:]
        for t in list(ts): ts[t] = [v * .5 for v in ts[t]] if t in teams else [1.15 * 4, 1.65 * 4, 4.0]
        start = {}; by = dict(tuple(d.groupby("gw"))); prev = {}
        for g in range(1, (LIVE if LIVE and s == SEASONS[-1] else gws[-1]) + 1):
            cur = by.get(g); now = {}
            if cur is not None:
                tm = cur.drop_duplicates("code").sel.sum() / 15
                for r in cur.drop_duplicates("code").itertuples(): info[r.code] = dict(pos=r.pos, team=r.team, price=int(r.price), name=r.name, sel=r.sel / max(tm, 1), net=r.net / max(tm, 1), seen=g); start.setdefault(r.code, r.price)
            if LIVE == g and s == SEASONS[-1]:
                b = json.load(open(f"{D}/bootstrap-static.json")); N = {t["id"]: t["name"] for t in b["teams"]}
                for p in b["elements"]:
                    info[p["code"]] = dict(pos=p["element_type"], team=N[p["team"]], price=p["now_cost"], name=p["web_name"], sel=float(p["selected_by_percent"]) / 100, net=(p["transfers_in_event"] - p["transfers_out_event"]) / b["total_players"], seen=g); start.setdefault(p["code"], p["now_cost"] - p["cost_change_start"])
            for c, p in info.items():
                if g - p["seen"] > 4: continue
                n, w = num.get(c, np.zeros((3, len(MF)))), den.get(c, np.zeros(3)); m = n / np.maximum(w, .3)[:, None]; l = last.get(c, [])
                fresh = p["seen"] == g; net = p["net"] if fresh else 0
                f = list(m.ravel()) + list(w) + [p["price"], p["price"] - start[c], math.log(p["sel"] + 1e-5), net, net / (p["sel"] + 3e-4), g, sum(l[-1:]), sum(l[-2:]), sum(l[-4:]), len(l)]
                f += [(n[2, 3] + .08 * 3) / (n[2, 1] / 90 + 3), (n[2, 4] + .06 * 3) / (n[2, 1] / 90 + 3)]
                now[c] = dict(pos=p["pos"], team=p["team"], price=p["price"], name=p["name"], f=f, dch=(m[2, 10] * w[2] + .1) / (w[2] + 1))
            S[g] = (now, {t: (ts[t][0] / ts[t][2], ts[t][1] / ts[t][2]) for t in teams})
            if cur is not None:
                for r in cur.itertuples():
                    n, w = num.setdefault(r.code, np.zeros((3, len(MF)))), den.setdefault(r.code, np.zeros(3)); v = np.array([getattr(r, k) for k in MF], float)
                    for j, hl in enumerate(HLS): k = .5 ** (1 / hl); n[j] = n[j] * k + v; w[j] = w[j] * k + 1
                    last.setdefault(r.code, []).append(int(r.min >= 60))
                t = cur.groupby(["fixture", "team", "opp"]).agg(x=("xg", "sum"), g=("g", "sum")).reset_index(); k = .5 ** (1 / 10)
                val = {(r.fixture, r.team): .7 * r.x + .3 * r.g for r in t.itertuples()}
                for r in t.itertuples():
                    a, o = val[r.fixture, r.team], val.get((r.fixture, r.opp), 1.4); q = ts[r.team]; ts[r.team] = [q[0] * k + a, q[1] * k + o, q[2] * k + 1]
        res = defaultdict(list)
        for r in d.itertuples(): res[r.gw, r.code].append((r.pts, r.min, r.team, r.opp, r.home, r.base))
        out[s] = dict(S=S, fl=fl, res=dict(res), dc=s >= "2025-26")
    return out


def row(p, T, opp, home): a, b = T[p["team"]], T[opp]; return p["f"] + [p["pos"], a[0], a[1], b[0], b[1], home * 1.0, a[0] * b[1], a[1] * b[0]]


def matrix(o, h):
    X, y = [], []
    for g, (now, T) in o["S"].items():
        for c, p in now.items():
            for pts, mn, tm, opp, home, base in o["res"].get((g + h, c), []):
                if p["f"][33 + 2] > math.log(1e-4) or p["f"][34 + 2 + 4]: X.append(row(p, T, opp, home)); y.append(base)
    return np.array(X), np.array(y)


def forecast(o, models, hz=5):
    """EP[g][code][week]; double gameweeks add up, blanks are zero."""
    EP = {}
    for g, (now, T) in o["S"].items():
        ep = {c: {w: 0.0 for w in range(g, g + hz)} for c in now}
        for k in range(hz):
            X, id_ = [], []
            for w, th, ta in o["fl"]:
                if w == g + k:
                    for c, p in now.items():
                        if p["team"] in (th, ta): X.append(row(p, T, ta if p["team"] == th else th, p["team"] == th)); id_.append(c)
            if X:
                for c, v in zip(id_, models[min(k, 1)](np.array(X))): ep[c][g + k] += v + (2 * now[c]["dch"] if o["dc"] else 0)
        EP[g] = ep
    return EP


def fit(data, seasons):
    from sklearn.ensemble import HistGradientBoostingRegressor as G
    ms = []
    for h in ((0,), (1, 3)):
        Z = [matrix(data[s], k) for s in seasons for k in h]; X, y = np.vstack([z[0] for z in Z]), np.concatenate([z[1] for z in Z])
        gs = [G(max_iter=220, learning_rate=.035, max_leaf_nodes=12, min_samples_leaf=150, l2_regularization=20, max_features=.4, random_state=i).fit(X, y) for i in range(3)]
        ms.append(lambda A, gs=gs: np.mean([m.predict(A) for m in gs], 0))
    return ms


if __name__ == "__main__":
    import time; t0 = time.time(); H, D, out = sys.argv[1:4]; data = snapshots(H, D); print("features", round(time.time() - t0)); dev = SEASONS[1:5]; P = {}
    for s in SEASONS[1:]:
        M = fit(data, [x for x in dev if x != s]); P[s] = dict(EP=forecast(data[s], M), info={g: {c: {k: p[k] for k in ("pos", "team", "price", "name")} for c, p in v[0].items()} for g, v in data[s]["S"].items()}, res=data[s]["res"], fl=data[s]["fl"])
        e, a, f = [], [], []
        for g, ep in P[s]["EP"].items():
            for c in ep:
                r = data[s]["res"].get((g, c))
                if r and sum(data[s]["S"][g][0][c]["f"][-4:-3]) >= 3: e.append(ep[c][g]); a.append(sum(x[0] for x in r)); f.append(data[s]["S"][g][0][c]["f"][0])
        e, a, f = map(np.array, (e, a, f)); print(s, len(e), "corr model %.3f form %.3f" % (np.corrcoef(e, a)[0, 1], np.corrcoef(f, a)[0, 1]), "mean pred %.2f act %.2f" % (e.mean(), a.mean()), round(time.time() - t0), flush=True)
    pickle.dump(P, open(out, "wb"))
