"""Are high projections and premium players biased? usage: calibrate.py DATA_DIR"""
import sys, numpy as np
from model import load, Model
_, _, P, rows = load(sys.argv[1]); X = []
for g in range(5, 17):
    M = Model(P, rows, g)
    for r in rows:
        if r["gw"] == g and M.R[r["pid"]]["pst"] > .6 and P[r["pid"]]["team"] == r["team"]:
            X.append((M.ep(r["pid"], r["opp"], r["home"], 1.0 if r["start"] else 0), r["pts"], r["start"], r["pid"], r["price"]))
A = np.array(X); A = A[A[:, 2] == 1]
for lo, hi in ((0, 3), (3, 3.5), (3.5, 4), (4, 4.5), (4.5, 5), (5, 9)):
    s = A[(A[:, 0] >= lo) & (A[:, 0] < hi)]; print(f"EP|start {lo}-{hi}: n={len(s)} predicted {s[:,0].mean():.2f} actual {s[:,1].mean():.2f} +/-{s[:,1].std()/len(s)**.5:.2f}")
for n, s in (("price>=9.0", A[A[:, 4] >= 90]),) + tuple((P[i]["name"], A[A[:, 3] == i]) for i in (411, 426, 366, 379, 453, 115)):
    print(f"{n}: n={len(s)} predicted {s[:,0].mean():.2f} actual {s[:,1].mean():.2f} +/-{s[:,1].std()/len(s)**.5:.2f}")
