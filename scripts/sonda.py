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

T = f"https://www.thesportsdb.com/api/v1/json/{os.getenv('THESPORTSDB_KEY') or '123'}"
for lid, s, nm in [("4328","2026-2027","PL"),("4351","2026","BR"),("4387","2026-2027","NBA"),("4480","2026-2027","UCL"),("4391","2026","NFL")]:
    hit(f"tsdb_season_{nm}", f"{T}/eventsseason.php?id={lid}&s={s}")
    hit(f"tsdb_past_{nm}", f"{T}/eventspastleague.php?id={lid}")
    hit(f"tsdb_next_{nm}", f"{T}/eventsnextleague.php?id={lid}")
    hit(f"tsdb_table_{nm}", f"{T}/lookuptable.php?l={lid}&s={s}")
hit("tsdb_round_PL16", f"{T}/eventsround.php?id=4328&r=16&s=2026-2027")
hit("tsdb_round_BR38", f"{T}/eventsround.php?id=4351&r=38&s=2026")
hit("tsdb_day", f"{T}/eventsday.php?d=2026-12-13&s=Soccer")
hit("tsdb_teams_PL", f"{T}/search_all_teams.php?l=English%20Premier%20League")

k = os.getenv("API_FUTEBOL_KEY")
if k:
    H = {"Authorization": f"Bearer {k}"}; B = "https://api.api-futebol.com.br/v1"
    hit("af_campeonatos", f"{B}/campeonatos", H)
    hit("af_camp10", f"{B}/campeonatos/10", H)
    hit("af_rodadas10", f"{B}/campeonatos/10/rodadas", H)
    hit("af_aovivo", f"{B}/ao-vivo", H)
k = os.getenv("API_SPORTS_KEY")
if k:
    H = {"x-apisports-key": k}
    hit("as_status", "https://v3.football.api-sports.io/status", H)
    hit("as_league71", "https://v3.football.api-sports.io/leagues?id=71&current=true", H)
    hit("as_fixtures71_2026", "https://v3.football.api-sports.io/fixtures?league=71&season=2026&last=5", H)
    hit("as_nba_status", "https://v1.basketball.api-sports.io/status", H)
    hit("as_nba_games", "https://v1.basketball.api-sports.io/games?league=12&season=2026-2027&date=2026-12-13", H)
k = os.getenv("BALLDONTLIE_KEY")
out["_bdl_presente"] = bool(k)
if k:
    hit("bdl_games", "https://api.balldontlie.io/v1/games?seasons[]=2026&per_page=5", {"Authorization": k})
Path("data").mkdir(exist_ok=True)
Path("data/sonda.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
