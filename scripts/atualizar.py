#!/usr/bin/env python3
"""
Dados & Esportes — coletor + análises no espírito Moneyball (roda 8x/dia no GitHub Actions).

Prioridade: edições do ANO CORRENTE das competições (temporada 2026 / 2026-27).
  - TheSportsDB   → rodadas completas da temporada atual (Premier, La Liga, Serie A, Bundesliga, Ligue 1, Brasileirão)
  - API-SPORTS    → estatísticas por partida (janela ontem–hoje do plano gratuito; acervo cresce dia a dia)
  - BALLDONTLIE   → NBA da temporada atual (quando houver chave)
  - API Futebol   → edição anterior do Brasileirão, usada só como comparação
  - StatsBomb     → arquivo histórico (edições anteriores), seção separada
Saídas: data/latest.json, data/historico/AAAA-MM-DD.json, audio/resumo.mp3
"""
from __future__ import annotations

import concurrent.futures as cf
import json
import os
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
from base import AUDIO, CACHE, DATA, NOW, ROOT, STATUS, TODAY, br, get_json, log, mark, pearson, pythag  # noqa: E402
import espn  # noqa: E402
import f1  # noqa: E402
import materias  # noqa: E402
import recentes  # noqa: E402
import rodada_apisports  # noqa: E402
import temporadas  # noqa: E402


# ordem de prioridade das competições na página (depois das novidades); o que não está aqui vem no fim
PRIORIDADE = [
    "selecoes",
    "espn-uefa.champions", "espn-uefa.europa", "espn-uefa.europa.conf",
    "liga-4328",  # Premier League
    "liga-4331",  # Bundesliga
    "liga-4335",  # La Liga
    "liga-4332",  # Serie A
    "liga-4334",  # Ligue 1
    "liga-4351",  # Brasileirão Série A
    "espn-bra.2",  # Brasileirão Série B
    "nfl", "nba", "mlb", "nhl", "f1",
]


def temporadas_nba():
    ini = TODAY.year if TODAY.month >= 7 else TODAY.year - 1
    return [f"{ini}-{ini + 1}"]


def coletar_balldontlie():
    key = os.getenv("BALLDONTLIE_KEY")
    if not key:
        mark("BALLDONTLIE", False, "sem chave (defina o segredo BALLDONTLIE_KEY)")
        return None
    h = {"Authorization": key}
    season = int(temporadas_nba()[0].split("-")[0])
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
    if len(finais) < 30:
        return None
    sorte = []
    for t in tab:
        j = t["v"] + t["d"]
        p = pythag(t["pf"], t["pa"], 13.91)
        sorte.append({"time": t["time"], "v": t["v"], "d": t["d"], "pf": t["pf"], "pa": t["pa"],
                      "esperadas": round(p * j, 1), "dif": round(t["v"] - p * j, 1), "pyth": round(p, 3)})
    sorte.sort(key=lambda s: -s["dif"])
    return {"id": "nba", "temporada": f"{season}-{season + 1}", "n_jogos": len(finais), "sorte": sorte}


def comparacao_brasileirao_anterior():
    """API Futebol (plano de teste): só libera a edição anterior. Serve de base de comparação."""
    key = os.getenv("API_FUTEBOL_KEY")
    if not key:
        mark("API Futebol", False, "sem chave (defina o segredo API_FUTEBOL_KEY)")
        return None
    h = {"Authorization": f"Bearer {key}"}
    try:
        c = get_json("https://api.api-futebol.com.br/v1/campeonatos/10", h)
        temp = (c.get("edicao_atual") or {}).get("temporada")
        tab = get_json("https://api.api-futebol.com.br/v1/campeonatos/10/tabela", h)
        rows = tab if isinstance(tab, list) else []
        if not rows:
            raise ValueError("tabela vazia")
        t = [{"time": r["time"]["nome_popular"], "pos": r.get("posicao"), "pts": r.get("pontos"), "j": r.get("jogos"),
              "v": r.get("vitorias"), "gp": r.get("gols_pro"), "gc": r.get("gols_contra")} for r in rows]
        art = []
        try:
            a = get_json("https://api.api-futebol.com.br/v1/campeonatos/10/artilharia", h)
            art = [{"atleta": r["atleta"]["nome_popular"], "time": r["time"]["nome_popular"], "gols": r.get("gols")}
                   for r in (a if isinstance(a, list) else [])[:5]]
        except Exception as e:  # noqa: BLE001
            log("apifutebol artilharia", e)
        gols = sum(x["gp"] or 0 for x in t)
        jogos = sum(x["j"] or 0 for x in t) / 2
        mark("API Futebol", True, f"Brasileirão {temp} (edição anterior, usado como comparação)", len(t))
        return {"temporada": temp, "campeao": t[0], "vice": t[1], "media_gols": round(gols / jogos, 2) if jogos else None,
                "artilharia": art, "tabela": t}
    except Exception as e:  # noqa: BLE001
        mark("API Futebol", False, f"erro: {e}"[:200])
        return None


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


TTS_ERRO = {"msg": None}


def tts_gemini(texto, destino_wav):
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        return False
    import base64
    modelos = [m for m in [os.getenv("GEMINI_TTS_MODEL"), "gemini-2.5-flash-preview-tts", "gemini-3.5-flash-tts",
                           "gemini-3.5-flash-preview-tts", "gemini-2.5-pro-preview-tts"] if m]
    voz = os.getenv("GEMINI_TTS_VOICE", "Charon")
    body = json.dumps({
        "contents": [{"parts": [{"text": "Leia em tom de podcast esportivo, ritmo natural e claro, português do Brasil:\n" + texto}]}],
        "generationConfig": {"responseModalities": ["AUDIO"],
                             "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voz}}}},
    }).encode()
    for model in modelos:
        for tentativa in range(2):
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
                TTS_ERRO["msg"] = None
                TTS_ERRO["modelo"] = model
                return True
            except Exception as e:  # noqa: BLE001
                code = getattr(e, "code", None)
                TTS_ERRO["msg"] = f"{model}: {type(e).__name__} {code or ''}"
                log("gemini tts", TTS_ERRO["msg"])
                if code in (429, 500, 503):
                    time.sleep(25)
                    continue
                break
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
        motor, origem = f"Gemini TTS ({TTS_ERRO.get('modelo')})", tmp_wav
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
    sem_audio = "--sem-audio" in sys.argv
    with cf.ThreadPoolExecutor(6) as ex:
        f_espn = ex.submit(espn.coletar)
        f_rec = ex.submit(recentes.coletar)
        f_f1 = ex.submit(f1.coletar)
        f_sb = ex.submit(coletar_statsbomb)
        f_bdl = ex.submit(coletar_balldontlie)
        f_af = ex.submit(comparacao_brasileirao_anterior)
        f_as = ex.submit(rodada_apisports.coletar)
        ligas, msgs, chamadas = temporadas.coletar_e_analisar()  # sequencial (limite de requisições)
        arquivo, nba, br_ant = f_sb.result(), f_bdl.result(), f_af.result()
        acervo, as_ok, as_msg, as_n = f_as.result()
        tabs_espn, americanas, selecoes = f_espn.result()
        formula1 = f_f1.result()
        jogos_rec, ch_rec = f_rec.result()

    # o que aconteceu nos últimos dias, por competição (zebras usam a posição na tabela)
    posicoes = {L["id"]: {t["time"]: t["pos"] for t in L["tabela"]} for L in ligas + tabs_espn}
    for lid, N in americanas.items():
        ordem_v = sorted(N["sorte"], key=lambda x: -x["v"] / max(1, x["j"]))
        posicoes[lid] = {x["time"]: i for i, x in enumerate(ordem_v, 1)}
    REC = {}
    for mid, js in jogos_rec.items():
        try:
            r = recentes.analisar(mid, js, posicoes.get(mid))
            if r:
                REC[mid] = r
        except Exception as e:  # noqa: BLE001
            log("recentes", mid, e)
    mark("ESPN (jogos recentes)", bool(REC), f"{sum(r['n'] for r in REC.values())} jogos recentes em {len(REC)} competições "
         f"({ch_rec} consultas); líderes individuais em {sum(1 for r in REC.values() if r['atuacoes'])}, "
         f"autores de gols em {sum(1 for r in REC.values() if r['artilheiros'])}", sum(r["n"] for r in REC.values()))
    mark("TheSportsDB", bool(ligas), "; ".join(msgs)[:300] + f" ({chamadas} chamadas)",
         sum(l["jogos_disputados"] for l in ligas))
    mark("API-SPORTS", as_ok, as_msg, as_n)

    # matérias (edições do ano corrente)
    mats, usados = [], {}
    ligas_ord = sorted(ligas, key=lambda L: (L["situacao"] != "andamento", -materias.angulos_liga(L)[0][1]))
    for L in ligas_ord:
        comp = None
        if L["liga"] == "Brasileirão" and br_ant and str(br_ant.get("temporada")) != L["temporada"]:
            c = br_ant["campeao"]
            comp = (f"Na edição {br_ant['temporada']}, {c['time']} foi campeão com {c['pts']} pontos; a média de gols foi de "
                    f"{br(br_ant['media_gols'], 2)} por jogo, contra {br(L['gols']['media'], 2)} em {L['temporada']}.")
            L["comparacao"] = {"temporada": br_ant["temporada"], "campeao": c["time"], "pts": c["pts"],
                               "media_gols": br_ant["media_gols"], "artilharia": br_ant["artilharia"]}
        mats.append(materias.materia_liga(L, comp, usados, REC.get(L["id"])))
    R = rodada_apisports.analisar(acervo)
    if R:
        mats.append(materias.materia_rodada(R))
    if nba:
        mats.append(materias.materia_nba(nba, REC.get("nba")))
    for T in tabs_espn:
        mats.append(materias.materia_tabela(T, REC.get(T["id"])))
    for lid, N in americanas.items():
        if lid == "nba" and nba:
            continue  # NBA vem do BALLDONTLIE quando a chave funciona; a ESPN é a reserva
        mats.append(materias.materia_americana(N, REC.get(lid)))
    if selecoes:
        mats.append(materias.materia_selecoes(selecoes))
    if formula1:
        mats.append(materias.materia_f1(formula1))
    prio = {mid: i for i, mid in enumerate(PRIORIDADE)}
    ordem = {"andamento": 0, "encerrada": 1}
    mats.sort(key=lambda m: (prio.get(m["id"], len(prio)), ordem.get(m["situacao"], 2), -m["score"]))

    # ordem da página: matérias novas (ou com texto novo) sobem para o topo; as demais mantêm a ordem anterior.
    # A primeira da lista é o tópico do áudio, então a novidade mais forte é também a que vira áudio.
    lp = DATA / "latest.json"
    prev = {}
    if lp.exists():
        try:
            prev = json.loads(lp.read_text())
        except Exception:  # noqa: BLE001
            prev = {}
    anteriores = {m["id"]: m for m in prev.get("materias") or []}
    agora = NOW.isoformat(timespec="minutes")
    for m in mats:
        pm = anteriores.get(m["id"])
        m["nova"] = pm is None or pm.get("texto") != m["texto"]
        m["atualizada_em"] = agora if m["nova"] else (pm.get("atualizada_em") or prev.get("gerado_em") or agora)
    if anteriores:  # na primeira coleta tudo é novo: fica a ordem de prioridade
        # novidades no topo; entre as novas e entre as demais vale a ordem de PRIORIDADE (mats já está nela)
        mats = [m for m in mats if m["nova"]] + [m for m in mats if not m["nova"]]
    topico = mats[0] if mats else None

    texto_audio, audio = None, None
    if topico:
        texto_audio = materias.roteiro(topico, mats[1:])
        mesmo = prev.get("roteiro") == texto_audio and prev.get("audio") and (AUDIO / "resumo.mp3").exists()
        if mesmo:
            audio = prev["audio"]
        elif not sem_audio:
            audio = gerar_audio(materias.falado(texto_audio))
    if not audio and prev.get("audio") and (ROOT / prev["audio"].get("arquivo", "x")).exists():
        audio = {**prev["audio"], "antigo": True}

    if audio and not audio.get("antigo") and "edge-tts" in audio.get("motor", "") and TTS_ERRO["msg"]:
        audio["obs"] = f"voz do Gemini indisponível ({TTS_ERRO['msg']}); usada a voz gratuita"
    G = materias.GEMINI_STATUS
    if os.getenv("GEMINI_API_KEY"):
        mark("Gemini (textos)", G["falhas"] == 0, f"{G['ok']} textos gerados ({G.get('modelo') or 'nenhum modelo respondeu'}), {G['falhas']} falhas"
             + (f" — último erro: {G['erro']}" if G["erro"] and G["falhas"] else "") + " (textos já gerados ficam em cache)", G["ok"])
    else:
        mark("Gemini (textos)", False, "sem chave (defina o segredo GEMINI_API_KEY)")
    out = {
        "gerado_em": NOW.isoformat(timespec="minutes"),
        "fontes": STATUS,
        "topico": {"id": topico["id"], "titulo": topico["texto"]["titulo"]} if topico else None,
        "materias": mats,
        "roteiro": texto_audio,
        "audio": audio,
        "ligas": ligas + tabs_espn,
        "rodada": R,
        "nba": nba,
        "arquivo": arquivo,
    }
    (DATA / "latest.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    (DATA / "historico" / f"{TODAY.isoformat()}.json").write_text(json.dumps(
        {"gerado_em": out["gerado_em"], "topico": out["topico"], "roteiro": texto_audio,
         "manchetes": [m["texto"]["titulo"] for m in mats], "fontes": STATUS}, ensure_ascii=False))
    log("ok:", len(mats), "matérias; tópico:", topico and topico["texto"]["titulo"])


if __name__ == "__main__":
    main()
