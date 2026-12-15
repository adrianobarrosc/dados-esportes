"""
Reconstrói as temporadas ATUAIS rodada a rodada pelo TheSportsDB (plano gratuito: eventsround.php
entrega a rodada inteira) e calcula as análises de cada liga.

Rodadas já encerradas ficam em cache (data/cache/tsdb_*.json); a cada coleta só se buscam a rodada
corrente e a seguinte, o que respeita o limite de ~30 requisições por minuto.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import time
from collections import Counter

from base import CACHE, TODAY, LimiteDeRequisicoes, get_json, linreg, log, num, pearson

TSDB_KEY = os.getenv("THESPORTSDB_KEY") or "123"
TSDB = f"https://www.thesportsdb.com/api/v1/json/{TSDB_KEY}"
PAUSA = float(os.getenv("TSDB_PAUSA", "3.0"))  # segundos entre chamadas (limite do plano gratuito)
TEMPO_MAX = float(os.getenv("TSDB_TEMPO_MAX", "420"))  # segundos de coleta por execução; o resto fica para a próxima


def temporada_atual(tipo: str) -> str:
    """Edição do ano corrente: 'ano' → 2026; 'cruzado' → 2026-2027 (de ago a dez) ou 2025-2026 (jan a jul)."""
    y = TODAY.year
    if tipo == "ano":
        return str(y)
    ini = y if TODAY.month >= 7 else y - 1
    return f"{ini}-{ini + 1}"


LIGAS = [
    {"id": "4328", "nome": "Premier League", "pais": "Inglaterra", "tipo": "cruzado", "rodadas": 38},
    {"id": "4335", "nome": "La Liga", "pais": "Espanha", "tipo": "cruzado", "rodadas": 38},
    {"id": "4332", "nome": "Serie A", "pais": "Itália", "tipo": "cruzado", "rodadas": 38},
    {"id": "4331", "nome": "Bundesliga", "pais": "Alemanha", "tipo": "cruzado", "rodadas": 34},
    {"id": "4334", "nome": "Ligue 1", "pais": "França", "tipo": "cruzado", "rodadas": 34},
    {"id": "4351", "nome": "Brasileirão", "pais": "Brasil", "tipo": "ano", "rodadas": 38},
]

FINAL = {"FT", "AET", "PEN", "Match Finished", "Finished", "AOT"}


def _evento(e):
    hs, as_ = e.get("intHomeScore"), e.get("intAwayScore")
    status = (e.get("strStatus") or "").strip()
    jogado = hs not in (None, "") and as_ not in (None, "") and (status in FINAL or status == "" or "Finish" in status)
    if (e.get("strPostponed") or "").lower() == "yes":
        jogado = False
    return {
        "id": e.get("idEvent"), "rodada": int(num(e.get("intRound"))), "data": (e.get("dateEvent") or "")[:10],
        "mandante": e.get("strHomeTeam"), "visitante": e.get("strAwayTeam"),
        "gm": int(num(hs)) if jogado else None, "gv": int(num(as_)) if jogado else None, "jogado": jogado,
        "escudo_m": e.get("strHomeTeamBadge"), "escudo_v": e.get("strAwayTeamBadge"),
    }


class Parar(Exception):
    pass


def coletar_liga(lg, ctl):
    """Atualiza o cache da liga rodada a rodada. `ctl` = {"fim": timestamp-limite, "chamadas": n}.
    Devolve (eventos, temporada, completa) — `completa` só é True se todas as rodadas até a atual estão no cache."""
    temp = temporada_atual(lg["tipo"])
    cpath = CACHE / f"tsdb_{lg['id']}_{temp}.json"
    cache = json.loads(cpath.read_text()) if cpath.exists() else {}
    rodadas = cache.get("rodadas", {})
    fim_temporada = cache.get("fim_em")  # rodada que já veio inteiramente futura (ou vazia)

    def salvar():
        cpath.write_text(json.dumps({"temporada": temp, "rodadas": rodadas, "fim_em": fim_temporada,
                                     "atualizado": TODAY.isoformat()}, ensure_ascii=False))

    for r in range(1, lg["rodadas"] + 1):
        k = str(r)
        info = rodadas.get(k)
        if info and info.get("fechada"):
            continue
        if time.time() > ctl["fim"]:
            raise Parar()
        try:
            js = get_json(f"{TSDB}/eventsround.php?id={lg['id']}&r={r}&s={temp}", retries=1)
        except LimiteDeRequisicoes:
            salvar()
            raise
        except Exception as e:  # noqa: BLE001
            log("tsdb rodada", lg["nome"], r, e)
            time.sleep(PAUSA)
            break
        finally:
            ctl["chamadas"] += 1
        time.sleep(PAUSA)
        evs = [_evento(e) for e in (js or {}).get("events") or []]
        if not evs:
            fim_temporada = r
            break
        datas = [e["data"] for e in evs if e["data"]]
        antiga = datas and max(datas) < (TODAY - dt.timedelta(days=10)).isoformat()
        fechada = all(e["jogado"] for e in evs) or bool(antiga)
        rodadas[k] = {"eventos": evs, "fechada": fechada}
        salvar()
        if not any(e["jogado"] for e in evs) and datas and min(datas) > TODAY.isoformat():
            fim_temporada = r  # primeira rodada inteiramente futura: para aqui
            break
    salvar()
    # completa = rodadas 1..N contíguas no cache, terminando na última rodada da temporada ou numa rodada futura
    presentes = sorted(int(x) for x in rodadas)
    contigua = presentes == list(range(1, len(presentes) + 1))
    ultima = presentes[-1] if presentes else 0
    ultima_evs = rodadas.get(str(ultima), {}).get("eventos", [])
    chegou_ao_futuro = bool(ultima_evs) and not any(e["jogado"] for e in ultima_evs)
    completa = contigua and (ultima >= lg["rodadas"] or chegou_ao_futuro or (fim_temporada and ultima >= fim_temporada - 1))
    evs = [e for x in rodadas.values() for e in x["eventos"]]
    return evs, temp, completa, len(presentes)


# --------------------------------------------------------------------------- #
#  Análises de uma temporada
# --------------------------------------------------------------------------- #
def analisar(lg, eventos, temp):
    jogos = [e for e in eventos if e["jogado"]]
    if len(jogos) < 20:
        return None
    times = sorted({e["mandante"] for e in eventos} | {e["visitante"] for e in eventos})
    n_times = len(times)
    jogos_total = lg["rodadas"] * n_times // 2
    encerrada = len(jogos) >= jogos_total - 2 or (
        all(e["jogado"] for e in eventos) and max(e["rodada"] for e in eventos) >= lg["rodadas"])
    rodada_atual = max(e["rodada"] for e in jogos)
    escudos = {}
    for e in eventos:
        if e.get("escudo_m"):
            escudos[e["mandante"]] = e["escudo_m"]
        if e.get("escudo_v"):
            escudos[e["visitante"]] = e["escudo_v"]

    T = {t: {"time": t, "j": 0, "v": 0, "e": 0, "d": 0, "gp": 0, "gc": 0, "pts": 0, "seq": [],
             "casa": [0, 0, 0], "fora": [0, 0, 0], "um_gol": [0, 0], "datas": []} for t in times}
    for g in sorted(jogos, key=lambda x: (x["data"], x["rodada"])):
        for me, op, gp, gc, casa in ((g["mandante"], g["visitante"], g["gm"], g["gv"], True),
                                     (g["visitante"], g["mandante"], g["gv"], g["gm"], False)):
            t = T[me]
            t["j"] += 1
            t["gp"] += gp
            t["gc"] += gc
            res = "V" if gp > gc else "E" if gp == gc else "D"
            t["v" if res == "V" else "e" if res == "E" else "d"] += 1
            t["pts"] += 3 if res == "V" else 1 if res == "E" else 0
            t["seq"].append(res)
            idx = {"V": 0, "E": 1, "D": 2}[res]
            (t["casa"] if casa else t["fora"])[idx] += 1
            if abs(gp - gc) == 1:
                t["um_gol"][0 if gp > gc else 1] += 1
    tabela = sorted(T.values(), key=lambda t: (-t["pts"], -(t["gp"] - t["gc"]), -t["gp"], t["time"]))
    for i, t in enumerate(tabela, 1):
        t["pos"] = i
        t["sg"] = t["gp"] - t["gc"]
        t["forma"] = "".join(t["seq"][-5:])
        t["escudo"] = escudos.get(t["time"])

    # corrida: pontos acumulados por rodada (top 5 atuais)
    top5 = [t["time"] for t in tabela[:5]]
    acum = {t: 0 for t in times}
    corrida = {t: [] for t in top5}
    for r in range(1, rodada_atual + 1):
        for g in [x for x in jogos if x["rodada"] == r]:
            for me, gp, gc in ((g["mandante"], g["gm"], g["gv"]), (g["visitante"], g["gv"], g["gm"])):
                acum[me] += 3 if gp > gc else 1 if gp == gc else 0
        for t in top5:
            corrida[t].append(acum[t])

    # sorte x processo (pontos esperados pelo saldo, regressão na própria liga)
    xs = [t["sg"] / t["j"] for t in tabela if t["j"]]
    ys = [t["pts"] / t["j"] for t in tabela if t["j"]]
    b, a = linreg(xs, ys)
    r_sg = pearson(xs, ys)
    sorte = []
    for t in tabela:
        esp = (a + b * t["sg"] / t["j"]) * t["j"] if t["j"] else 0
        sorte.append({"time": t["time"], "pts": t["pts"], "esperados": round(esp, 1), "dif": round(t["pts"] - esp, 1),
                      "gp": t["gp"], "gc": t["gc"], "j": t["j"]})
    sorte.sort(key=lambda s: -s["dif"])

    # momento: aproveitamento nos últimos 5 jogos x temporada
    momento = []
    for t in tabela:
        if t["j"] < 8:
            continue
        ppg = t["pts"] / t["j"]
        ult = t["seq"][-5:]
        ppg5 = sum(3 if r == "V" else 1 if r == "E" else 0 for r in ult) / len(ult)
        momento.append({"time": t["time"], "ppg": round(ppg, 2), "ppg5": round(ppg5, 2), "dif": round(ppg5 - ppg, 2),
                        "forma": "".join(ult)})
    momento.sort(key=lambda m: -m["dif"])

    # jogos decididos por um gol
    apertados = sorted([{"time": t["time"], "v1": t["um_gol"][0], "d1": t["um_gol"][1],
                         "saldo": t["um_gol"][0] - t["um_gol"][1]} for t in tabela], key=lambda x: -x["saldo"])

    # mando de campo, gols e placares
    n = len(jogos)
    vm = sum(1 for g in jogos if g["gm"] > g["gv"])
    em = sum(1 for g in jogos if g["gm"] == g["gv"])
    gols = [g["gm"] + g["gv"] for g in jogos]
    placares = Counter(f"{g['gm']}-{g['gv']}" for g in jogos)
    grade = [[sum(1 for g in jogos if min(g["gm"], 4) == i and min(g["gv"], 4) == j) for j in range(5)] for i in range(5)]
    mais_comum, freq = placares.most_common(1)[0]
    gols_por_rodada = []
    for r in range(1, rodada_atual + 1):
        gr = [g["gm"] + g["gv"] for g in jogos if g["rodada"] == r]
        if gr:
            gols_por_rodada.append(round(sum(gr) / len(gr), 2))
    goleada = max(jogos, key=lambda g: (abs(g["gm"] - g["gv"]), g["gm"] + g["gv"]))

    # ataque x defesa
    quadrante = [{"time": t["time"], "gp_j": round(t["gp"] / t["j"], 2), "gc_j": round(t["gc"] / t["j"], 2),
                  "pos": t["pos"]} for t in tabela if t["j"]]

    # sequências atuais
    def sequencia(seq, cond):
        c = 0
        for r in reversed(seq):
            if cond(r):
                c += 1
            else:
                break
        return c
    invictos = sorted(((t["time"], sequencia(t["seq"], lambda r: r != "D")) for t in tabela), key=lambda x: -x[1])
    sem_vencer = sorted(((t["time"], sequencia(t["seq"], lambda r: r != "V")) for t in tabela), key=lambda x: -x[1])

    # próximos jogos (até 10)
    proximos = sorted([e for e in eventos if not e["jogado"] and e["data"] >= TODAY.isoformat()],
                      key=lambda e: e["data"])[:10]
    ultimos = sorted(jogos, key=lambda g: (g["data"], g["rodada"]), reverse=True)[:10]

    lider, vice = tabela[0], tabela[1]
    for t in tabela:
        t.pop("seq", None)
        t.pop("datas", None)
    return {
        "id": f"liga-{lg['id']}", "liga": lg["nome"], "pais": lg["pais"], "temporada": temp,
        "situacao": "encerrada" if encerrada else "andamento", "rodada": rodada_atual, "rodadas": lg["rodadas"],
        "jogos_disputados": n, "jogos_total": jogos_total, "n_times": n_times,
        "tabela": tabela, "corrida": {"times": top5, "pontos": corrida},
        "sorte": sorte, "r_saldo_pontos": round(r_sg, 3) if r_sg is not None else None,
        "momento": momento, "apertados": apertados, "quadrante": quadrante,
        "mando": {"vit_mandante": round(vm / n, 3), "empates": round(em / n, 3), "vit_visitante": round((n - vm - em) / n, 3),
                  "gols_mandante": round(sum(g["gm"] for g in jogos) / n, 2),
                  "gols_visitante": round(sum(g["gv"] for g in jogos) / n, 2)},
        "gols": {"media": round(sum(gols) / n, 2), "zero_a_zero": round(placares.get("0-0", 0) / n, 3),
                 "mais_de_2_5": round(sum(1 for x in gols if x >= 3) / n, 3), "por_rodada": gols_por_rodada},
        "placares": {"grade": grade, "mais_comum": mais_comum, "freq": round(freq / n, 3)},
        "goleada": goleada, "invicto": invictos[0], "sem_vencer": sem_vencer[0],
        "diferenca_lider": lider["pts"] - vice["pts"], "lider": lider["time"], "vice": vice["time"],
        "proximos": proximos, "ultimos": ultimos,
    }


def coletar_e_analisar():
    """Ligas em andamento primeiro; para no primeiro 429 ou ao estourar o tempo e continua na próxima coleta."""
    ctl = {"fim": time.time() + TEMPO_MAX, "chamadas": 0}
    saida, msgs, bloqueado = [], [], False
    ordem = sorted(LIGAS, key=lambda lg: lg["tipo"] == "ano")  # temporadas 2026/27 (em andamento) antes
    for lg in ordem:
        temp = temporada_atual(lg["tipo"])
        try:
            if bloqueado:
                raise Parar()
            evs, temp, completa, n = coletar_liga(lg, ctl)
        except (LimiteDeRequisicoes, Parar) as e:
            if isinstance(e, LimiteDeRequisicoes):
                bloqueado = True
            cpath = CACHE / f"tsdb_{lg['id']}_{temp}.json"
            cache = json.loads(cpath.read_text()) if cpath.exists() else {}
            rod = cache.get("rodadas", {})
            evs = [e for x in rod.values() for e in x["eventos"]]
            n = len(rod)
            presentes = sorted(int(x) for x in rod)
            ult = rod.get(str(presentes[-1]), {}).get("eventos", []) if presentes else []
            completa = (presentes == list(range(1, n + 1)) and n > 0 and
                        (n >= lg["rodadas"] or (ult and not any(x["jogado"] for x in ult))))
        except Exception as e:  # noqa: BLE001
            log("liga", lg["nome"], e)
            msgs.append(f"{lg['nome']}: erro")
            continue
        if not completa:
            msgs.append(f"{lg['nome']} {temp}: carregando ({n} rodadas no acervo)")
            continue
        a = analisar(lg, evs, temp)
        if a:
            saida.append(a)
            msgs.append(f"{lg['nome']} {temp}: rodada {a['rodada']}")
        else:
            msgs.append(f"{lg['nome']}: poucos jogos ainda")
    if bloqueado:
        msgs.append("limite de requisições atingido; continua na próxima coleta")
    log("tsdb chamadas:", ctl["chamadas"])
    return saida, msgs, ctl["chamadas"]
