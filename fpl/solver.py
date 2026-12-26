"""Exact squad selection by integer programming (15 players, 3 per club, legal XI, captain, chips)."""
import pulp

QUOTA = {1: 2, 2: 5, 3: 5, 4: 3}
XI = {1: (1, 1), 2: (3, 5), 3: (2, 5), 4: (1, 3)}


def solve(P, EP, gws, budget=1000, decay=.88, bench=.12, chips=None, lock=(), ban=(), time_limit=25):
    """EP[pid][gw] -> expected points. chips: {gw: 'bb' | 'tc'}."""
    chips = chips or {}
    m = pulp.LpProblem("fpl", pulp.LpMaximize)
    I = [i for i in EP if i not in ban]
    b = lambda n: pulp.LpVariable.dicts(n, [(i, g) for i in I for g in gws], cat="Binary")
    s = pulp.LpVariable.dicts("s", I, cat="Binary"); x, c = b("x"), b("c")
    obj = []
    for n, g in enumerate(gws):
        w, chip = decay ** n, chips.get(g)
        bw = 1 if chip == "bb" else bench
        for i in I:
            e = EP[i][g] * w
            obj.append(e * bw * s[i] + e * (1 - bw) * x[i, g] + e * (2 if chip == "tc" else 1) * c[i, g])
            m += x[i, g] <= s[i]; m += c[i, g] <= x[i, g]
        m += pulp.lpSum(x[i, g] for i in I) == 11; m += pulp.lpSum(c[i, g] for i in I) == 1
        for pos, (lo, hi) in XI.items():
            t = pulp.lpSum(x[i, g] for i in I if P[i]["pos"] == pos); m += t >= lo; m += t <= hi
    m += pulp.lpSum(obj)
    m += pulp.lpSum(P[i]["price"] * s[i] for i in I) <= budget
    for pos, n in QUOTA.items(): m += pulp.lpSum(s[i] for i in I if P[i]["pos"] == pos) == n
    for t in {P[i]["team"] for i in I}: m += pulp.lpSum(s[i] for i in I if P[i]["team"] == t) <= 3
    for i in lock: m += s[i] == 1
    m.solve(pulp.PULP_CBC_CMD(msg=0, timeLimit=time_limit, gapRel=.0005, threads=2))
    on = lambda v: v.value() and v.value() > .5
    return dict(obj=pulp.value(m.objective), squad=[i for i in I if on(s[i])],
                xi={g: [i for i in I if on(x[i, g])] for g in gws}, cap={g: next(i for i in I if on(c[i, g])) for g in gws})
