#!/usr/bin/env python3
"""Sonda: descobre o que cada API entrega da temporada atual (não grava chaves)."""
import json, os, time, urllib.request, urllib.error
from pathlib import Path

out = {"_segredos_presentes": {k: bool(os.getenv(k)) for k in
       ("THESPORTSDB_KEY", "API_SPORTS_KEY", "BALLDONTLIE_KEY", "API_FUTEBOL_KEY")}}


def hit(nome, url, headers=None, campos=None):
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
                if v and campos:
                    info[f"ex_{k}"] = [{c: x.get(c) for c in campos} for x in v[:3] if isinstance(x, dict)]
                    info[f"ult_{k}"] = [{c: x.get(c) for c in campos} for x in v[-2:] if isinstance(x, dict)]
                elif v:
                    info[f"ex_{k}"] = json.dumps(v[0], ensure_ascii=False)[:600]
            elif k in ("errors", "message", "results", "paging", "meta", "parameters"):
                info[k] = json.dumps(v, ensure_ascii=False)[:300]
    out[nome] = info
    return js


T = f"https://www.thesportsdb.com/api/v1/json/{os.getenv('THESPORTSDB_KEY') or '123'}"
EV = ["strEvent", "dateEvent", "intRound", "strSeason", "intHomeScore", "intAwayScore", "strStatus", "idLeague", "strLeague"]


def th(nome, url, campos=EV):
    r = hit(nome, url, campos=campos); time.sleep(2.5); return r


# temporada corrente de cada liga candidata
LG = {"UCL": 4480, "UEL": 4481, "UECL": 5071, "SerieB": 4404, "NFL": 4391, "NBA": 4387, "MLB": 4424,
      "NHL": 4380, "F1": 4370, "NationsLeague": 4490, "Amistosos": 4396, "EliminatoriasUEFA": 4502,
      "EliminatoriasCONMEBOL": 4501, "CopaDoMundo": 4429}
for nome, i in LG.items():
    th(f"liga_{nome}", f"{T}/lookupleague.php?id={i}", ["idLeague", "strLeague", "strSport", "strCurrentSeason", "strCountry"])

# rodadas
th("rod_UCL_1", f"{T}/eventsround.php?id=4480&r=1&s=2026-2027")
th("rod_UCL_6", f"{T}/eventsround.php?id=4480&r=6&s=2026-2027")
th("rod_UEL_6", f"{T}/eventsround.php?id=4481&r=6&s=2026-2027")
th("rod_UECL_5", f"{T}/eventsround.php?id=5071&r=5&s=2026-2027")
th("rod_SerieB_38", f"{T}/eventsround.php?id=4404&r=38&s=2026")
th("rod_SerieB_1", f"{T}/eventsround.php?id=4404&r=1&s=2026")
th("rod_NFL_14", f"{T}/eventsround.php?id=4391&r=14&s=2026")
th("rod_NFL_1", f"{T}/eventsround.php?id=4391&r=1&s=2026")
th("rod_NHL_1", f"{T}/eventsround.php?id=4380&r=1&s=2026-2027")
th("rod_NBA_1", f"{T}/eventsround.php?id=4387&r=1&s=2026-2027")
th("rod_F1_1", f"{T}/eventsround.php?id=4370&r=1&s=2026")
# temporada inteira (limite do plano gratuito?)
for nome, i, s in (("NHL", 4380, "2026-2027"), ("MLB", 4424, "2026"), ("F1", 4370, "2026"),
                   ("NBA", 4387, "2026-2027"), ("NationsLeague", 4490, "2026-2027"), ("Amistosos", 4396, "2026")):
    th(f"temp_{nome}", f"{T}/eventsseason.php?id={i}&s={s}")
# últimos eventos e dia
th("past_NHL", f"{T}/eventspastleague.php?id=4380")
th("past_F1", f"{T}/eventspastleague.php?id=4370")
th("day_NHL", f"{T}/eventsday.php?d=2026-12-13&l=4380")
th("day_soccer_1114", f"{T}/eventsday.php?d=2026-11-14&s=Soccer")
th("tab_UCL", f"{T}/lookuptable.php?l=4480&s=2026-2027", ["intRank", "strTeam", "intPoints", "intPlayed", "strForm"])
th("tab_NHL", f"{T}/lookuptable.php?l=4380&s=2026-2027", ["intRank", "strTeam", "intPoints", "intPlayed", "intWin"])
th("res_F1", f"{T}/eventresults.php?id=2232958", None)

# API-SPORTS: outros esportes (mesma chave)
k = os.getenv("API_SPORTS_KEY")
if k:
    H = {"x-apisports-key": k}
    for nome, url in (
        ("as_nfl_games", "https://v1.american-football.api-sports.io/games?league=1&season=2026"),
        ("as_nhl_games", "https://v1.hockey.api-sports.io/games?league=57&season=2026"),
        ("as_mlb_games", "https://v1.baseball.api-sports.io/games?league=1&season=2026"),
        ("as_f1_drivers", "https://v1.formula-1.api-sports.io/rankings/drivers?season=2026"),
        ("as_f1_races", "https://v1.formula-1.api-sports.io/races?season=2026&type=race"),
        ("as_nba_games", "https://v2.nba.api-sports.io/games?season=2026"),
        ("as_ucl_fix", "https://v3.football.api-sports.io/fixtures?league=2&season=2026"),
        ("as_serieb_fix", "https://v3.football.api-sports.io/fixtures?league=72&season=2026"),
        ("as_nations_fix", "https://v3.football.api-sports.io/fixtures?league=5&season=2026"),
        ("as_status", "https://v3.football.api-sports.io/status"),
    ):
        hit(nome, url, H)
        time.sleep(1)

# BALLDONTLIE: NBA e outras ligas
b = os.getenv("BALLDONTLIE_KEY")
if b:
    H = {"Authorization": b}
    for nome, url in (("bdl_nba", "https://api.balldontlie.io/v1/games?seasons[]=2026&per_page=5"),
                      ("bdl_nfl", "https://api.balldontlie.io/nfl/v1/games?seasons[]=2026&per_page=5"),
                      ("bdl_mlb", "https://api.balldontlie.io/mlb/v1/games?seasons[]=2026&per_page=5"),
                      ("bdl_nhl", "https://api.balldontlie.io/nhl/v1/games?seasons[]=2026&per_page=5")):
        hit(nome, url, H)
        time.sleep(13)  # plano gratuito: 5 chamadas por minuto

Path("data").mkdir(exist_ok=True)
Path("data/sonda.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
