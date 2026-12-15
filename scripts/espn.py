"""
ESPN (API pública, sem chave): classificações de Champions, Europa, Conference, Série B, NFL, NBA, MLB e NHL,
e jogos de seleções (amistosos e Nations League), consultados dia a dia com cache dos dias já encerrados.
"""
from __future__ import annotations

import datetime as dt
import json
import time

from base import CACHE, TODAY, get_json, linreg, log, mark, num, pearson, pythag

E = "https://site.api.espn.com/apis"
UA = {"User-Agent": "Mozilla/5.0 (dados-esportes)"}

# futebol com tabela de liga: (slug ESPN, id da matéria, nome, região, rodadas)
TABELAS = [
    ("uefa.champions", "UEFA Champions League", "Europa", 8),
    ("uefa.europa", "UEFA Europa League", "Europa", 8),
    ("uefa.europa.conf", "UEFA Conference League", "Europa", 6),
    ("bra.2", "Brasileirão Série B", "Brasil", 38),
]
# ligas americanas: (id, esporte/liga ESPN, nome, expoente pitagórico, unidade)
AMERICANAS = [
    ("nfl", "football/nfl", "NFL", 2.37, "pontos"),
    ("nba", "basketball/nba", "NBA", 13.91, "pontos"),
    ("mlb", "baseball/mlb", "MLB", 1.83, "corridas"),
    ("nhl", "hockey/nhl", "NHL", 2.05, "gols"),
]
SELECOES = ["fifa.friendly", "uefa.nations", "concacaf.nations.league"]
JANELA_SELECOES = 90  # dias


def _standings(caminho):
    js = get_json(f"{E}/v2/sports/{caminho}/standings", UA, retries=1)
    ents = []
    for g in js.get("children") or [js]:
        for sub in g.get("children") or [g]:
            ents += (sub.get("standings") or {}).get("entries") or []
    temporada = (js.get("seasons") or [{}])[0]
    linhas = []
    for e in ents:
        s = {x.get("name"): x.get("value") for x in e.get("stats", [])}
        linhas.append({"time": e["team"].get("displayName"), "s": s})
    return linhas, temporada


def _fase(temporada):
    """'andamento' ou 'encerrada' pela data de fim da temporada regular informada pela ESPN."""
    for t in temporada.get("types") or []:
        if t.get("abbreviation") in ("reg",) or t.get("id") == "2":
            fim = (t.get("endDate") or "")[:10]
            if fim and fim < TODAY.isoformat():
                return "encerrada"
            return "andamento"
    return "andamento"


# --------------------------------------------------------------------------- #
#  Futebol: tabela de liga
# --------------------------------------------------------------------------- #
def tabela_futebol(slug, nome, regiao, rodadas):
    linhas, temp = _standings(f"soccer/{slug}")
    T = []
    for ln in linhas:
        s = ln["s"]
        j = int(num(s.get("gamesPlayed")))
        T.append({"time": ln["time"], "pts": int(num(s.get("points"))), "j": j, "v": int(num(s.get("wins"))),
                  "e": int(num(s.get("ties"))), "d": int(num(s.get("losses"))), "gp": int(num(s.get("pointsFor"))),
                  "gc": int(num(s.get("pointsAgainst"))), "rank": int(num(s.get("rank"), 99))})
    T = [t for t in T if t["j"] > 0]
    if len(T) < 6:
        return None
    T.sort(key=lambda t: (t["rank"], -t["pts"], -(t["gp"] - t["gc"])))
    for i, t in enumerate(T, 1):
        t["pos"] = i
        t["sg"] = t["gp"] - t["gc"]
        t["forma"] = ""
        t.pop("rank")
    xs = [t["sg"] / t["j"] for t in T]
    ys = [t["pts"] / t["j"] for t in T]
    b, a = linreg(xs, ys)
    r = pearson(xs, ys)
    sorte = sorted(({"time": t["time"], "pts": t["pts"], "esperados": round((a + b * t["sg"] / t["j"]) * t["j"], 1),
                     "dif": round(t["pts"] - (a + b * t["sg"] / t["j"]) * t["j"], 1), "gp": t["gp"], "gc": t["gc"],
                     "j": t["j"]} for t in T), key=lambda s: -s["dif"])
    jogos = sum(t["j"] for t in T) / 2
    gols = sum(t["gp"] for t in T)
    rodada = max(t["j"] for t in T)
    encerrada = min(t["j"] for t in T) >= rodadas
    ano = (temp.get("displayName") or str(temp.get("year") or TODAY.year)).split(" ")[0]
    if slug.startswith("uefa"):
        ano = f"{temp.get('year', TODAY.year)}-{int(temp.get('year', TODAY.year)) + 1}"
    lider, vice = T[0], T[1]
    return {
        "id": f"espn-{slug}", "liga": nome, "pais": regiao, "temporada": ano, "fonte": "ESPN (classificação)",
        "situacao": "encerrada" if encerrada else "andamento", "rodada": rodada, "rodadas": rodadas,
        "jogos_disputados": int(jogos), "n_times": len(T), "tabela": T, "sorte": sorte,
        "r_saldo_pontos": round(r, 3) if r is not None else None,
        "quadrante": [{"time": t["time"], "gp_j": round(t["gp"] / t["j"], 2), "gc_j": round(t["gc"] / t["j"], 2),
                       "pos": t["pos"]} for t in T],
        "gols": {"media": round(gols / jogos, 2) if jogos else 0},
        "lider": lider["time"], "vice": vice["time"], "diferenca_lider": max(0, lider["pts"] - vice["pts"]),
        "melhor_ataque": max(T, key=lambda t: t["gp"] / t["j"])["time"],
        "melhor_defesa": min(T, key=lambda t: t["gc"] / t["j"])["time"],
    }


# --------------------------------------------------------------------------- #
#  Ligas americanas: expectativa pitagórica
# --------------------------------------------------------------------------- #
def liga_americana(lid, caminho, nome, k, unidade):
    linhas, temp = _standings(caminho)
    sorte, jogos = [], 0
    for ln in linhas:
        s = ln["s"]
        v, d = int(num(s.get("wins"))), int(num(s.get("losses")))
        emp = int(num(s.get("ties")))
        if lid == "nhl":
            d += int(num(s.get("otLosses") or s.get("overtimeLosses")))
        j = v + d + emp
        if j == 0:
            continue
        pf, pa = int(num(s.get("pointsFor"))), int(num(s.get("pointsAgainst")))
        p = pythag(pf, pa, k)
        sorte.append({"time": ln["time"], "v": v, "d": d, "pf": pf, "pa": pa, "j": j,
                      "esperadas": round(p * j, 1), "dif": round(v + emp / 2 - p * j, 1), "pyth": round(p, 3)})
        jogos += j
    if len(sorte) < 8 or jogos < 40:
        return None
    sorte.sort(key=lambda x: -x["dif"])
    melhor = max(sorte, key=lambda x: x["v"] / x["j"])
    return {"id": lid, "liga": nome, "temporada": temp.get("displayName") or str(temp.get("year")),
            "situacao": _fase(temp), "n_jogos": jogos // 2, "sorte": sorte, "expoente": k, "unidade": unidade,
            "melhor_campanha": {"time": melhor["time"], "v": melhor["v"], "d": melhor["d"]},
            "fonte": "ESPN (classificação)"}


# --------------------------------------------------------------------------- #
#  Seleções: jogos dos últimos 90 dias
# --------------------------------------------------------------------------- #
PAISES = {
    "Brazil": "Brasil", "Argentina": "Argentina", "Uruguay": "Uruguai", "Colombia": "Colômbia", "Chile": "Chile",
    "Ecuador": "Equador", "Paraguay": "Paraguai", "Peru": "Peru", "Bolivia": "Bolívia", "Venezuela": "Venezuela",
    "Mexico": "México", "United States": "Estados Unidos", "USA": "Estados Unidos", "Canada": "Canadá",
    "Costa Rica": "Costa Rica", "Panama": "Panamá", "Jamaica": "Jamaica", "Honduras": "Honduras",
    "Spain": "Espanha", "France": "França", "Germany": "Alemanha", "England": "Inglaterra", "Italy": "Itália",
    "Portugal": "Portugal", "Netherlands": "Holanda", "Belgium": "Bélgica", "Croatia": "Croácia", "Switzerland": "Suíça",
    "Denmark": "Dinamarca", "Sweden": "Suécia", "Norway": "Noruega", "Poland": "Polônia", "Austria": "Áustria",
    "Czechia": "Tchéquia", "Czech Republic": "Tchéquia", "Serbia": "Sérvia", "Scotland": "Escócia", "Wales": "País de Gales",
    "Ireland": "Irlanda", "Republic of Ireland": "Irlanda", "Northern Ireland": "Irlanda do Norte", "Turkey": "Turquia",
    "Türkiye": "Turquia", "Ukraine": "Ucrânia", "Greece": "Grécia", "Hungary": "Hungria", "Romania": "Romênia",
    "Slovakia": "Eslováquia", "Slovenia": "Eslovênia", "Finland": "Finlândia", "Iceland": "Islândia", "Albania": "Albânia",
    "Georgia": "Geórgia", "Russia": "Rússia", "Bosnia-Herzegovina": "Bósnia", "North Macedonia": "Macedônia do Norte",
    "Japan": "Japão", "South Korea": "Coreia do Sul", "Korea Republic": "Coreia do Sul", "Australia": "Austrália",
    "Saudi Arabia": "Arábia Saudita", "Iran": "Irã", "Qatar": "Catar", "Morocco": "Marrocos", "Senegal": "Senegal",
    "Egypt": "Egito", "Nigeria": "Nigéria", "Ghana": "Gana", "Cameroon": "Camarões", "Ivory Coast": "Costa do Marfim",
    "Algeria": "Argélia", "Tunisia": "Tunísia", "South Africa": "África do Sul", "New Zealand": "Nova Zelândia",
    "Dominican Republic": "República Dominicana", "China PR": "China", "China": "China", "India": "Índia",
}


def _pt(nome):
    return PAISES.get(nome, nome)


def _jogo(ev, liga):
    c = ev["competitions"][0]
    if not ev.get("status", {}).get("type", {}).get("completed"):
        return None
    lados = {x.get("homeAway"): x for x in c.get("competitors", [])}
    if "home" not in lados or "away" not in lados:
        return None
    h, a = lados["home"], lados["away"]

    def st(x, nome):
        for s in x.get("statistics") or []:
            if s.get("name") == nome:
                return num(s.get("displayValue"), None)
        return None
    return {"data": ev.get("date", "")[:10], "liga": liga, "mandante": _pt(h["team"].get("displayName")),
            "visitante": _pt(a["team"].get("displayName")), "gm": int(num(h.get("score"))), "gv": int(num(a.get("score"))),
            "neutro": bool(c.get("neutralSite")),
            "alvo": [st(h, "shotsOnTarget"), st(a, "shotsOnTarget")], "chutes": [st(h, "totalShots"), st(a, "totalShots")]}


def coletar_selecoes(tempo_max=150):
    cpath = CACHE / "espn_selecoes.json"
    try:
        cache = json.loads(cpath.read_text())
    except Exception:  # noqa: BLE001
        cache = {}
    fim = time.time() + tempo_max
    inicio = TODAY - dt.timedelta(days=JANELA_SELECOES)
    chamadas = 0
    for i in range(JANELA_SELECOES + 1):
        dia = TODAY - dt.timedelta(days=i)  # do mais recente para o mais antigo
        for liga in SELECOES:
            chave = f"{liga}|{dia.isoformat()}"
            fechado = dia < TODAY - dt.timedelta(days=2)
            if chave in cache and fechado:
                continue
            if time.time() > fim:
                break
            try:
                js = get_json(f"{E}/site/v2/sports/soccer/{liga}/scoreboard?dates={dia.strftime('%Y%m%d')}", UA, retries=1)
                cache[chave] = [j for j in (_jogo(ev, liga) for ev in js.get("events") or []) if j]
            except Exception as e:  # noqa: BLE001
                log("espn seleções", chave, e)
            chamadas += 1
            time.sleep(0.25)
    cache = {k: v for k, v in cache.items() if k.split("|")[1] >= inicio.isoformat()}
    cpath.write_text(json.dumps(cache, ensure_ascii=False))
    jogos = sorted((j for v in cache.values() for j in v), key=lambda j: j["data"])
    return jogos, chamadas


NOMES_LIGA = {"fifa.friendly": "Amistoso", "uefa.nations": "Liga das Nações", "concacaf.nations.league": "Liga das Nações da Concacaf"}


def analisar_selecoes(jogos):
    if len(jogos) < 10:
        return None
    n = len(jogos)
    T = {}
    for g in jogos:
        for me, gp, gc in ((g["mandante"], g["gm"], g["gv"]), (g["visitante"], g["gv"], g["gm"])):
            t = T.setdefault(me, {"time": me, "j": 0, "v": 0, "e": 0, "d": 0, "gp": 0, "gc": 0})
            t["j"] += 1
            t["gp"] += gp
            t["gc"] += gc
            t["v" if gp > gc else "e" if gp == gc else "d"] += 1
    for t in T.values():
        t["pts"] = 3 * t["v"] + t["e"]
        t["ppj"] = round(t["pts"] / t["j"], 2)
        t["sg"] = t["gp"] - t["gc"]
    ranking = sorted((t for t in T.values() if t["j"] >= 3), key=lambda t: (-t["ppj"], -t["sg"]))
    nao_neutros = [g for g in jogos if not g["neutro"]]
    vm = sum(1 for g in nao_neutros if g["gm"] > g["gv"])
    com_alvo = [g for g in jogos if None not in g["alvo"] and g["gm"] != g["gv"] and g["alvo"][0] != g["alvo"][1]]
    contra = [g for g in com_alvo if (g["gm"] > g["gv"]) != (g["alvo"][0] > g["alvo"][1])]
    goleada = max(jogos, key=lambda g: (abs(g["gm"] - g["gv"]), g["gm"] + g["gv"]))
    brasil = [g for g in jogos if "Brasil" in (g["mandante"], g["visitante"])]
    return {
        "id": "selecoes", "periodo": [jogos[0]["data"], jogos[-1]["data"]], "n": n,
        "competicoes": sorted({NOMES_LIGA.get(g["liga"], g["liga"]) for g in jogos}),
        "media_gols": round(sum(g["gm"] + g["gv"] for g in jogos) / n, 2),
        "vit_mandante": round(vm / len(nao_neutros), 3) if nao_neutros else None,
        "empates": round(sum(1 for g in jogos if g["gm"] == g["gv"]) / n, 3),
        "contra_o_jogo": round(len(contra) / len(com_alvo), 3) if com_alvo else None, "n_com_alvo": len(com_alvo),
        "exemplos_contra": [{k: g[k] for k in ("data", "mandante", "gm", "gv", "visitante", "alvo")} for g in contra[-4:]],
        "goleada": {k: goleada[k] for k in ("data", "mandante", "gm", "gv", "visitante")},
        "ranking": ranking[:12], "pior": ranking[-5:] if len(ranking) > 12 else [],
        "brasil": [{k: g[k] for k in ("data", "liga", "mandante", "gm", "gv", "visitante")} for g in brasil][-6:],
        "ultimos": [{k: g[k] for k in ("data", "mandante", "gm", "gv", "visitante")} for g in jogos[-8:]],
    }


# --------------------------------------------------------------------------- #
def coletar():
    """Devolve (tabelas_futebol, americanas{id: dados}, selecoes)."""
    tabs, amer, msgs = [], {}, []
    for slug, nome, regiao, rod in TABELAS:
        try:
            t = tabela_futebol(slug, nome, regiao, rod)
            if t:
                tabs.append(t)
                msgs.append(f"{nome}: {t['rodada']} jogos por time")
        except Exception as e:  # noqa: BLE001
            log("espn", slug, e)
            msgs.append(f"{nome}: erro")
        time.sleep(0.5)
    for lid, caminho, nome, k, un in AMERICANAS:
        try:
            a = liga_americana(lid, caminho, nome, k, un)
            if a:
                amer[lid] = a
                msgs.append(f"{nome}: {a['n_jogos']} jogos")
        except Exception as e:  # noqa: BLE001
            log("espn", lid, e)
            msgs.append(f"{nome}: erro")
        time.sleep(0.5)
    sel = None
    try:
        jogos, ch = coletar_selecoes()
        sel = analisar_selecoes(jogos)
        msgs.append(f"Seleções: {len(jogos)} jogos em {JANELA_SELECOES} dias ({ch} consultas)")
    except Exception as e:  # noqa: BLE001
        log("espn seleções", e)
        msgs.append("Seleções: erro")
    mark("ESPN", bool(tabs or amer or sel), "; ".join(msgs)[:400], len(tabs) + len(amer) + (1 if sel else 0))
    return tabs, amer, sel
