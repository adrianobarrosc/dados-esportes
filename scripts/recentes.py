"""
O que aconteceu nos últimos dias, competição por competição (ESPN, placares dia a dia, sem chave):
resultados, gols e autores, líderes estatísticos de cada jogo (pontos, rebotes, jardas, gols...),
maiores vitórias, jogos com mais gols/pontos e zebras. Dias encerrados ficam em cache.
"""
from __future__ import annotations

import datetime as dt
import json
import time
from collections import Counter, defaultdict

from base import CACHE, TODAY, get_json, log, num
from espn import E, UA, _pt

# id da matéria → (esporte/liga na ESPN, dias de janela, tipo)
COMPETICOES = {
    "espn-uefa.champions": ("soccer/uefa.champions", 10, "futebol"),
    "espn-uefa.europa": ("soccer/uefa.europa", 10, "futebol"),
    "espn-uefa.europa.conf": ("soccer/uefa.europa.conf", 10, "futebol"),
    "liga-4328": ("soccer/eng.1", 7, "futebol"),
    "liga-4331": ("soccer/ger.1", 7, "futebol"),
    "liga-4335": ("soccer/esp.1", 7, "futebol"),
    "liga-4332": ("soccer/ita.1", 7, "futebol"),
    "liga-4334": ("soccer/fra.1", 7, "futebol"),
    "liga-4351": ("soccer/bra.1", 10, "futebol"),
    "espn-bra.2": ("soccer/bra.2", 10, "futebol"),
    "nfl": ("football/nfl", 8, "eua"),
    "nba": ("basketball/nba", 3, "eua"),
    "nhl": ("hockey/nhl", 3, "eua"),
    "mlb": ("baseball/mlb", 3, "eua"),
}

CATEGORIAS = {  # nomes da ESPN → português
    "points": "pontos", "rebounds": "rebotes", "assists": "assistências", "pointsPerGame": "pontos",
    "passingYards": "jardas de passe", "rushingYards": "jardas corridas", "receivingYards": "jardas recebidas",
    "goals": "gols", "saves": "defesas", "pointsLeader": "pontos", "hits": "rebatidas", "homeRuns": "home runs",
    "RBIs": "corridas impulsionadas", "RBI": "corridas impulsionadas", "strikeouts": "strikeouts",
    "goalsLeader": "gols", "assistsLeader": "assistências",
}


def _lideres(c, lados):
    """Líderes estatísticos do jogo, venham no nível da partida ou de cada equipe."""
    out = []
    ids = {str(x["team"].get("id")): x.get("homeAway") for x in c.get("competitors", [])}

    def add(bloco, lado):
        for cat in bloco or []:
            nome = cat.get("name") or cat.get("abbreviation") or ""
            for ld in (cat.get("leaders") or [])[:1]:
                atl = (ld.get("athlete") or {}).get("displayName") or (ld.get("athlete") or {}).get("shortName")
                if not atl:
                    continue
                ld_lado = lado or ids.get(str((ld.get("team") or {}).get("id")))
                out.append({"cat": CATEGORIAS.get(nome, cat.get("displayName") or nome), "chave": nome, "atleta": atl,
                            "valor": num(ld.get("value"), None), "texto": ld.get("displayValue"),
                            "time": _pt(lados[ld_lado]["team"].get("displayName")) if ld_lado in lados else None})
    add(c.get("leaders"), None)
    for x in c.get("competitors", []):
        add(x.get("leaders"), x.get("homeAway"))
    return out


def _jogo(ev, tipo):
    c = (ev.get("competitions") or [{}])[0]
    if not ev.get("status", {}).get("type", {}).get("completed"):
        return None
    lados = {x.get("homeAway"): x for x in c.get("competitors", [])}
    if "home" not in lados or "away" not in lados:
        return None
    h, a = lados["home"], lados["away"]
    j = {"data": ev.get("date", "")[:10], "mandante": _pt(h["team"].get("displayName")),
         "visitante": _pt(a["team"].get("displayName")), "gm": int(num(h.get("score"))), "gv": int(num(a.get("score"))),
         "nota": next((n.get("headline") for n in c.get("notes") or [] if n.get("headline")), None),
         "lideres": _lideres(c, lados)}
    if tipo == "futebol":
        gols = []
        for d in c.get("details") or []:
            if d.get("scoringPlay") or (d.get("type") or {}).get("text", "").lower().startswith("goal"):
                atl = [x.get("displayName") for x in d.get("athletesInvolved") or [] if x.get("displayName")]
                lado = "home" if str((d.get("team") or {}).get("id")) == str(h["team"].get("id")) else "away"
                gols.append({"atleta": atl[0] if atl else None, "min": (d.get("clock") or {}).get("displayValue"),
                             "time": j["mandante"] if lado == "home" else j["visitante"],
                             "contra": bool(d.get("ownGoal")), "penalti": bool(d.get("penaltyKick"))})
        j["gols"] = gols

        def st(x, nome):
            for s in x.get("statistics") or []:
                if s.get("name") == nome:
                    return num(s.get("displayValue"), None)
            return None
        j["alvo"] = [st(h, "shotsOnTarget"), st(a, "shotsOnTarget")]
        j["posse"] = [st(h, "possessionPct"), st(a, "possessionPct")]
    return j


def coletar(tempo_max=180):
    cpath = CACHE / "espn_recentes.json"
    try:
        cache = json.loads(cpath.read_text())
    except Exception:  # noqa: BLE001
        cache = {}
    fim, chamadas = time.time() + tempo_max, 0
    jogos = defaultdict(list)
    for mid, (caminho, dias, tipo) in COMPETICOES.items():
        for i in range(dias + 1):
            dia = TODAY - dt.timedelta(days=i)
            chave = f"{caminho}|{dia.isoformat()}"
            fechado = dia < TODAY - dt.timedelta(days=1)
            if not (chave in cache and fechado) and time.time() < fim:
                try:
                    js = get_json(f"{E}/site/v2/sports/{caminho}/scoreboard?dates={dia.strftime('%Y%m%d')}", UA, retries=1)
                    cache[chave] = [g for g in (_jogo(ev, tipo) for ev in js.get("events") or []) if g]
                except Exception as e:  # noqa: BLE001
                    log("espn recentes", chave, e)
                chamadas += 1
                time.sleep(0.2)
            jogos[mid] += cache.get(chave, [])
    corte = (TODAY - dt.timedelta(days=16)).isoformat()
    cache = {k: v for k, v in cache.items() if k.split("|")[1] >= corte}
    cpath.write_text(json.dumps(cache, ensure_ascii=False))
    return {mid: sorted(v, key=lambda g: g["data"]) for mid, v in jogos.items()}, chamadas


def analisar(mid, jogos, posicoes=None):
    """Resumo do período recente de uma competição. `posicoes`: {time: posição na tabela} para achar zebras."""
    if not jogos:
        return None
    caminho, dias, tipo = COMPETICOES[mid]
    posicoes = posicoes or {}
    dec = [g for g in jogos if g["gm"] != g["gv"]]
    maior = max(jogos, key=lambda g: (abs(g["gm"] - g["gv"]), g["gm"] + g["gv"]))
    mais = max(jogos, key=lambda g: g["gm"] + g["gv"])
    zebras = []
    for g in dec:
        venc, perd = (g["mandante"], g["visitante"]) if g["gm"] > g["gv"] else (g["visitante"], g["mandante"])
        pv, pp = posicoes.get(venc), posicoes.get(perd)
        if pv and pp and pv - pp >= max(5, len(posicoes) // 4):
            zebras.append({**{k: g[k] for k in ("data", "mandante", "gm", "gv", "visitante")},
                           "vencedor": venc, "pos_vencedor": pv, "pos_perdedor": pp})
    zebras.sort(key=lambda z: -(z["pos_vencedor"] - z["pos_perdedor"]))
    # atuações individuais: maior valor de cada categoria no período
    porcat = defaultdict(list)
    for g in jogos:
        for ld in g.get("lideres", []):
            if ld["valor"] is not None:
                porcat[ld["cat"]].append({**ld, "jogo": f"{g['mandante']} {g['gm']}–{g['gv']} {g['visitante']}", "data": g["data"]})
    atuacoes = {cat: sorted(v, key=lambda x: -x["valor"])[:8] for cat, v in porcat.items() if len(v) >= 2}
    artilheiros = []
    if tipo == "futebol":
        cont = Counter((x["atleta"], x["time"]) for g in jogos for x in g.get("gols", []) if x["atleta"] and not x["contra"])
        artilheiros = [{"atleta": a, "time": t, "gols": n} for (a, t), n in cont.most_common(8)]
    ult = jogos[-1]["data"]
    rodada = [g for g in jogos if g["data"] >= (dt.date.fromisoformat(ult) - dt.timedelta(days=3)).isoformat()]
    resumo = lambda g: {k: g.get(k) for k in ("data", "mandante", "gm", "gv", "visitante", "nota")}  # noqa: E731
    return {
        "periodo": [jogos[0]["data"], ult], "dias": dias, "n": len(jogos), "tipo": tipo,
        "ultimos": [dict(resumo(g), gols=[f"{x['atleta']} {x['min'] or ''}".strip() for x in g.get("gols", []) if x["atleta"]][:6])
                    for g in reversed(rodada[-16:])],
        "maior_vitoria": resumo(maior), "mais_gols": resumo(mais), "zebras": zebras[:3],
        "media": round(sum(g["gm"] + g["gv"] for g in jogos) / len(jogos), 2),
        "vit_mandante": round(sum(1 for g in jogos if g["gm"] > g["gv"]) / len(jogos), 3),
        "atuacoes": atuacoes, "artilheiros": artilheiros,
        "dias_desde_ultimo": (TODAY - dt.date.fromisoformat(ult)).days,
    }
