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


# Ligas americanas: classificação (vitórias, derrotas, pontos pró e contra)
for nome, sp, lg in (("nfl", "football", "nfl"), ("nba", "basketball", "nba"),
                     ("mlb", "baseball", "mlb"), ("nhl", "hockey", "nhl")):
    standings(f"espn_tab_{nome}", f"{E}/v2/sports/{sp}/{lg}/standings")
    time.sleep(1)
standings("espn_tab_mlb2026", f"{E}/v2/sports/baseball/mlb/standings?season=2026")

# Futebol: temporada inteira numa chamada
for nome, lg, d in (("ucl", "uefa.champions", "20260801-20261231"), ("uel", "uefa.europa", "20260801-20261231"),
                    ("uecl", "uefa.europa.conf", "20260801-20261231"), ("serieb", "bra.2", "20260301-20261231"),
                    ("amistosos", "fifa.friendly", "20260801-20261231"), ("nations", "uefa.nations", "20260801-20261231"),
                    ("conmebol_elim", "fifa.worldq.conmebol", "20260801-20261231"),
                    ("uefa_elim", "fifa.worldq.uefa", "20260801-20261231")):
    scoreboard(f"espn_jogos_{nome}", f"{E}/site/v2/sports/soccer/{lg}/scoreboard?dates={d}&limit=1000")
    time.sleep(1)
standings("espn_tab_ucl", f"{E}/v2/sports/soccer/uefa.champions/standings")
standings("espn_tab_serieb", f"{E}/v2/sports/soccer/bra.2/standings")
scoreboard("espn_jogos_nfl", f"{E}/site/v2/sports/football/nfl/scoreboard?dates=20260901-20261231&limit=1000")
scoreboard("espn_jogos_nhl", f"{E}/site/v2/sports/hockey/nhl/scoreboard?dates=20261201-20261214&limit=1000")

# F1: Jolpica (sucessora da Ergast)
J = "https://api.jolpi.ca/ergast/f1"
js = get("f1_pilotos", f"{J}/2026/driverStandings.json")
if js:
    L = js["MRData"]["StandingsTable"]["StandingsLists"]
    out["f1_pilotos"] = {"n_listas": len(L), "rodada": L and L[0].get("round"),
                         "top3": L and [(d["Driver"]["familyName"], d["points"], d["wins"]) for d in L[0]["DriverStandings"][:3]]}
time.sleep(1)
js = get("f1_resultados", f"{J}/2026/results.json?limit=100")
if js:
    M = js["MRData"]
    R = M["RaceTable"]["Races"]
    out["f1_resultados"] = {"total": M.get("total"), "n_corridas_pagina": len(R),
                            "ex": R and {"corrida": R[0]["raceName"], "res0": {k: R[0]["Results"][0].get(k) for k in ("position", "grid", "points", "status")}}}
time.sleep(1)
js = get("f1_quali", f"{J}/2026/qualifying.json?limit=5")
if js:
    out["f1_quali"] = {"total": js["MRData"].get("total")}

# BALLDONTLIE (se a chave chegar)
b = os.getenv("BALLDONTLIE_KEY")
if b:
    try:
        req = urllib.request.Request("https://api.balldontlie.io/v1/games?seasons[]=2026&per_page=5", headers={"Authorization": b})
        with urllib.request.urlopen(req, timeout=40) as r:
            out["bdl_nba"] = {"code": r.status, "meta": json.loads(r.read()).get("meta")}
    except Exception as e:
        out["bdl_nba"] = {"erro": str(e)[:200]}

Path("data").mkdir(exist_ok=True)
Path("data/sonda.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
