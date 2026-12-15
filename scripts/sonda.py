#!/usr/bin/env python3
"""Sonda: descobre o que cada API entrega da temporada atual (não grava chaves)."""
import json, os, time, urllib.request, urllib.error
from pathlib import Path

out = {"_segredos_presentes": {k: bool(os.getenv(k)) for k in
       ("THESPORTSDB_KEY", "API_SPORTS_KEY", "BALLDONTLIE_KEY", "API_FUTEBOL_KEY")}}


def get(nome, url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 dados-esportes-sonda/1.0"})
        with urllib.request.urlopen(req, timeout=40) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        out[nome] = {"code": e.code, "texto": e.read().decode("utf-8", "replace")[:300]}
    except Exception as e:
        out[nome] = {"erro": str(e)[:200]}
    return None


E = "https://site.api.espn.com/apis"


def standings(nome, url):
    js = get(nome, url)
    if js is None:
        return
    grupos = js.get("children") or [js]
    ents = []
    for g in grupos:
        for sub in g.get("children") or [g]:
            ents += (sub.get("standings") or {}).get("entries") or []
    info = {"chaves": list(js.keys())[:10], "season": js.get("seasons") and js["seasons"][:1],
            "n_grupos": len(grupos), "n_times": len(ents)}
    if ents:
        e = ents[0]
        info["ex_time"] = e["team"].get("displayName")
        info["stats"] = {s.get("name"): s.get("value", s.get("displayValue")) for s in e.get("stats", [])}
    out[nome] = info


def scoreboard(nome, url):
    js = get(nome, url)
    if js is None:
        return
    evs = js.get("events") or []
    info = {"n_eventos": len(evs), "liga": [l.get("name") for l in js.get("leagues", [])][:1],
            "temporada": [l.get("season", {}).get("year") for l in js.get("leagues", [])][:1]}
    fin = [e for e in evs if e.get("status", {}).get("type", {}).get("completed")]
    info["n_finalizados"] = len(fin)
    if evs:
        info["datas"] = [evs[0].get("date"), evs[-1].get("date")]
    for e in fin[-3:]:
        c = e["competitions"][0]
        info.setdefault("ex", []).append({
            "nome": e.get("name"), "data": e.get("date"), "season": e.get("season"),
            "placar": [(x.get("homeAway"), x["team"].get("displayName"), x.get("score"), x.get("winner")) for x in c["competitors"]],
            "notas": [n.get("headline") for n in c.get("notes", [])][:1],
            "stats_keys": [s.get("name") for s in (c["competitors"][0].get("statistics") or [])][:12]})
    out[nome] = info


def stats(nome, url):
    js = get(nome, url)
    if js is None:
        return
    ents = []
    for g in js.get("children") or [js]:
        for sub in g.get("children") or [g]:
            ents += (sub.get("standings") or {}).get("entries") or []
    out[nome] = {"n": len(ents), "stats": ents and {s.get("name"): s.get("value") for s in ents[0].get("stats", [])},
                 "team_keys": ents and list(ents[0]["team"].keys())}


for lg in ("baseball/mlb", "hockey/nhl", "football/nfl", "soccer/uefa.europa", "soccer/uefa.europa.conf"):
    stats("tab_" + lg.split("/")[1], f"{E}/v2/sports/{lg}/standings")
    time.sleep(1)
for nome, url in (("sb_dia", "soccer/fifa.friendly/scoreboard?dates=20261117"),
                  ("sb_semana", "soccer/uefa.nations/scoreboard?dates=20261110-20261118"),
                  ("sb_mes", "soccer/fifa.friendly/scoreboard?dates=20261101-20261130"),
                  ("sb_ucl_sem_limite", "soccer/uefa.champions/scoreboard?dates=20261201-20261212"),
                  ("sb_all_intl", "soccer/all/scoreboard?dates=20261117"),
                  ("sb_nfl_semana", "football/nfl/scoreboard?week=14&seasontype=2"),
                  ("sb_nhl_dia", "hockey/nhl/scoreboard?dates=20261213")):
    scoreboard(nome, f"{E}/site/v2/sports/{url}")
    time.sleep(1)
js = get("f1_calendario", "https://api.jolpi.ca/ergast/f1/2026.json")
if js:
    R = js["MRData"]["RaceTable"]["Races"]
    out["f1_calendario"] = {"n": len(R), "ultima": R and [R[-1]["raceName"], R[-1]["date"]]}

# BALLDONTLIE (se a chave chegar): quais ligas o plano libera
b = os.getenv("BALLDONTLIE_KEY")
if b:
    for nome, url in (("bdl_nba", "v1/games?seasons[]=2026&per_page=3"),
                      ("bdl_nfl", "nfl/v1/games?seasons[]=2026&per_page=3"),
                      ("bdl_nfl_standings", "nfl/v1/standings?season=2026"),
                      ("bdl_mlb", "mlb/v1/games?seasons[]=2026&per_page=3"),
                      ("bdl_nhl", "nhl/v1/games?seasons[]=2026&per_page=3"),
                      ("bdl_epl", "epl/v1/games?season=2026&per_page=3"),
                      ("bdl_ucl", "ucl/v1/games?season=2026&per_page=3"),
                      ("bdl_nba_stats", "v1/stats?seasons[]=2026&per_page=3")):
        try:
            req = urllib.request.Request("https://api.balldontlie.io/" + url, headers={"Authorization": b})
            with urllib.request.urlopen(req, timeout=40) as r:
                js = json.loads(r.read())
                out[nome] = {"code": r.status, "n": len(js.get("data") or []), "ex": json.dumps((js.get("data") or [None])[0], ensure_ascii=False)[:250]}
        except urllib.error.HTTPError as e:
            out[nome] = {"code": e.code, "texto": e.read().decode("utf-8", "replace")[:200]}
        except Exception as e:
            out[nome] = {"erro": str(e)[:200]}
        time.sleep(13)  # plano gratuito: 5 chamadas por minuto

Path("data").mkdir(exist_ok=True)
Path("data/sonda.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
