"""Expected-points model for Fantasy Premier League, built from official FPL data only.

Every projection "as of GW g" uses matches from gameweeks < g, so backtests are honest.
"""
import json, math
from collections import defaultdict
from pathlib import Path
import numpy as np

GOAL = {1: 10, 2: 6, 3: 5, 4: 4}
CS = {1: 4, 2: 4, 3: 1, 4: 0}
DC_NEED = {1: 999, 2: 10, 3: 12, 4: 12}


def load(d):
    d = Path(d)
    boot = json.loads((d / "bootstrap-static.json").read_text())
    fixtures = json.loads((d / "fixtures.json").read_text())
    fx = {f["id"]: f for f in fixtures}
    players, rows = {}, []
    for p in boot["elements"]:
        s = json.loads((d / "el" / f"{p['id']}.json").read_text())
        past = [h for h in s["history_past"] if h["minutes"] >= 450][-1:]
        players[p["id"]] = dict(id=p["id"], name=p["web_name"], pos=p["element_type"], team=p["team"],
            price=p["now_cost"], status=p["status"], chance=p["chance_of_playing_next_round"],
            news=p["news"], own=float(p["selected_by_percent"]), pens=p["penalties_order"],
            past=past[0] if past else None, total=p["total_points"], form=float(p["form"]))
        for h in s["history"]:
            f = fx[h["fixture"]]
            if not (f["finished"] or f["finished_provisional"]):
                continue
            rows.append(dict(pid=p["id"], gw=h["round"], fix=h["fixture"], home=h["was_home"],
                team=f["team_h"] if h["was_home"] else f["team_a"], opp=h["opponent_team"],
                min=h["minutes"], start=h["starts"], xg=float(h["expected_goals"]), xa=float(h["expected_assists"]),
                g=h["goals_scored"], a=h["assists"], dc=h["defensive_contribution"], sv=h["saves"], bonus=h["bonus"],
                yc=h["yellow_cards"], rc=h["red_cards"], pts=h["total_points"], price=h["value"],
                gf=f["team_h_score"] if h["was_home"] else f["team_a_score"],
                ga=f["team_a_score"] if h["was_home"] else f["team_h_score"]))
    return boot, fixtures, players, rows


class Model:
    def __init__(self, players, rows, gw, half_life=8.0, k=5.0, min_hl=3.0, past_w=0.2, xg_mix=0.7):
        self.P, self.gw = players, gw
        rows = [r for r in rows if r["gw"] < gw]
        self._teams(rows, half_life, xg_mix)
        self._players(rows, half_life, k, min_hl, past_w)

    def _teams(self, rows, hl, mix):
        m = defaultdict(lambda: [0.0, None])
        for r in rows:
            key = (r["fix"], r["team"])
            m[key][0] += r["xg"]
            m[key][1] = r
        M = [(r["team"], r["opp"], r["home"], mix * x + (1 - mix) * r["gf"], .5 ** ((self.gw - r["gw"]) / hl))
             for x, r in m.values()]
        self.mu = np.average([x[3] for x in M], weights=[x[4] for x in M])
        h = np.average([x[3] for x in M if x[2]], weights=[x[4] for x in M if x[2]])
        self.hadv = math.sqrt((h + 1.4) / (2 * self.mu - h + 1.4)) if len(M) > 40 else 1.08
        T = {x[0] for x in M}
        self.att, self.dfn = defaultdict(lambda: 1.0), defaultdict(lambda: 1.0)
        for _ in range(30):
            for own, other, idx in ((self.att, self.dfn, 0), (self.dfn, self.att, 1)):
                num, den = defaultdict(lambda: 3.0), defaultdict(lambda: 3.0)  # shrink to average
                for x in M:
                    e = self.mu * other[x[1 - idx]] * (self.hadv if x[2] else 1 / self.hadv)
                    num[x[idx]] += x[4] * x[3] / self.mu
                    den[x[idx]] += x[4] * e / self.mu
                for t in T:
                    own[t] = num[t] / den[t]

    def lam(self, team, opp, home):
        return self.mu * self.att[team] * self.dfn[opp] * (self.hadv if home else 1 / self.hadv)

    def _players(self, rows, hl, k, mhl, past_w):
        by = defaultdict(list)
        for r in rows:
            by[r["pid"]].append(r)
        tot = lambda f: sum(f(r) for r in rows)
        self.g_cal = tot(lambda r: r["g"]) / max(1, tot(lambda r: r["xg"]))
        self.a_cal = tot(lambda r: r["a"]) / max(1, tot(lambda r: r["xa"]))
        feats = ("xg", "xa", "sv", "bonus", "yc", "dchit")
        val = lambda r, f, pos: (r["dc"] >= DC_NEED[pos]) * 1.0 if f == "dchit" else r[f]
        # Position prior as a function of price, fitted on the data seen so far.
        self.prior = {}
        for pos in (1, 2, 3, 4):
            rs = [r for r in rows if self.P[r["pid"]]["pos"] == pos and r["min"] >= 30]
            w = np.array([r["min"] / 90 for r in rs]); x = np.array([r["price"] / 10 for r in rs])
            for f in feats:
                y = np.array([val(r, f, pos) for r in rs]) / np.maximum(w, .5)
                b, a = np.polyfit(x, y, 1, w=np.sqrt(w)) if f in ("xg", "xa", "bonus") else (0, np.average(y, weights=w))
                self.prior[pos, f] = (a, b, y.mean())
        self.R = {}
        for pid, p in self.P.items():
            rs, pos = by.get(pid, []), p["pos"]
            price = rs[-1]["price"] if rs else p["price"]
            rate = {}
            for f in feats:
                a, b, mean = self.prior[pos, f]
                num = k * max(a + b * price / 10, .15 * mean); den = k
                if p["past"] and f in ("xg", "xa", "sv", "bonus", "yc"):
                    key = dict(xg="expected_goals", xa="expected_assists", sv="saves", bonus="bonus", yc="yellow_cards")[f]
                    n = past_w * p["past"]["minutes"] / 90
                    num += n * float(p["past"][key]) / (p["past"]["minutes"] / 90); den += n
                for r in rs:
                    if not r["min"]: continue
                    w = .5 ** ((self.gw - r["gw"]) / (hl * 1.5))
                    adj = self.lam(r["team"], r["opp"], r["home"]) / (self.mu * self.att[r["team"]]) if f in ("xg", "xa") else 1
                    num += w * val(r, f, pos); den += w * adj * r["min"] / 90
                rate[f] = num / den
            last = rs[-12:]
            # Early-season prior of .3 starts fades quickly once real line-ups exist.
            w = [.5 ** ((self.gw - r["gw"]) / mhl) for r in last]; W = sum(w)
            pst = (sum(a * r["start"] for a, r in zip(w, last)) + .3 * .4) / (W + .4)
            S = [(a, r["min"]) for a, r in zip(w, last) if r["start"]]
            mst = (sum(a * m for a, m in S) + 78 * .7) / (sum(a for a, _ in S) + .7)
            ns = [(a, r["min"]) for a, r in zip(w, last) if not r["start"]]
            sub = (sum(a * (m > 0) for a, m in ns) + .2 * .5) / (sum(a for a, _ in ns) + .5)
            self.R[pid] = dict(rate, pst=pst, mst=mst, sub=sub)

    def params(self, pid, opp, home, pst=None):
        p, r = self.P[pid], self.R[pid]
        lf, la = self.lam(p["team"], opp, home), self.lam(opp, p["team"], not home)
        s = r["pst"] if pst is None else pst
        return dict(lf=lf, la=la, pst=s, mst=r["mst"], sub=(1 - s) * r["sub"], scale=lf / (self.mu * self.att[p["team"]]))

    def ep(self, pid, opp, home, pst=None):
        p, r = self.P[pid], self.R[pid]; q = self.params(pid, opp, home, pst); pos = p["pos"]
        p60 = q["pst"] * min(.97, max(.5, (q["mst"] - 35) / 48))
        m90 = (q["pst"] * q["mst"] + q["sub"] * 20) / 90
        att = m90 * q["scale"] * (r["xg"] * self.g_cal * GOAL[pos] + r["xa"] * self.a_cal * 3)
        d = p60 * math.exp(-q["la"]) * CS[pos]
        if pos <= 2:
            la = q["la"]; odd = (1 - math.exp(-2 * la)) / 2
            d -= m90 * (la - odd) / 2                # E[floor(goals/2)] for a Poisson
        sv = m90 * r["sv"] * (q["la"] / self.mu) ** .5
        d += max(0, sv / 3 - .3 * m90) if pos == 1 else 0
        return (q["pst"] + p60 + q["sub"] + att + d + 2 * r["dchit"] * m90 + r["bonus"] * m90 * (.5 + .5 * q["scale"]) - r["yc"] * m90)
