"""
API-SPORTS (plano gratuito): só libera de ontem a amanhã. A cada coleta guardamos os jogos encerrados das
principais ligas e as estatísticas de cada um (chutes, posse, xG quando houver). O acervo cresce dia a dia
em data/cache/as_jogos.json — é ele que alimenta a matéria "Placar x volume de jogo".
Orçamento: 100 requisições/dia → no máximo ~12 por coleta (8 coletas/dia).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import time

from base import CACHE, TODAY, get_json, num

LIGAS = {39: "Premier League", 140: "La Liga", 135: "Serie A", 78: "Bundesliga", 61: "Ligue 1",
         2: "Champions League", 3: "Liga Europa", 71: "Brasileirão", 94: "Primeira Liga", 88: "Eredivisie",
         13: "Libertadores", 73: "Copa do Brasil"}
BASE = "https://v3.football.api-sports.io"
ARQ = CACHE / "as_jogos.json"
MAX_STATS = int(os.getenv("AS_MAX_STATS", "9"))

STAT_MAP = {"Total Shots": "chutes", "Shots on Goal": "no_alvo", "Ball Possession": "posse",
            "expected_goals": "xg", "Corner Kicks": "escanteios", "Shots insidebox": "chutes_area",
            "Goalkeeper Saves": "defesas", "Total passes": "passes", "Passes %": "passes_pct"}


def _stat(v):
    if v is None:
        return None
    if isinstance(v, str):
        v = v.replace("%", "").strip()
    return num(v, None)


def coletar():
    key = os.getenv("API_SPORTS_KEY")
    acervo = json.loads(ARQ.read_text()) if ARQ.exists() else {}
    if not key:
        return acervo, False, "sem chave (defina o segredo API_SPORTS_KEY)", 0
    h = {"x-apisports-key": key}
    usadas, erros = 0, []
    for dia in (TODAY - dt.timedelta(days=1), TODAY):
        try:
            js = get_json(f"{BASE}/fixtures?date={dia.isoformat()}&timezone=America/Sao_Paulo", h)
            usadas += 1
        except Exception as e:  # noqa: BLE001
            erros.append(str(e)[:80])
            continue
        if js.get("errors"):
            erros.append(json.dumps(js["errors"], ensure_ascii=False)[:120])
            continue
        for f in js.get("response") or []:
            lid = f["league"]["id"]
            if lid not in LIGAS or f["fixture"]["status"]["short"] not in ("FT", "AET", "PEN"):
                continue
            fid = str(f["fixture"]["id"])
            reg = acervo.get(fid, {})
            reg.update({
                "id": fid, "data": f["fixture"]["date"][:10], "liga": LIGAS[lid], "liga_id": lid,
                "temporada": f["league"]["season"], "rodada": f["league"].get("round"),
                "mandante": f["teams"]["home"]["name"], "visitante": f["teams"]["away"]["name"],
                "gm": f["goals"]["home"], "gv": f["goals"]["away"],
            })
            acervo[fid] = reg
    # estatísticas: prioriza os jogos mais recentes das ligas principais
    pend = sorted([r for r in acervo.values() if "stats" not in r], key=lambda r: (r["liga_id"] not in (39, 140, 135, 78, 61, 71, 2), r["data"]), reverse=False)
    pend.sort(key=lambda r: r["data"], reverse=True)
    for r in pend[:MAX_STATS]:
        try:
            js = get_json(f"{BASE}/fixtures/statistics?fixture={r['id']}", h)
            usadas += 1
            time.sleep(1.2)
        except Exception as e:  # noqa: BLE001
            erros.append(str(e)[:80])
            continue
        if js.get("errors"):
            erros.append(json.dumps(js["errors"], ensure_ascii=False)[:120])
            break
        resp = js.get("response") or []
        if len(resp) != 2:
            r["stats"] = None
            continue
        st_ = {}
        for lado, bloco in zip(("m", "v"), resp):
            for item in bloco.get("statistics") or []:
                k = STAT_MAP.get(item.get("type"))
                if k:
                    st_[f"{k}_{lado}"] = _stat(item.get("value"))
        r["stats"] = st_
    # mantém 60 dias
    corte = (TODAY - dt.timedelta(days=60)).isoformat()
    acervo = {k: v for k, v in acervo.items() if v.get("data", "") >= corte}
    ARQ.write_text(json.dumps(acervo, ensure_ascii=False))
    n = sum(1 for r in acervo.values() if r.get("stats"))
    ok = bool(acervo)
    msg = f"{len(acervo)} jogos no acervo, {n} com estatísticas ({usadas} chamadas nesta coleta)"
    if erros and not ok:
        msg = "; ".join(erros)[:200]
    return acervo, ok, msg, len(acervo)


def analisar(acervo):
    jogos = [r for r in acervo.values() if r.get("stats") and r["stats"].get("chutes_m") is not None]
    if len(jogos) < 4:
        return None
    linhas = []
    for r in jogos:
        s = r["stats"]
        cm, cv = int(s.get("chutes_m") or 0), int(s.get("chutes_v") or 0)
        am, av = int(s.get("no_alvo_m") or 0), int(s.get("no_alvo_v") or 0)
        xm, xv = s.get("xg_m"), s.get("xg_v")
        res = "m" if r["gm"] > r["gv"] else "v" if r["gv"] > r["gm"] else "e"
        dom = "m" if (xm is not None and xv is not None and xm > xv) or (xm is None and am > av) else \
              "v" if (xm is not None and xv is not None and xv > xm) or (xm is None and av > am) else "e"
        linhas.append({**{k: r[k] for k in ("id", "data", "liga", "mandante", "visitante", "gm", "gv")},
                       "chutes": [cm, cv], "no_alvo": [am, av], "posse": [int(s["posse_m"]) if s.get("posse_m") is not None else None,
                                 int(s["posse_v"]) if s.get("posse_v") is not None else None],
                       "xg": [xm, xv] if xm is not None else None,
                       "contra_o_jogo": res != "e" and dom != "e" and res != dom})
    linhas.sort(key=lambda x: x["data"], reverse=True)
    n = len(linhas)
    contra = [l for l in linhas if l["contra_o_jogo"]]
    tot_alvo = sum(sum(l["no_alvo"]) for l in linhas)
    tot_gols = sum(l["gm"] + l["gv"] for l in linhas)
    tot_chutes = sum(sum(l["chutes"]) for l in linhas)
    com_xg = [l for l in linhas if l["xg"]]
    mais_posse_venceu = sum(1 for l in linhas if l["posse"][0] is not None and l["gm"] != l["gv"] and
                            ((l["posse"][0] > 50) == (l["gm"] > l["gv"])))
    decididos = sum(1 for l in linhas if l["posse"][0] is not None and l["gm"] != l["gv"] and l["posse"][0] != 50)
    return {
        "n": n, "jogos": linhas[:24], "contra_o_jogo": contra[:8], "pct_contra": round(len(contra) / n, 3),
        "conv_alvo": round(tot_gols / tot_alvo, 3) if tot_alvo else None,
        "conv_chute": round(tot_gols / tot_chutes, 3) if tot_chutes else None,
        "tem_xg": bool(com_xg), "xg_total": round(sum(sum(l["xg"]) for l in com_xg), 2) if com_xg else None,
        "gols_com_xg": sum(l["gm"] + l["gv"] for l in com_xg),
        "posse_vence": round(mais_posse_venceu / decididos, 3) if decididos else None,
        "periodo": [linhas[-1]["data"], linhas[0]["data"]],
        "ligas": sorted({l["liga"] for l in linhas}),
    }
