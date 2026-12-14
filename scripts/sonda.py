#!/usr/bin/env python3
"""Sonda: descobre o que cada API entrega da temporada atual (não grava chaves)."""
import json, os, urllib.request, urllib.error
from pathlib import Path
out = {}
def hit(nome, url, headers=None):
    h = {"User-Agent": "dados-esportes-sonda/1.0", **(headers or {})}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=40) as r:
            raw = r.read().decode("utf-8", "replace"); code = r.status
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")[:400]; code = e.code
    except Exception as e:
        out[nome] = {"erro": str(e)[:200]}; return None
    try:
        js = json.loads(raw)
    except Exception:
        out[nome] = {"code": code, "texto": raw[:300]}; return None
    info = {"code": code}
    if isinstance(js, dict):
        info["chaves"] = list(js.keys())[:12]
        for k, v in js.items():
            if isinstance(v, list):
                info[f"n_{k}"] = len(v)
                if v: info[f"ex_{k}"] = json.dumps(v[0], ensure_ascii=False)[:700]
            elif k in ("errors", "message", "results", "paging", "meta", "plan", "account", "subscription", "requests"):
                info[k] = json.dumps(v, ensure_ascii=False)[:400]
    elif isinstance(js, list):
        info["n"] = len(js)
        if js: info["ex"] = json.dumps(js[0], ensure_ascii=False)[:700]
        info["todos_curto"] = json.dumps([{k: x.get(k) for k in ("campeonato_id","nome","status","edicao_atual","fase_atual","rodada_atual","tipo")} for x in js if isinstance(x, dict)], ensure_ascii=False)[:3000]
    out[nome] = info
    return js

import time
T = f"https://www.thesportsdb.com/api/v1/json/{os.getenv('THESPORTSDB_KEY') or '123'}"
def th(nome, url):
    r = hit(nome, url); time.sleep(2.5); return r
th("tsdb_round_PL16", f"{T}/eventsround.php?id=4328&r=16&s=2026-2027")
th("tsdb_round_PL1", f"{T}/eventsround.php?id=4328&r=1&s=2026-2027")
th("tsdb_round_BR38", f"{T}/eventsround.php?id=4351&r=38&s=2026")
th("tsdb_round_BR20", f"{T}/eventsround.php?id=4351&r=20&s=2026")
th("tsdb_day_NBA", f"{T}/eventsday.php?d=2026-12-13&l=4387")
th("tsdb_day_soccer", f"{T}/eventsday.php?d=2026-12-13&s=Soccer")
th("tsdb_stats", f"{T}/lookupeventstats.php?id=2494147")
th("tsdb_table_NBA", f"{T}/lookuptable.php?l=4387&s=2026-2027")
th("tsdb_season_UCL", f"{T}/eventsseason.php?id=4480&s=2026-2027")
th("tsdb_table_UCL", f"{T}/lookuptable.php?l=4480&s=2026-2027")
k = os.getenv("API_SPORTS_KEY")
if k:
    H = {"x-apisports-key": k}
    js = hit("as_date_1213", "https://v3.football.api-sports.io/fixtures?date=2026-12-13", H)
    if js and js.get("response"):
        ids = [f["fixture"]["id"] for f in js["response"] if f["league"]["id"] == 39 and f["fixture"]["status"]["short"] == "FT"]
        out["as_date_ligas"] = sorted({f["league"]["name"]+"|"+str(f["league"]["id"]) for f in js["response"] if f["league"]["id"] in (39,140,135,78,61,2,71,94,88)})
        if ids:
            hit("as_stats_fix", f"https://v3.football.api-sports.io/fixtures/statistics?fixture={ids[0]}", H)
            hit("as_events_fix", f"https://v3.football.api-sports.io/fixtures/events?fixture={ids[0]}", H)
    hit("as_date_1101", "https://v3.football.api-sports.io/fixtures?date=2026-11-01", H)
    hit("as_date_0901", "https://v3.football.api-sports.io/fixtures?date=2026-09-01", H)
    hit("as_status2", "https://v3.football.api-sports.io/status", H)
Path("data").mkdir(exist_ok=True)
Path("data/sonda.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
