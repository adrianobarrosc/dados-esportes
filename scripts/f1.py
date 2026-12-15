"""
Fórmula 1 pela Jolpica (sucessora aberta da Ergast): classificação de pilotos, resultados e calendário da
temporada atual. Análise Moneyball: pontos reais x pontos esperados pela posição de largada.
"""
from __future__ import annotations

import time
from collections import defaultdict

from base import TODAY, get_json, log, mark, num

J = "https://api.jolpi.ca/ergast/f1"
TERMINOU = ("Finished", "Lapped")


def _terminou(status):
    return status in TERMINOU or status.startswith("+")


def coletar():
    ano = TODAY.year
    try:
        cal = get_json(f"{J}/{ano}.json", retries=1)["MRData"]["RaceTable"]["Races"]
        time.sleep(0.6)
        st = get_json(f"{J}/{ano}/driverStandings.json", retries=1)["MRData"]["StandingsTable"]["StandingsLists"]
        corridas, off, total = {}, 0, 1
        while off < total and off < 1500:
            time.sleep(0.6)
            js = get_json(f"{J}/{ano}/results.json?limit=100&offset={off}", retries=1)["MRData"]
            total = int(js.get("total", 0))
            for r in js["RaceTable"]["Races"]:
                corridas.setdefault(r["round"], {"nome": r["raceName"], "data": r["date"], "res": []})["res"] += r["Results"]
            off += 100
    except Exception as e:  # noqa: BLE001
        mark("Jolpica (F1)", False, f"erro: {e}"[:200])
        return None
    if not st or not corridas:
        mark("Jolpica (F1)", False, f"sem corridas de {ano} ainda")
        return None
    mark("Jolpica (F1)", True, f"{len(corridas)} de {len(cal)} corridas de {ano}", len(corridas))
    return analisar(ano, cal, st[0], corridas)


def analisar(ano, cal, st, corridas):
    # pontos médios por posição de largada na temporada
    por_grid = defaultdict(list)
    for c in corridas.values():
        for r in c["res"]:
            g = int(num(r.get("grid")))
            if g > 0:
                por_grid[g].append(num(r.get("points")))
    media_grid = {g: sum(v) / len(v) for g, v in por_grid.items()}
    P = {}
    for rnd, c in sorted(corridas.items(), key=lambda x: int(x[0])):
        for r in c["res"]:
            nome = f"{r['Driver']['givenName']} {r['Driver']['familyName']}"
            p = P.setdefault(nome, {"piloto": nome, "equipe": r["Constructor"]["name"], "corridas": 0, "pts": 0.0,
                                    "esperados": 0.0, "ganhas": [], "podios": 0, "abandonos": 0, "vitorias": 0})
            p["equipe"] = r["Constructor"]["name"]
            p["corridas"] += 1
            p["pts"] += num(r.get("points"))
            g, pos = int(num(r.get("grid"))), int(num(r.get("position")))
            if g > 0:
                p["esperados"] += media_grid.get(g, 0)
            if _terminou(r.get("status", "")):
                if g > 0:
                    p["ganhas"].append(g - pos)
            else:
                p["abandonos"] += 1
            if pos <= 3:
                p["podios"] += 1
            if pos == 1:
                p["vitorias"] += 1
    pil = []
    for p in P.values():
        if p["corridas"] < max(3, len(corridas) // 3):
            continue
        g = p.pop("ganhas")
        p["pos_ganhas"] = round(sum(g) / len(g), 2) if g else 0
        p["dif"] = round(p["pts"] - p["esperados"], 1)
        p["pts"] = round(p["pts"], 1)
        p["esperados"] = round(p["esperados"], 1)
        pil.append(p)
    pil.sort(key=lambda p: -p["dif"])
    classif = [{"pos": int(d["position"]), "piloto": f"{d['Driver']['givenName']} {d['Driver']['familyName']}",
                "equipe": d["Constructors"][-1]["name"] if d.get("Constructors") else "", "pts": num(d["points"]),
                "vitorias": int(num(d["wins"]))} for d in st["DriverStandings"]]
    ult = max(corridas.items(), key=lambda x: int(x[0]))[1]
    encerrada = len(corridas) >= len(cal) or (cal and cal[-1]["date"] < TODAY.isoformat() and len(corridas) >= len(cal) - 1)
    lider, vice = classif[0], classif[1]
    return {"id": "f1", "temporada": str(ano), "situacao": "encerrada" if encerrada else "andamento",
            "corridas_disputadas": len(corridas), "corridas_total": len(cal),
            "ultima": {"nome": ult["nome"], "data": ult["data"],
                       "podio": [f"{r['Driver']['familyName']}" for r in ult["res"][:3]],
                       "resultado": [{"pos": int(num(r.get("position"))), "piloto": f"{r['Driver']['givenName']} {r['Driver']['familyName']}",
                                      "equipe": r["Constructor"]["name"], "grid": int(num(r.get("grid"))),
                                      "ganhou": (int(num(r.get("grid"))) - int(num(r.get("position")))) if int(num(r.get("grid"))) > 0 else None,
                                      "status": r.get("status"), "pontos": num(r.get("points")),
                                      "volta_rapida": (r.get("FastestLap") or {}).get("rank") == "1"} for r in ult["res"]]},
            "dias_desde_ultima": (TODAY - __import__("datetime").date.fromisoformat(ult["data"])).days,
            "classificacao": classif[:10], "lider": lider, "vice": vice, "diferenca": round(lider["pts"] - vice["pts"], 1),
            "pilotos": pil, "pontos_por_grid": {str(g): round(v, 2) for g, v in sorted(media_grid.items())[:10]}}
