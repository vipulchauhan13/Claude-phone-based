"""Download official FPL data into an empty folder. usage: fetch.py DATA_DIR [managers=1200]
Manager squads are stored by sample number only: no names, no team IDs."""
import json, random, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

API = "https://fantasy.premierleague.com/api/"
D = Path(sys.argv[1]); N = int(sys.argv[2]) if len(sys.argv) > 2 else 1200


def get(path, tries=4):
    for i in range(tries):
        try:
            return json.loads(urllib.request.urlopen(urllib.request.Request(API + path, headers={"User-Agent": "Mozilla/5.0"}), timeout=20).read())
        except Exception as e:
            if "404" in str(e): return None
            time.sleep(1 + 2 * i)
    raise SystemExit(f"failed: {path}")


def player(p):
    (D / "el" / f"{p['id']}.json").write_text(json.dumps(get(f"element-summary/{p['id']}/")))


def manager(a):
    n, i, gw = a; h, p = get(f"entry/{i}/history/"), get(f"entry/{i}/event/{gw}/picks/")
    if h and p:
        (D / "mg" / f"{n}.json").write_text(json.dumps(dict(chip=p["active_chip"],
            hist=[(x["event"], x["points"], x["event_transfers_cost"], x["total_points"]) for x in h["current"]],
            picks=[(x["element"], x["multiplier"], x["is_captain"], x["is_vice_captain"]) for x in p["picks"]])))


if __name__ == "__main__":
    if D.exists() and any(D.iterdir()): raise SystemExit("choose an empty folder so stale data is never mixed in")
    for s in ("el", "mg"): (D / s).mkdir(parents=True)
    boot = get("bootstrap-static/"); (D / "bootstrap-static.json").write_text(json.dumps(boot))
    (D / "fixtures.json").write_text(json.dumps(get("fixtures/")))
    gw = next(e["id"] for e in boot["events"] if e["is_current"])
    ids = random.Random(7).sample(range(1, boot["total_players"]), N)
    with ThreadPoolExecutor(10) as x:
        list(x.map(player, boot["elements"])); list(x.map(manager, [(n, i, gw) for n, i in enumerate(ids)]))
    print("players", len(list((D / "el").iterdir())), "managers", len(list((D / "mg").iterdir())), "current GW", gw)
