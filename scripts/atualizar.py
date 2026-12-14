#!/usr/bin/env python3
"""
Dados & Esportes — coletor diário + análises no espírito Moneyball.

Fontes (cada uma é opcional; se falhar ou faltar chave, a página segue com as demais):
  - TheSportsDB        (chave gratuita "123" ou THESPORTSDB_KEY)
  - API-SPORTS         (API_SPORTS_KEY)
  - BALLDONTLIE        (BALLDONTLIE_KEY)
  - StatsBomb Open Data (sem chave — GitHub)
  - API Futebol        (API_FUTEBOL_KEY)

Saídas: data/latest.json, data/historico/AAAA-MM-DD.json, audio/resumo.mp3
Áudio: Gemini TTS (GEMINI_API_KEY) ou, sem chave, edge-tts (voz neural pt-BR).
"""
from __future__ import annotations

import concurrent.futures as cf
import datetime as dt
import json
import math
import os
import re
import statistics as st
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
AUDIO = ROOT / "audio"
CACHE = DATA / "cache"
TZ = dt.timezone(dt.timedelta(hours=-3))
NOW = dt.datetime.now(TZ)
TODAY = NOW.date()
UA = {"User-Agent": "dados-esportes/1.0 (+github.com/adrianobarrosc/dados-esportes)"}

STATUS: dict[str, dict] = {}


def log(*a):
    print("[dados-esportes]", *a, file=sys.stderr, flush=True)


def get_json(url, headers=None, timeout=30, retries=2):
    h = dict(UA)
    h.update(headers or {})
    last = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=h)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    raise last


def mark(fonte, ok, msg, n=0):
    STATUS[fonte] = {"ok": ok, "mensagem": msg, "registros": n}
    log(fonte, "OK" if ok else "—", msg)


def num(x, d=0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


def br(x, casas=2):
    if isinstance(x, (int,)) or (isinstance(x, float) and x.is_integer() and casas == 0):
        return str(int(x))
    return f"{x:.{casas}f}".replace(".", ",")


# --------------------------------------------------------------------------- #
#  Estatística (o "sabermetrics" da página)
# --------------------------------------------------------------------------- #
def pythag(pf, pa, k):
    if pf <= 0 and pa <= 0:
        return 0.5
    return pf ** k / (pf ** k + pa ** k)


def linreg(xs, ys):
    n = len(xs)
    if n < 3:
        return 0.0, (sum(ys) / n if n else 0.0)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return 0.0, my
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    return b, my - b * mx


def pearson(xs, ys):
    if len(xs) < 3:
        return None
    try:
        return st.correlation(xs, ys)
    except Exception:  # noqa: BLE001
        return None


def sorte_futebol(tabela):
    """Pontos reais x pontos esperados pelo saldo de gols (regressão na própria liga).
    É a versão futebolística da expectativa pitagórica de Bill James."""
    rows = [t for t in tabela if t["j"] > 0]
    if len(rows) < 6:
        return []
    xs = [(t["gp"] - t["gc"]) / t["j"] for t in rows]
    ys = [t["pts"] / t["j"] for t in rows]
    b, a = linreg(xs, ys)
    out = []
    for t, x in zip(rows, xs):
        esp = (a + b * x) * t["j"]
        out.append({**t, "pts_esperados": round(esp, 1), "sorte": round(t["pts"] - esp, 1)})
    out.sort(key=lambda r: -r["sorte"])
    return out


def sorte_pitagorica(tabela, k):
    out = []
    for t in tabela:
        j = t["v"] + t["d"] + t.get("e", 0)
        if j <= 0:
            continue
        p = pythag(t["pf"], t["pa"], k)
        esp = p * j
        out.append({**t, "j": j, "pyth": round(p, 3), "v_esperadas": round(esp, 1),
                    "sorte": round(t["v"] - esp, 1)})
    out.sort(key=lambda r: -r["sorte"])
    return out


# --------------------------------------------------------------------------- #
#  TheSportsDB
# --------------------------------------------------------------------------- #
TSDB_KEY = os.getenv("THESPORTSDB_KEY", "123")
TSDB = f"https://www.thesportsdb.com/api/v1/json/{TSDB_KEY}"


def temporadas(tipo):
    y = TODAY.year
    if tipo == "ano":
        return [str(y), str(y - 1)]
    # temporadas que cruzam o ano (Europa, NBA): de ago a dez é y-(y+1)
    ini = y if TODAY.month >= 8 else y - 1
    return [f"{ini}-{ini + 1}", f"{ini - 1}-{ini}"]


# meses em que cada competição costuma estar em andamento (prioriza chamadas e tópicos)
LIGAS_TSDB = [
    {"id": "4351", "nome": "Brasileirão Série A", "esporte": "futebol", "temp": "ano", "meses": range(1, 13), "fim": (12, 8)},
    {"id": "4328", "nome": "Premier League", "esporte": "futebol", "temp": "cruzado", "meses": [8, 9, 10, 11, 12, 1, 2, 3, 4, 5]},
    {"id": "4335", "nome": "La Liga", "esporte": "futebol", "temp": "cruzado", "meses": [8, 9, 10, 11, 12, 1, 2, 3, 4, 5]},
    {"id": "4332", "nome": "Serie A (Itália)", "esporte": "futebol", "temp": "cruzado", "meses": [8, 9, 10, 11, 12, 1, 2, 3, 4, 5]},
    {"id": "4331", "nome": "Bundesliga", "esporte": "futebol", "temp": "cruzado", "meses": [8, 9, 10, 11, 12, 1, 2, 3, 4, 5]},
    {"id": "4480", "nome": "Champions League", "esporte": "futebol", "temp": "cruzado", "meses": [9, 10, 11, 12, 1, 2, 3, 4, 5]},
    {"id": "4387", "nome": "NBA", "esporte": "basquete", "temp": "cruzado", "meses": [10, 11, 12, 1, 2, 3, 4, 5, 6]},
    {"id": "4391", "nome": "NFL", "esporte": "futebol americano", "temp": "ano", "meses": [9, 10, 11, 12, 1, 2]},
    {"id": "4380", "nome": "NHL", "esporte": "hóquei", "temp": "cruzado", "meses": [10, 11, 12, 1, 2, 3, 4, 5, 6]},
]


def no_calendario(lg):
    if TODAY.month not in lg.get("meses", range(1, 13)):
        return False
    fim = lg.get("fim")  # (mês, dia) aproximado do fim da temporada
    return not (fim and (TODAY.month, TODAY.day) > fim)


def situacao(liga):
    """'andamento' | 'encerrada' | 'indefinida' — jogo nos últimos 10 dias manda; depois o calendário."""
    datas = [j.get("data") for j in liga.get("jogos") or [] if j.get("data")]
    if datas:
        ult = dt.date.fromisoformat(max(datas)[:10])
        if (TODAY - ult).days <= 10:
            return "andamento"
    tab = liga.get("tabela") or []
    temp = str(liga.get("temporada") or "")
    anos = [int(x) for x in re.findall(r"20\d\d", temp)]
    if anos and max(anos) < TODAY.year and not (TODAY.month <= 6 and max(anos) == TODAY.year):
        if not (len(anos) == 2 and max(anos) >= TODAY.year):
            return "encerrada"
    if tab and liga.get("esporte") == "futebol":
        js = [t["j"] for t in tab if t.get("j")]
        if len(tab) >= 18 and js and min(js) == max(js) and min(js) >= 2 * (len(tab) - 1):
            return "encerrada"  # todos jogaram turno e returno
    if "calendario" in liga:
        return "andamento" if liga["calendario"] else "encerrada"
    if datas:
        return "encerrada"
    return "indefinida"


def coletar_thesportsdb():
    ligas = []
    total = 0
    # competições em andamento são chamadas primeiro (importa quando há limite de requisições)
    for lg in sorted(LIGAS_TSDB, key=lambda x: not no_calendario(x)):
        item = {"liga": lg["nome"], "esporte": lg["esporte"], "fonte": "TheSportsDB",
                "tabela": [], "jogos": [], "temporada": None, "calendario": no_calendario(lg)}
        for s in temporadas(lg["temp"]):
            try:
                js = get_json(f"{TSDB}/lookuptable.php?l={lg['id']}&s={urllib.parse.quote(s)}")
                rows = (js or {}).get("table") or []
            except Exception as e:  # noqa: BLE001
                log("tsdb tabela", lg["nome"], s, e)
                rows = []
            if rows:
                item["temporada"] = s
                for r in rows:
                    item["tabela"].append({
                        "time": r.get("strTeam"), "pos": int(num(r.get("intRank"))),
                        "j": int(num(r.get("intPlayed"))), "v": int(num(r.get("intWin"))),
                        "e": int(num(r.get("intDraw"))), "d": int(num(r.get("intLoss"))),
                        "gp": int(num(r.get("intGoalsFor"))), "gc": int(num(r.get("intGoalsAgainst"))),
                        "pts": int(num(r.get("intPoints"))), "escudo": r.get("strBadge"),
                        "forma": r.get("strForm"),
                    })
                break
        try:
            js = get_json(f"{TSDB}/eventspastleague.php?id={lg['id']}")
            for ev in (js or {}).get("events") or []:
                if ev.get("intHomeScore") in (None, "") or ev.get("intAwayScore") in (None, ""):
                    continue
                item["jogos"].append({
                    "data": ev.get("dateEvent"), "mandante": ev.get("strHomeTeam"),
                    "visitante": ev.get("strAwayTeam"), "gm": int(num(ev.get("intHomeScore"))),
                    "gv": int(num(ev.get("intAwayScore"))), "rodada": ev.get("intRound"),
                })
        except Exception as e:  # noqa: BLE001
            log("tsdb jogos", lg["nome"], e)
        total += len(item["tabela"]) + len(item["jogos"])
        if item["tabela"] or item["jogos"]:
            ligas.append(item)
    mark("TheSportsDB", bool(ligas), f"{len(ligas)} ligas com dados", total)
    return ligas


# --------------------------------------------------------------------------- #
#  API-SPORTS (football v3 + basketball v1)
# --------------------------------------------------------------------------- #
# Premier, La Liga, Serie A, Bundesliga, Ligue 1, Champions, Europa, Conference, Brasileirão A/B,
# Copa do Brasil, Libertadores, Sul-Americana, Portugal, Holanda, Argentina, MLS, Saudi Pro League
LIGAS_PRINCIPAIS_AS = {39, 140, 135, 78, 61, 2, 3, 848, 71, 72, 73, 13, 11, 94, 88, 128, 253, 307}


def coletar_apisports():
    key = os.getenv("API_SPORTS_KEY")
    if not key:
        mark("API-SPORTS", False, "sem chave (defina o segredo API_SPORTS_KEY)")
        return []
    h = {"x-apisports-key": key}
    ligas = []
    alvo = [(71, "Brasileirão Série A (API-SPORTS)", "ano"), (39, "Premier League (API-SPORTS)", "cruzado")]
    msgs = []
    for lid, nome, tp in alvo:
        for s in temporadas(tp):
            season = s.split("-")[0]
            try:
                js = get_json(f"https://v3.football.api-sports.io/standings?league={lid}&season={season}", h)
            except Exception as e:  # noqa: BLE001
                msgs.append(str(e))
                continue
            if js.get("errors"):
                msgs.append(json.dumps(js["errors"], ensure_ascii=False)[:160])
                continue
            resp = js.get("response") or []
            if not resp:
                continue
            tab = []
            for grupo in resp[0]["league"]["standings"][:1]:
                for r in grupo:
                    a = r.get("all", {})
                    tab.append({"time": r["team"]["name"], "pos": r["rank"], "j": a.get("played", 0),
                                "v": a.get("win", 0), "e": a.get("draw", 0), "d": a.get("lose", 0),
                                "gp": a.get("goals", {}).get("for", 0), "gc": a.get("goals", {}).get("against", 0),
                                "pts": r.get("points", 0), "escudo": r["team"].get("logo"), "forma": r.get("form")})
            if tab:
                ligas.append({"liga": nome, "esporte": "futebol", "fonte": "API-SPORTS",
                              "temporada": season, "tabela": tab, "jogos": []})
                break
    # plano gratuito não libera a temporada atual nas tabelas: tenta os jogos de hoje/ao vivo
    if not ligas:
        try:
            for q in ("live=all", f"date={TODAY.isoformat()}&timezone=America/Sao_Paulo"):
                js = get_json(f"https://v3.football.api-sports.io/fixtures?{q}", h)
                if js.get("errors"):
                    msgs.append(json.dumps(js["errors"], ensure_ascii=False)[:160])
                    continue
                por_liga: dict[str, dict] = {}
                for f in js.get("response") or []:
                    if f["goals"]["home"] is None:
                        continue
                    if f["league"]["id"] not in LIGAS_PRINCIPAIS_AS:
                        continue  # só competições principais (evita sub-21, divisões menores)
                    nome = f["league"]["name"]
                    lg = por_liga.setdefault(nome, {"liga": f"{nome} (API-SPORTS · hoje)", "esporte": "futebol",
                                                    "fonte": "API-SPORTS", "temporada": str(f["league"]["season"]),
                                                    "tabela": [], "jogos": [], "calendario": True})
                    lg["jogos"].append({"data": f["fixture"]["date"][:10], "mandante": f["teams"]["home"]["name"],
                                        "visitante": f["teams"]["away"]["name"], "gm": f["goals"]["home"],
                                        "gv": f["goals"]["away"], "status": f["fixture"]["status"]["short"]})
                prior = {"Serie A", "Premier League", "La Liga", "UEFA Champions League", "Copa Libertadores",
                         "Bundesliga", "Ligue 1", "Copa Do Brasil"}
                ligas = sorted(por_liga.values(), key=lambda l: (l["liga"].split(" (")[0] not in prior, -len(l["jogos"])))[:4]
                if ligas:
                    break
        except Exception as e:  # noqa: BLE001
            msgs.append(str(e)[:120])
    ok = bool(ligas)
    if ok:
        msg = f"{len(ligas)} competições"
    elif any("2022 to 2024" in m for m in msgs):
        msg = "chave ativa, mas o plano gratuito só libera temporadas de 2022 a 2024 (nada em andamento)"
    else:
        msg = "; ".join(msgs)[:200] or "sem dados"
    mark("API-SPORTS", ok, msg, sum(len(l["tabela"]) + len(l["jogos"]) for l in ligas))
    return ligas


# --------------------------------------------------------------------------- #
#  BALLDONTLIE (NBA)
# --------------------------------------------------------------------------- #
def coletar_balldontlie():
    key = os.getenv("BALLDONTLIE_KEY")
    if not key:
        mark("BALLDONTLIE", False, "sem chave (defina o segredo BALLDONTLIE_KEY)")
        return None
    h = {"Authorization": key}
    season = int(temporadas("cruzado")[0].split("-")[0])
    jogos, cursor, pag = [], None, 0
    try:
        while pag < 15:
            q = f"https://api.balldontlie.io/v1/games?seasons[]={season}&per_page=100&end_date={TODAY.isoformat()}"
            if cursor:
                q += f"&cursor={cursor}"
            js = get_json(q, h)
            jogos += js.get("data", [])
            cursor = (js.get("meta") or {}).get("next_cursor")
            pag += 1
            if not cursor:
                break
            time.sleep(2.2)  # plano gratuito: ~30 req/min
    except Exception as e:  # noqa: BLE001
        if not jogos:
            mark("BALLDONTLIE", False, f"erro: {e}"[:200])
            return None
    times: dict[str, dict] = {}
    finais = []
    for g in jogos:
        if str(g.get("status", "")).lower() != "final":
            continue
        hs, vs = g.get("home_team_score") or 0, g.get("visitor_team_score") or 0
        if hs == 0 and vs == 0:
            continue
        ht, vt = g["home_team"]["full_name"], g["visitor_team"]["full_name"]
        finais.append({"data": g["date"][:10], "mandante": ht, "visitante": vt, "gm": hs, "gv": vs})
        for nome, pf, pa in ((ht, hs, vs), (vt, vs, hs)):
            t = times.setdefault(nome, {"time": nome, "v": 0, "d": 0, "pf": 0, "pa": 0})
            t["pf"] += pf
            t["pa"] += pa
            t["v" if pf > pa else "d"] += 1
    tab = list(times.values())
    mark("BALLDONTLIE", bool(tab), f"{len(finais)} jogos da NBA {season}-{season + 1}", len(finais))
    if not tab:
        return None
    finais.sort(key=lambda x: x["data"])
    return {"liga": "NBA (BALLDONTLIE)", "esporte": "basquete", "fonte": "BALLDONTLIE",
            "temporada": f"{season}-{season + 1}", "tabela_nba": tab, "jogos": finais[-40:]}


# --------------------------------------------------------------------------- #
#  API Futebol (Brasil)
# --------------------------------------------------------------------------- #
def coletar_apifutebol():
    key = os.getenv("API_FUTEBOL_KEY")
    if not key:
        mark("API Futebol", False, "sem chave (defina o segredo API_FUTEBOL_KEY)")
        return []
    h = {"Authorization": f"Bearer {key}"}
    base = "https://api.api-futebol.com.br/v1"
    ligas = []
    try:
        camps = get_json(f"{base}/campeonatos", h)
        camps = camps if isinstance(camps, list) else []

        def prioridade(c):
            st_ = str(c.get("status", "")).lower()
            em_and = "andamento" in st_ or "andamento" in str(c.get("edicao_atual", {}).get("status", "")).lower()
            bras = bool(re.search(r"brasileir", c.get("nome", ""), re.I))
            return (not em_and, not bras, c.get("campeonato_id", 999))

        disponiveis = []
        for c in sorted(camps, key=prioridade)[:4]:
            cid = c["campeonato_id"]
            try:
                tab = get_json(f"{base}/campeonatos/{cid}/tabela", h)
            except Exception as e:  # noqa: BLE001
                disponiveis.append(f"{c.get('nome')}: sem acesso")
                log("apifutebol tabela", c.get("nome"), e)
                continue
            rows = tab if isinstance(tab, list) else (tab.get("tabela") or [])
            if rows and isinstance(rows[0], dict) and "time" not in rows[0]:
                rows = next((v for v in rows[0].values() if isinstance(v, list)), [])  # tabela por grupos
            t2 = [{"time": r["time"]["nome_popular"], "pos": r.get("posicao"), "j": r.get("jogos", 0),
                   "v": r.get("vitorias", 0), "e": r.get("empates", 0), "d": r.get("derrotas", 0),
                   "gp": r.get("gols_pro", 0), "gc": r.get("gols_contra", 0), "pts": r.get("pontos", 0),
                   "escudo": r["time"].get("escudo"), "forma": "".join(r.get("ultimos_jogos", []) or [])}
                  for r in rows if isinstance(r, dict) and "time" in r]
            art = []
            try:
                a = get_json(f"{base}/campeonatos/{cid}/artilharia", h)
                for r in (a if isinstance(a, list) else [])[:10]:
                    art.append({"atleta": r["atleta"]["nome_popular"], "time": r["time"]["nome_popular"],
                                "gols": r.get("gols")})
            except Exception as e:  # noqa: BLE001
                log("apifutebol artilharia", e)
            if t2:
                st_ = str(c.get("status", "")).lower()
                ligas.append({"liga": f"{c.get('nome', 'Brasileirão')} (API Futebol)", "esporte": "futebol",
                              "fonte": "API Futebol", "temporada": str((c.get("edicao_atual") or {}).get("temporada", "")),
                              "tabela": t2, "jogos": [], "artilharia": art,
                              **({"calendario": "andamento" in st_} if st_ else {})})
            if len(ligas) >= 2:
                break
        mark("API Futebol", bool(ligas), f"{len(ligas)} tabela(s)", sum(len(l["tabela"]) for l in ligas))
    except Exception as e:  # noqa: BLE001
        mark("API Futebol", False, f"erro: {e}"[:200])
    return ligas


# --------------------------------------------------------------------------- #
#  StatsBomb Open Data (xG — o "on-base percentage" do futebol)
# --------------------------------------------------------------------------- #
SB = "https://raw.githubusercontent.com/statsbomb/open-data/master/data"
SB_ALVOS = [(55, 282, "Eurocopa 2024"), (223, 282, "Copa América 2024"), (43, 106, "Copa do Mundo 2022")]


PT = {
    "Albania": "Albânia", "Austria": "Áustria", "Belgium": "Bélgica", "Croatia": "Croácia",
    "Czech Republic": "Tchéquia", "Denmark": "Dinamarca", "England": "Inglaterra", "France": "França",
    "Georgia": "Geórgia", "Germany": "Alemanha", "Hungary": "Hungria", "Italy": "Itália",
    "Netherlands": "Holanda", "Poland": "Polônia", "Romania": "Romênia", "Scotland": "Escócia",
    "Serbia": "Sérvia", "Slovakia": "Eslováquia", "Slovenia": "Eslovênia", "Spain": "Espanha",
    "Switzerland": "Suíça", "Turkey": "Turquia", "Ukraine": "Ucrânia", "Bolivia": "Bolívia",
    "Brazil": "Brasil", "Canada": "Canadá", "Colombia": "Colômbia", "Ecuador": "Equador",
    "Mexico": "México", "Panama": "Panamá", "Peru": "Peru", "United States": "Estados Unidos",
    "Australia": "Austrália", "Cameroon": "Camarões", "Ghana": "Gana", "Iran": "Irã", "Japan": "Japão",
    "Morocco": "Marrocos", "Qatar": "Catar", "Saudi Arabia": "Arábia Saudita", "South Korea": "Coreia do Sul",
    "Tunisia": "Tunísia", "Wales": "País de Gales", "Jamaica": "Jamaica",
}


FASES = {"Group Stage": "fase de grupos", "Round of 16": "oitavas de final", "Quarter-finals": "quartas de final",
         "Semi-finals": "semifinal", "Final": "final", "3rd Place Final": "disputa do terceiro lugar"}


def pt(nome):
    return PT.get(nome, nome)


def _sb_chutes(match_id):
    ev = get_json(f"{SB}/events/{match_id}.json", timeout=90)
    out = []
    for e in ev:
        if e.get("type", {}).get("name") != "Shot":
            continue
        s = e["shot"]
        if e.get("period") == 5:  # disputa de pênaltis
            continue
        out.append({
            "jogador": e.get("player", {}).get("name"), "time": pt(e.get("team", {}).get("name")),
            "xg": round(s.get("statsbomb_xg", 0) or 0, 4), "minuto": e.get("minute"), "gol": s.get("outcome", {}).get("name") == "Goal",
            "penalti": s.get("type", {}).get("name") == "Penalty",
            "x": round(e.get("location", [0, 0])[0], 1), "y": round(e.get("location", [0, 0])[1], 1),
        })
    return match_id, out


def coletar_statsbomb():
    CACHE.mkdir(parents=True, exist_ok=True)
    try:
        comps = get_json(f"{SB}/competitions.json")
    except Exception as e:  # noqa: BLE001
        mark("StatsBomb Open Data", False, f"erro: {e}"[:200])
        return []
    torneios = []
    for cid, sid, nome in SB_ALVOS:
        meta = next((c for c in comps if c["competition_id"] == cid and c["season_id"] == sid), None)
        if not meta:
            continue
        stamp = meta.get("match_updated", "") + "|v3"  # mude o sufixo para forçar o recálculo
        cpath = CACHE / f"sb_{cid}_{sid}.json"
        if cpath.exists():
            cached = json.loads(cpath.read_text())
            if cached.get("stamp") == stamp:
                torneios.append(cached["dados"])
                continue
        try:
            matches = get_json(f"{SB}/matches/{cid}/{sid}.json")
        except Exception as e:  # noqa: BLE001
            log("sb matches", nome, e)
            continue
        partidas = {m["match_id"]: m for m in matches}
        chutes = []
        with cf.ThreadPoolExecutor(8) as ex:
            for mid, cs in ex.map(lambda m: _sb_chutes(m), partidas):
                m = partidas[mid]
                for c in cs:
                    c["partida"] = f'{pt(m["home_team"]["home_team_name"])} {m["home_score"]}–{m["away_score"]} {pt(m["away_team"]["away_team_name"])}'
                chutes += cs
        dados = analisar_statsbomb(nome, matches, chutes)
        cpath.write_text(json.dumps({"stamp": stamp, "dados": dados}, ensure_ascii=False))
        torneios.append(dados)
    mark("StatsBomb Open Data", bool(torneios), f"{len(torneios)} torneios com xG por chute",
         sum(t["n_chutes"] for t in torneios))
    return torneios


def analisar_statsbomb(nome, matches, chutes):
    jog: dict[tuple, dict] = {}
    tim: dict[str, dict] = {}
    for c in chutes:
        k = (c["jogador"], c["time"])
        j = jog.setdefault(k, {"jogador": c["jogador"], "time": c["time"], "chutes": 0, "gols": 0, "xg": 0.0,
                                "npxg": 0.0, "npgols": 0})
        j["chutes"] += 1
        j["xg"] += c["xg"]
        j["gols"] += c["gol"]
        if not c["penalti"]:
            j["npxg"] += c["xg"]
            j["npgols"] += c["gol"]
        t = tim.setdefault(c["time"], {"time": c["time"], "xg": 0.0, "gols": 0, "chutes": 0})
        t["xg"] += c["xg"]
        t["gols"] += c["gol"]
        t["chutes"] += 1
    # jogos, gols sofridos e xG contra por seleção
    for m in matches:
        for me in (pt(m["home_team"]["home_team_name"]), pt(m["away_team"]["away_team_name"])):
            t = tim.setdefault(me, {"time": me, "xg": 0.0, "gols": 0, "chutes": 0})
            t["jogos"] = t.get("jogos", 0) + 1
    xga: dict[str, float] = {}
    ga: dict[str, int] = {}
    gf: dict[str, int] = {}
    for m in matches:
        h, a = pt(m["home_team"]["home_team_name"]), pt(m["away_team"]["away_team_name"])
        ga[h] = ga.get(h, 0) + m["away_score"]
        ga[a] = ga.get(a, 0) + m["home_score"]
        gf[h] = gf.get(h, 0) + m["home_score"]
        gf[a] = gf.get(a, 0) + m["away_score"]
    por_partida: dict[str, dict[str, float]] = {}
    for c in chutes:
        por_partida.setdefault(c["partida"], {}).setdefault(c["time"], 0.0)
        por_partida[c["partida"]][c["time"]] += c["xg"]
    for m in matches:
        h, a = pt(m["home_team"]["home_team_name"]), pt(m["away_team"]["away_team_name"])
        chave = f'{h} {m["home_score"]}–{m["away_score"]} {a}'
        pp = por_partida.get(chave, {})
        xga[h] = xga.get(h, 0) + pp.get(a, 0)
        xga[a] = xga.get(a, 0) + pp.get(h, 0)
    times = []
    for t in tim.values():
        t["xga"] = round(xga.get(t["time"], 0), 2)
        t["gc"] = ga.get(t["time"], 0)
        t["gols"] = gf.get(t["time"], t["gols"])  # inclui gols contra (placar oficial)
        t["xg"] = round(t["xg"], 2)
        t["saldo_xg"] = round(t["xg"] - t["xga"], 2)
        t["saldo_real"] = t["gols"] - t["gc"]
        times.append(t)
    times.sort(key=lambda t: -t["saldo_xg"])
    jogadores = []
    for j in jog.values():
        j["xg"] = round(j["xg"], 2)
        j["npxg"] = round(j["npxg"], 2)
        j["dif"] = round(j["npgols"] - j["npxg"], 2)
        j["xg_por_chute"] = round(j["npxg"] / max(j["chutes"], 1), 3)
        jogadores.append(j)
    acima = sorted([j for j in jogadores if j["npgols"] >= 1], key=lambda j: -j["dif"])[:10]
    abaixo = sorted([j for j in jogadores if j["npxg"] >= 1.0], key=lambda j: j["dif"])[:10]
    top_xg = sorted(jogadores, key=lambda j: -j["npxg"])[:15]
    destaque = acima[0] if acima else None
    mapa = [c for c in chutes if destaque and c["jogador"] == destaque["jogador"] and not c["penalti"]]
    # zebras pelo xG: quem venceu perdendo no xG
    zebras = []
    for m in matches:
        h, a = pt(m["home_team"]["home_team_name"]), pt(m["away_team"]["away_team_name"])
        chave = f'{h} {m["home_score"]}–{m["away_score"]} {a}'
        pp = por_partida.get(chave, {})
        xh, xa = pp.get(h, 0), pp.get(a, 0)
        if m["home_score"] != m["away_score"]:
            venc_xg_menor = (m["home_score"] > m["away_score"] and xh < xa) or (m["away_score"] > m["home_score"] and xa < xh)
            if venc_xg_menor:
                zebras.append({"partida": chave, "xg": f"{xh:.2f} x {xa:.2f}", "gap": round(abs(xh - xa), 2),
                               "fase": FASES.get((m.get("competition_stage") or {}).get("name"), "")})
    zebras.sort(key=lambda z: -z["gap"])
    total_xg = sum(c["xg"] for c in chutes if not c["penalti"])
    total_g = sum(c["gol"] for c in chutes if not c["penalti"])
    return {
        "torneio": nome, "n_partidas": len(matches), "n_chutes": len(chutes),
        "gols_sem_penalti": total_g, "xg_sem_penalti": round(total_xg, 1),
        "conversao_media": round(total_g / max(len([c for c in chutes if not c['penalti']]), 1), 3),
        "times": times, "acima_do_xg": acima, "abaixo_do_xg": abaixo, "top_xg": top_xg,
        "mapa_chutes": {"jogador": destaque["jogador"] if destaque else None, "chutes": mapa},
        "zebras_xg": zebras[:8],
        "corr_xg_gols_times": round(pearson([t["xg"] for t in times], [t["gols"] for t in times]) or 0, 3),
    }


# --------------------------------------------------------------------------- #
#  Análises das ligas ao vivo
# --------------------------------------------------------------------------- #
def analisar_liga(l):
    a = {"liga": l["liga"], "esporte": l["esporte"], "fonte": l["fonte"], "temporada": l.get("temporada"),
         "situacao": situacao(l)}
    if l.get("tabela"):
        tab = sorted(l["tabela"], key=lambda t: t.get("pos") or 99)
        a["tabela"] = tab
        if l["esporte"] == "futebol":
            a["sorte"] = sorte_futebol(tab)
        else:
            k = 13.91 if l["esporte"] == "basquete" else 2.37
            t2 = [{"time": t["time"], "v": t["v"], "d": t["d"], "e": t.get("e", 0), "pf": t["gp"], "pa": t["gc"]}
                  for t in tab]
            a["sorte"] = sorte_pitagorica(t2, k)
            a["expoente"] = k
        if len(tab) >= 6:
            gd = [(t["gp"] - t["gc"]) / max(t["j"], 1) for t in tab if t["j"]]
            ppg = [t["pts"] / max(t["j"], 1) for t in tab if t["j"]]
            r = pearson(gd, ppg)
            a["r_saldo_pontos"] = round(r, 3) if r is not None else None
    if l.get("tabela_nba"):
        a["sorte"] = sorte_pitagorica(l["tabela_nba"], 13.91)
        a["expoente"] = 13.91
        a["tabela"] = sorted([{"time": t["time"], "v": t["v"], "d": t["d"], "pf": t["pf"], "pa": t["pa"]}
                              for t in l["tabela_nba"]], key=lambda t: -t["v"] / max(t["v"] + t["d"], 1))
    jogos = l.get("jogos") or []
    if jogos:
        n = len(jogos)
        mand = sum(1 for j in jogos if j["gm"] > j["gv"])
        emp = sum(1 for j in jogos if j["gm"] == j["gv"])
        a["jogos"] = sorted(jogos, key=lambda j: j.get("data") or "", reverse=True)[:15]
        a["resumo_jogos"] = {"n": n, "vit_mandante": round(mand / n, 3), "empates": round(emp / n, 3),
                             "media_pontos": round(sum(j["gm"] + j["gv"] for j in jogos) / n, 2)}
        pos = {t["time"]: t.get("pos") for t in a.get("tabela", []) if t.get("pos")}
        zebras = []
        for j in jogos:
            pm, pv = pos.get(j["mandante"]), pos.get(j["visitante"])
            if not pm or not pv or j["gm"] == j["gv"]:
                continue
            venc, perd = (pm, pv) if j["gm"] > j["gv"] else (pv, pm)
            if venc - perd >= 6:
                zebras.append({**j, "gap_posicoes": venc - perd})
        zebras.sort(key=lambda z: -z["gap_posicoes"])
        a["zebras"] = zebras[:5]
    if l.get("artilharia"):
        a["artilharia"] = l["artilharia"]
    return a


# --------------------------------------------------------------------------- #
#  Em alta: ranking de candidatos a "tópico do dia"
# --------------------------------------------------------------------------- #
PESO_SITUACAO = {"andamento": 1.6, "indefinida": 1.0, "encerrada": 0.6}


def em_alta(ligas, torneios):
    cand = []
    for l in ligas:
        if l.get("situacao") == "andamento" and l.get("jogos"):
            j = max(l["jogos"], key=lambda g: (abs(g["gm"] - g["gv"]), g["gm"] + g["gv"], g.get("data") or ""))
            un = "gols" if l["esporte"] == "futebol" else "pontos"
            cand.append({
                "id": f"rodada-{l['liga']}-{j.get('data')}", "tipo": "rodada", "liga": l["liga"],
                "peso": 0.55 + min(abs(j["gm"] - j["gv"]), 30 if un == "pontos" else 4) / (40 if un == "pontos" else 8),
                "titulo": f"{j['mandante']} {j['gm']}–{j['gv']} {j['visitante']}",
                "resumo": f"Resultado mais elástico da rodada mais recente de {l['liga'].split(' (')[0]} "
                          f"({j.get('data') or 'data não informada'}); competição em andamento.",
                "dados": {**j, "liga": l["liga"]},
            })
        s = l.get("sorte") or []
        if len(s) >= 6:
            sortudo, azarado = s[0], s[-1]
            unidade = "pontos" if l["esporte"] == "futebol" else "vitórias"
            cand.append({
                "id": f"sorte-{l['liga']}", "tipo": "sorte", "liga": l["liga"], "peso": abs(sortudo["sorte"]) / 3 + 1.2,
                "titulo": f"{sortudo['time']} vive acima do placar em {l['liga'].split(' (')[0]}",
                "resumo": f"{sortudo['time']} tem {'+' if sortudo['sorte']>=0 else ''}{br(sortudo['sorte'],1)} {unidade} acima do esperado pelo saldo; "
                          f"{azarado['time']} está {br(azarado['sorte'],1)} abaixo. Tendência de regressão à média.",
                "dados": {"sortudo": sortudo, "azarado": azarado, "unidade": unidade,
                          "r": l.get("r_saldo_pontos"), "expoente": l.get("expoente")},
            })
        z = l.get("zebras") or []
        if z:
            cand.append({
                "id": f"zebra-{l['liga']}", "tipo": "zebra", "liga": l["liga"], "peso": z[0]["gap_posicoes"] / 6,
                "titulo": f"Zebra recente em {l['liga'].split(' (')[0]}",
                "resumo": f"{z[0]['mandante']} {z[0]['gm']}–{z[0]['gv']} {z[0]['visitante']}: "
                          f"{z[0]['gap_posicoes']} posições de diferença na tabela.",
                "dados": z[0],
            })
        rj = l.get("resumo_jogos")
        if rj and rj["n"] >= 8:
            cand.append({
                "id": f"mando-{l['liga']}", "tipo": "mando", "liga": l["liga"],
                "peso": abs(rj["vit_mandante"] - 0.45) * 4,
                "titulo": f"Fator casa em {l['liga'].split(' (')[0]}: {rj['vit_mandante'] * 100:.0f}% de vitórias do mandante",
                "resumo": f"Amostra dos últimos {rj['n']} jogos; média de {br(rj['media_pontos'])} "
                          f"{'gols' if l['esporte'] == 'futebol' else 'pontos'} por partida.",
                "dados": rj,
            })
    for t in torneios:
        if t["acima_do_xg"]:
            j = t["acima_do_xg"][0]
            cand.append({
                "id": f"xg-{t['torneio']}", "tipo": "xg", "liga": t["torneio"], "peso": j["dif"] / 2.2,
                "titulo": f"{j['jogador']}: {j['npgols']} gols com {br(j['npxg'])} de xG na {t['torneio']}",
                "resumo": f"Converteu +{br(j['dif'])} gols acima do esperado em {j['chutes']} chutes "
                          f"(xG médio por chute {br(j['xg_por_chute'],3)}). Talento ou variância?",
                "dados": {"jogador": j, "torneio": t["torneio"], "conversao_media": t["conversao_media"]},
                "arquivo": True,
            })
        if t["zebras_xg"]:
            z = t["zebras_xg"][0]
            cand.append({
                "id": f"zxg-{t['torneio']}", "tipo": "zebra_xg", "liga": t["torneio"], "peso": z["gap"] / 1.5,
                "titulo": f"Vitória contra o xG: {z['partida']}",
                "resumo": f"O vencedor criou menos: xG de {z['xg'].replace('.', ',')}. O placar mentiu sobre o processo.",
                "dados": z, "arquivo": True,
            })
    # remove duplicatas (mesma liga vinda de APIs diferentes)
    vistos, unicos = set(), []
    for c in cand:
        k = (c["tipo"], c["liga"].split(" (")[0])
        if k not in vistos:
            vistos.add(k)
            unicos.append(c)
    cand = unicos
    # prioridade: competições em andamento > indefinidas > encerradas > arquivo histórico
    sit = {l["liga"]: l.get("situacao", "indefinida") for l in ligas}
    for c in cand:
        c["situacao"] = "arquivo" if c.get("arquivo") else sit.get(c["liga"], "indefinida")
        mult = 0.4 if c.get("arquivo") else PESO_SITUACAO.get(c["situacao"], 1.0)
        c["score"] = round(c["peso"] * mult, 3)
    # competições em andamento vêm sempre antes; dentro de cada grupo, pela força do sinal
    tier = {"andamento": 0, "indefinida": 1, "encerrada": 2, "arquivo": 3}
    cand.sort(key=lambda c: (tier.get(c["situacao"], 1), -c["score"]))
    # rotação: o tópico fica estável ao longo do dia e muda de um dia para o outro
    lp = DATA / "latest.json"
    if lp.exists() and len(cand) > 1:
        try:
            prev = json.loads(lp.read_text())
            prev_id = (prev.get("topico") or {}).get("id")
            prev_dia = (prev.get("gerado_em") or "")[:10]
            hist = sorted((DATA / "historico").glob("*.json"))
            ontem_id = None
            for h in reversed(hist):
                if h.stem < TODAY.isoformat():
                    ontem_id = (json.loads(h.read_text()).get("topico") or {}).get("id")
                    break
            if prev_dia == TODAY.isoformat() and prev_id:
                # mesmo dia: mantém o tópico se ele ainda estiver entre os mais fortes (≥ 80% do líder)
                i = next((k for k, c in enumerate(cand) if c["id"] == prev_id), None)
                if i and cand[i]["situacao"] == cand[0]["situacao"] and cand[i]["score"] >= 0.8 * cand[0]["score"]:
                    cand.insert(0, cand.pop(i))
            elif cand[0]["id"] == ontem_id:
                cand[0], cand[1] = cand[1], cand[0]
        except Exception:  # noqa: BLE001
            pass
    return cand


# --------------------------------------------------------------------------- #
#  Roteiro do áudio (≤ 4 min ≈ 520 palavras)
# --------------------------------------------------------------------------- #
LIMITE_PALAVRAS = 520


CONCEITOS = [
    ("expectativa pitagórica",
     "Bill James percebeu que pontos marcados e sofridos preveem o futuro melhor do que vitórias e derrotas. "
     "Um time que vence muitos jogos por um ponto, ou por um gol, está andando na corda bamba: na temporada seguinte, "
     "quase sempre cai para perto do que o seu saldo indicava."),
    ("regressão à média",
     "Todo resultado extremo carrega uma parte de talento e outra de sorte. Quando medimos de novo, a parte da sorte "
     "não se repete, e o número volta em direção à média. Foi apostando nisso que o Oakland comprou jogadores "
     "que vinham de uma temporada ruim, mas com bons indicadores de processo."),
    ("tamanho de amostra",
     "Cinco jogos não dizem quase nada; cinquenta começam a dizer algo. No futebol, onde há poucos gols, a amostra "
     "precisa ser ainda maior. É por isso que um analista desconfia de qualquer conclusão tirada de um torneio curto."),
    ("processo contra resultado",
     "O resultado é barulhento; o processo é estável. Gols esperados, chutes de qualidade e posse no terço final "
     "se repetem de um jogo para outro muito mais do que o placar. Quem decide olhando só o placar compra caro "
     "o que é sorte e vende barato o que é qualidade."),
    ("ineficiência de mercado",
     "A grande sacada de Moneyball não foi a estatística em si, mas notar que o mercado pagava caro por aquilo que "
     "aparecia, como média de rebatidas, e barato por aquilo que ganhava jogos, como chegar em base. "
     "No futebol de hoje, a pergunta equivalente é: qual habilidade os clubes ainda não sabem precificar?"),
]


def falado(txt):
    """Ajusta o texto para a leitura em voz alta."""
    txt = re.sub(r"(\d)–(\d)", r"\1 a \2", txt)
    txt = re.sub(r"(\d)\.(\d)", r"\1,\2", txt)
    txt = re.sub(r"\bxG\b", "xis gê", txt)
    return txt


def roteiro_modelo(top, extras):
    d = top["dados"]
    data_txt = TODAY.strftime("%d/%m")
    abertura = (f"Olá, Adriano. Aqui é o Dados e Esportes, edição de {data_txt}. "
                "A pergunta de hoje é a mesma que Billy Beane fazia em Oakland: o placar está contando a história toda, "
                "ou só a parte que dá para ver?")
    if top["tipo"] == "sorte":
        s_, z, u = d["sortudo"], d["azarado"], d["unidade"]
        corpo = (
            f"O tema do dia vem da tabela de {top['liga'].split(' (')[0]}. Olhando só a classificação, {s_['time']} parece estar exatamente "
            f"onde merece. Mas o saldo conta outra história. Com {s_.get('gp', s_.get('pf'))} marcados e "
            f"{s_.get('gc', s_.get('pa'))} sofridos, o modelo espera {br(s_.get('pts_esperados', s_.get('v_esperadas')), 1)} {u}. "
            f"O time tem {s_.get('pts', s_.get('v'))}. São {br(s_['sorte'], 1)} {u} de vantagem sobre o próprio desempenho. "
            f"No extremo oposto está {z['time']}, {br(abs(z['sorte']), 1)} {u} abaixo do que o saldo indica. "
        )
        if d.get("r") is not None:
            corpo += f"Nesta liga, a correlação entre saldo por jogo e pontos por jogo é de {br(d['r'])}. "
            corpo += ("Ou seja: o saldo explica quase tudo, e o que sobra é ruído, calendário e um pouco de sorte. "
                      if d["r"] >= 0.8 else
                      "É uma relação mais fraca do que o normal, sinal de muitos jogos decididos por detalhe. ")
        if top.get("situacao") == "andamento":
            corpo += "Como a competição está em andamento, ainda há jogos para essa diferença se corrigir. "
        elif top.get("situacao") == "encerrada":
            corpo += "Com a temporada encerrada, a pergunta passa a ser o que esperar do próximo ano. "
        corpo += ("A leitura Moneyball é direta. Se você fosse diretor esportivo, apostaria no processo do time "
                  "azarado e desconfiaria da fase do time sortudo, antes que o mercado perceba a diferença.")
    elif top["tipo"] == "xg":
        j = d["jogador"]
        corpo = (
            f"O destaque vem dos dados abertos da StatsBomb, na {d['torneio']}. {j['jogador']}, de {j['time']}, "
            f"marcou {j['npgols']} gols sem contar pênaltis, a partir de {br(j['npxg'])} de gols esperados. "
            f"Foram {j['chutes']} finalizações, com qualidade média de {br(j['xg_por_chute'], 2)} por chute. "
            f"No torneio inteiro, a conversão média foi de cerca de {d['conversao_media'] * 100:.0f} por cento. "
            "Os gols esperados são para o futebol o que o percentual de chegada em base foi para o Oakland: "
            "uma métrica que mede o processo, não só o resultado. Quem chuta bem de lugares bons vai marcar no longo "
            "prazo. Quem converte muito acima do esperado em poucos jogos pode ser craque, mas pode ser só uma boa "
            "semana. A amostra de um torneio de seleções quase nunca basta para separar as duas coisas."
        )
    elif top["tipo"] == "zebra_xg":
        x1, x2 = d["xg"].split(" x ")
        corpo = (
            f"O tema do dia é um jogo em que placar e processo discordaram: {d['partida']}, "
            f"pela {d.get('fase') or 'competição'}. Em gols esperados, a conta foi de {br(float(x1))} contra {br(float(x2))}. "
            "O vencedor criou muito menos chances de qualidade e, mesmo assim, levou o jogo. "
            "No futebol, com tão poucos gols por partida, isso acontece mais do que se imagina. "
            "Por isso, olhar só o resultado engana: um time que perde jogando melhor tende a voltar a vencer, "
            "e um que vence jogando pior está pegando crédito emprestado. Um bom departamento de análise "
            "não muda o plano de jogo por causa de uma derrota assim; muda quando o processo piora."
        )
    elif top["tipo"] == "rodada":
        corpo = (
            f"O assunto do dia vem de uma competição em andamento, {d['liga'].split(' (')[0]}: "
            f"{d['mandante']} {d['gm']} a {d['gv']} {d['visitante']}. Placares elásticos chamam atenção, mas a "
            "pergunta Moneyball é outra: quanto desse resultado se repete? Margens grandes costumam dizer mais sobre "
            "a força real dos times do que vitórias apertadas, porque dependem menos de um lance isolado. "
            "Ainda assim, um jogo é uma amostra de um. O sinal aparece quando o mesmo padrão se repete por várias rodadas."
        )
    elif top["tipo"] == "zebra":
        corpo = (
            f"O assunto do dia vem de {top['liga'].split(' (')[0]}: {d['mandante']} {d['gm']} a {d['gv']} {d['visitante']}, "
            f"com {d['gap_posicoes']} posições de diferença na tabela. Zebras chamam atenção, mas o olhar Moneyball "
            "pergunta outra coisa: esse resultado muda a nossa estimativa sobre a força dos times, ou é só variância? "
            "Um jogo isolado quase nunca deveria mudar muito a opinião. O que muda é a sequência."
        )
    else:
        corpo = (f"O tema do dia é o fator casa em {top['liga'].split(' (')[0]}. {top['resumo']} "
                 "A vantagem de jogar em casa é real, mas encolheu em várias ligas depois dos jogos sem público na "
                 "pandemia, sinal de que parte dela vinha da pressão sobre a arbitragem, e não só do conforto do estádio.")
    nome, texto = CONCEITOS[TODAY.timetuple().tm_yday % len(CONCEITOS)]
    conceito = f"Conceito do dia: {nome}. {texto}"
    radar = ""
    if extras:
        radar = "No radar da página, outros números em alta. " + " ".join(f"{e['titulo']}. {e['resumo']}" for e in extras[:3])
    fecho = ("Ganhar é o que aparece na tabela; o processo é o que se repete. "
             "Os gráficos completos estão na página. Até a próxima atualização.")
    return "\n\n".join(p for p in [abertura, corpo, conceito, radar, fecho] if p)


def gemini_texto(top, extras, base):
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        return None
    model = os.getenv("GEMINI_TEXT_MODEL", "gemini-2.5-flash")
    prompt = (
        "Você é roteirista de um podcast brasileiro de análise de dados esportivos para um fã de Moneyball. "
        f"Escreva em português do Brasil um roteiro falado de no máximo {LIMITE_PALAVRAS - 40} palavras, "
        "sem marcações, sem títulos, sem emojis, números por extenso quando soar melhor. "
        "Comece cumprimentando o Adriano, explique o tópico principal com rigor estatístico (amostra, regressão à média, "
        "processo x resultado), faça uma ponte com Moneyball sem clichê, cite brevemente até três outros destaques e "
        "encerre em uma frase. Use apenas os dados do JSON; não invente números.\n\n"
        f"TÓPICO PRINCIPAL: {json.dumps(top, ensure_ascii=False)[:6000]}\n"
        f"OUTROS DESTAQUES: {json.dumps(extras[:3], ensure_ascii=False)[:3000]}\n"
        f"RASCUNHO DE REFERÊNCIA: {base}"
    )
    body = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode()
    try:
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}",
            data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as r:
            js = json.loads(r.read())
        txt = js["candidates"][0]["content"]["parts"][0]["text"].strip()
        return txt if 120 < len(txt.split()) <= LIMITE_PALAVRAS + 40 else None
    except Exception as e:  # noqa: BLE001
        log("gemini texto", e)
        return None


def cortar(txt, n=LIMITE_PALAVRAS):
    p = txt.split()
    if len(p) <= n:
        return txt
    corte = " ".join(p[:n])
    return corte[: corte.rfind(".") + 1] or corte


def tts_gemini(texto, destino_wav):
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        return False
    import base64
    model = os.getenv("GEMINI_TTS_MODEL", "gemini-2.5-flash-preview-tts")
    voz = os.getenv("GEMINI_TTS_VOICE", "Charon")
    body = json.dumps({
        "contents": [{"parts": [{"text": "Leia em tom de podcast esportivo, ritmo natural e claro, português do Brasil:\n" + texto}]}],
        "generationConfig": {"responseModalities": ["AUDIO"],
                             "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voz}}}},
    }).encode()
    try:
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}",
            data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:
            js = json.loads(r.read())
        pcm = base64.b64decode(js["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])
        raw = destino_wav.with_suffix(".pcm")
        raw.write_bytes(pcm)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "s16le", "-ar", "24000", "-ac", "1",
                        "-i", str(raw), str(destino_wav)], check=True)
        raw.unlink(missing_ok=True)
        return True
    except Exception as e:  # noqa: BLE001
        log("gemini tts", e)
        return False


def tts_edge(texto, destino):
    voz = os.getenv("EDGE_TTS_VOICE", "pt-BR-AntonioNeural")
    try:
        subprocess.run([sys.executable, "-m", "edge_tts", "--voice", voz, "--rate", "+4%",
                        "--text", texto, "--write-media", str(destino)], check=True, timeout=300)
        return destino.exists() and destino.stat().st_size > 10_000
    except Exception as e:  # noqa: BLE001
        log("edge-tts", e)
        return False


def duracao(p):
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                              "default=nw=1:nk=1", str(p)], capture_output=True, text=True, check=True)
        return float(out.stdout.strip())
    except Exception:  # noqa: BLE001
        return None


def gerar_audio(texto):
    AUDIO.mkdir(exist_ok=True)
    final = AUDIO / "resumo.mp3"
    tmp_wav, tmp_mp3 = AUDIO / "_tmp.wav", AUDIO / "_tmp.mp3"
    motor = None
    if tts_gemini(texto, tmp_wav):
        motor, origem = "Gemini TTS", tmp_wav
    elif tts_edge(texto, tmp_mp3):
        motor, origem = "edge-tts (pt-BR-AntonioNeural)", tmp_mp3
    else:
        return None
    d = duracao(origem) or 0
    filtro = []
    if d > 238:  # garante ≤ 4 min
        filtro = ["-filter:a", f"atempo={min(d / 236, 1.25):.3f}"]
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(origem), *filtro, "-t", "240",
                    "-codec:a", "libmp3lame", "-b:a", "96k", "-ac", "1", str(final)], check=True)
    for t in (tmp_wav, tmp_mp3):
        t.unlink(missing_ok=True)
    return {"arquivo": "audio/resumo.mp3", "motor": motor, "duracao_s": round(duracao(final) or 0)}


# --------------------------------------------------------------------------- #
def main():
    DATA.mkdir(exist_ok=True)
    (DATA / "historico").mkdir(exist_ok=True)
    with cf.ThreadPoolExecutor(5) as ex:
        f_tsdb = ex.submit(coletar_thesportsdb)
        f_as = ex.submit(coletar_apisports)
        f_bdl = ex.submit(coletar_balldontlie)
        f_af = ex.submit(coletar_apifutebol)
        f_sb = ex.submit(coletar_statsbomb)
        brutas = f_tsdb.result() + f_as.result() + f_af.result()
        bdl = f_bdl.result()
        torneios = f_sb.result()
    if bdl:
        brutas.append(bdl)
    ligas = [analisar_liga(l) for l in brutas]
    ordem = {"andamento": 0, "indefinida": 1, "encerrada": 2}
    ligas.sort(key=lambda l: ordem.get(l["situacao"], 1))
    cand = em_alta(ligas, torneios)
    sem_audio = "--sem-audio" in sys.argv
    topico = cand[0] if cand else None
    roteiro, audio, base = None, None, None
    if topico:
        base = roteiro_modelo(topico, cand[1:4])
        prev = {}
        if (DATA / "latest.json").exists():
            try:
                prev = json.loads((DATA / "latest.json").read_text())
            except Exception:  # noqa: BLE001
                prev = {}
        if prev.get("roteiro_base") == base and prev.get("roteiro"):
            roteiro = prev["roteiro"]  # nada mudou: mantém o texto (e o áudio)
        else:
            g = gemini_texto(topico, cand[1:4], base)
            roteiro = cortar(g or base)
        mesmo = prev.get("roteiro") == roteiro and prev.get("audio") and (AUDIO / "resumo.mp3").exists()
        if mesmo:
            audio = prev["audio"]  # roteiro igual: reaproveita o áudio (evita inchar o repositório)
        elif not sem_audio:
            audio = gerar_audio(falado(roteiro))
    out = {
        "gerado_em": NOW.isoformat(timespec="minutes"),
        "fontes": STATUS,
        "topico": topico,
        "em_alta": cand[:10],
        "roteiro": roteiro,
        "roteiro_base": base if topico else None,
        "palavras_roteiro": len(roteiro.split()) if roteiro else 0,
        "audio": audio,
        "ligas": ligas,
        "statsbomb": torneios,
    }
    if not audio and (DATA / "latest.json").exists():
        prev = json.loads((DATA / "latest.json").read_text()).get("audio")
        if prev and (ROOT / prev.get("arquivo", "x")).exists():
            out["audio"] = {**prev, "antigo": True}
    txt = json.dumps(out, ensure_ascii=False, separators=(",", ":"))
    (DATA / "latest.json").write_text(txt)
    (DATA / "historico" / f"{TODAY.isoformat()}.json").write_text(
        json.dumps({k: out[k] for k in ("gerado_em", "topico", "em_alta", "roteiro", "fontes")}, ensure_ascii=False))
    log("ok:", len(ligas), "ligas,", len(torneios), "torneios; tópico:", topico and topico["titulo"])


if __name__ == "__main__":
    main()
