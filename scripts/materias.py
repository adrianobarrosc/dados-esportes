"""
Transforma as análises em MATÉRIAS: escolhe o ângulo mais forte de cada competição, monta os números-chave
e os infográficos e escreve o texto (Gemini, com cache por conteúdo; sem chave, modelo próprio).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.request

from html import escape as _esc

from base import CACHE, TODAY, br, log

TEXTOS = CACHE / "textos.json"
GEMINI_STATUS = {"ok": 0, "falhas": 0, "erro": None, "modelo": None}


def _dia(iso):
    return f"{iso[8:10]}/{iso[5:7]}" if len(iso or "") >= 10 else iso


def _barras(titulo, sub, rows, casas=1):
    return {"titulo": titulo, "sub": sub, "casas": casas, "rows": rows}


def pl(n, sing, plur):
    return f"{n} {sing if n == 1 else plur}"


def pct(x, c=0):
    return br(x * 100, c) + "%"


# --------------------------------------------------------------------------- #
#  Ângulos: cada um devolve (força, fatos, gráfico)
# --------------------------------------------------------------------------- #
def angulos_liga(L):
    A = []
    # corrida pelo título
    if L["situacao"] == "andamento":
        gap = L["diferenca_lider"]
        A.append(("corrida", 2.6 / (1 + gap) + (0.6 if L["rodada"] >= L["rodadas"] * 0.4 else 0), {
            "lider": L["lider"], "vice": L["vice"], "diferenca": gap, "rodada": L["rodada"],
            "rodadas_restantes": L["rodadas"] - L["rodada"],
            "top5": [{k: t[k] for k in ("time", "pts", "j", "v", "e", "d", "sg", "forma")} for t in L["tabela"][:5]],
        }))
    else:
        camp, vice = L["tabela"][0], L["tabela"][1]
        A.append(("balanco", 1.2, {
            "campeao": camp["time"], "pts": camp["pts"], "vice": vice["time"], "pts_vice": vice["pts"],
            "aproveitamento": round(camp["pts"] / (3 * camp["j"]), 3), "v": camp["v"], "e": camp["e"], "d": camp["d"],
            "gp": camp["gp"], "gc": camp["gc"],
            "rebaixados": [t["time"] for t in L["tabela"][-4:]] if L["n_times"] == 20 else [],
        }))
    # sorte x processo
    s = L["sorte"]
    top, fundo = s[0], s[-1]
    forca = max(abs(top["dif"]), abs(fundo["dif"])) / 3.2
    A.append(("sorte", forca, {"acima": top, "abaixo": fundo, "r": L["r_saldo_pontos"]}))
    # momento
    if L["momento"]:
        sobe, cai = L["momento"][0], L["momento"][-1]
        forca = max(abs(sobe["dif"]), abs(cai["dif"])) / 0.9
        if L["situacao"] == "encerrada":
            forca *= 0.5
        A.append(("momento", forca, {"subindo": sobe, "caindo": cai}))
    # jogos apertados
    ap = L["apertados"]
    if ap:
        forca = max(abs(ap[0]["saldo"]), abs(ap[-1]["saldo"])) / 4.5
        A.append(("apertados", forca, {"melhor": ap[0], "pior": ap[-1]}))
    # mando
    m = L["mando"]
    A.append(("mando", abs(m["vit_mandante"] - 0.45) * 6, m))
    # gols
    g = L["gols"]
    A.append(("gols", abs(g["media"] - 2.7) * 1.6, {**g, "placar_mais_comum": L["placares"]["mais_comum"],
                                                     "freq": L["placares"]["freq"], "goleada": L["goleada"]}))
    A.sort(key=lambda a: -a[1])
    return A


GRAFICO = {"corrida": "corrida", "balanco": "corrida", "sorte": "sorte", "momento": "momento",
           "apertados": "apertados", "mando": "mando", "gols": "placares"}

TITULO_PADRAO = {
    "corrida": "{lider} lidera com {diferenca_txt} de vantagem",
    "balanco": "{campeao} campeão com {pts} pontos: o que os números dizem",
    "sorte": "{acima[time]} soma mais pontos do que o saldo justifica",
    "momento": "{subindo[time]} em alta, {caindo[time]} em queda",
    "apertados": "{melhor[time]} é o rei dos jogos decididos por um gol",
    "mando": "Jogar em casa vale {vit_mandante_pct} de vitórias",
    "gols": "Média de {media_br} gols por jogo; placar mais comum: {placar_mais_comum}",
}


def numeros_chave(L):
    m, g = L["mando"], L["gols"]
    lider = L["tabela"][0]
    return [
        {"rotulo": "Líder" if L["situacao"] == "andamento" else "Campeão", "valor": lider["time"],
         "detalhe": f"{lider['pts']} pts em {lider['j']} jogos"},
        {"rotulo": "Gols por jogo", "valor": br(g["media"], 2), "detalhe": f"{pct(g['mais_de_2_5'])} com 3 ou mais"},
        {"rotulo": "Vitórias do mandante", "valor": pct(m["vit_mandante"]), "detalhe": f"empates {pct(m['empates'])}"},
        {"rotulo": "Placar mais comum", "valor": L["placares"]["mais_comum"].replace("-", "–"),
         "detalhe": f"{pct(L['placares']['freq'])} dos jogos"},
    ]


# --------------------------------------------------------------------------- #
#  Texto: modelo próprio (sem IA)
# --------------------------------------------------------------------------- #
def texto_modelo(L, ang, fatos, comparacao=None):
    nome = f"{L['liga']} {L['temporada']}"
    p = []
    if ang == "corrida":
        t = fatos["top5"]
        p.append(f"Depois de {fatos['rodada']} rodadas, {fatos['lider']} lidera {nome} com {t[0]['pts']} pontos, "
                 f"{fatos['diferenca']} à frente de {fatos['vice']}. Restam {fatos['rodadas_restantes']} rodadas, "
                 "e a pergunta Moneyball é se essa vantagem nasce do processo ou do acaso.")
        p.append(f"O saldo ajuda a responder. O líder tem saldo de {t[0]['sg']:+d}; o vice, {t[1]['sg']:+d}. "
                 "Saldo de gols é o indicador que melhor prevê pontos futuros, porque depende menos de um lance isolado "
                 "do que o resultado de cada jogo.")
    elif ang == "balanco":
        p.append(f"{fatos['campeao']} fechou {nome} com {fatos['pts']} pontos, {fatos['pts'] - fatos['pts_vice']} a mais "
                 f"que {fatos['vice']}, e aproveitamento de {pct(fatos['aproveitamento'], 1)}. Foram {fatos['v']} vitórias, "
                 f"{pl(fatos['e'], 'empate', 'empates')} e {pl(fatos['d'], 'derrota', 'derrotas')}, com {fatos['gp']} gols marcados e {fatos['gc']} sofridos.")
        if comparacao:
            p.append(comparacao)
    elif ang == "sorte":
        a, b = fatos["acima"], fatos["abaixo"]
        p.append(f"Em {nome}, {a['time']} tem {a['pts']} pontos, mas o saldo ({a['gp']} a {a['gc']}) sustentaria "
                 f"{br(a['esperados'], 1)}. São {br(a['dif'], 1)} pontos acima do esperado. No outro extremo, {b['time']} "
                 f"soma {b['pts']} quando o desempenho indicaria {br(b['esperados'], 1)}.")
        p.append("É a lógica da expectativa pitagórica de Bill James aplicada ao futebol: times que vencem muitos jogos "
                 "apertados raramente mantêm o ritmo, e times que perdem por detalhe tendem a se recuperar.")
    elif ang == "momento":
        a, b = fatos["subindo"], fatos["caindo"]
        p.append(f"{a['time']} fez {br(a['ppg5'], 1)} pontos por jogo nas últimas cinco partidas ({a['forma']}), contra "
                 f"{br(a['ppg'], 2)} na temporada. {b['time']} vai no sentido oposto: {br(b['ppg5'], 1)} por jogo recentemente, "
                 f"ante {br(b['ppg'], 2)} no total ({b['forma']}).")
        p.append("Cinco jogos são uma amostra curta. A fase recente só deve mudar a avaliação de um time quando vem "
                 "acompanhada de mudança no saldo e no volume de chances.")
    elif ang == "apertados":
        a, b = fatos["melhor"], fatos["pior"]
        p.append(f"Em jogos decididos por um gol, {a['time']} tem {pl(a['v1'], 'vitória', 'vitórias')} e "
                 f"{pl(a['d1'], 'derrota', 'derrotas')}. {b['time']} tem {pl(b['v1'], 'vitória', 'vitórias')} e "
                 f"{pl(b['d1'], 'derrota', 'derrotas')} nesse tipo de partida.")
        p.append("No beisebol, o recorde em jogos decididos por uma corrida é um dos melhores marcadores de sorte: "
                 "ele quase não se repete de uma temporada para outra. No futebol, vale a mesma desconfiança.")
    elif ang == "mando":
        p.append(f"Em {nome}, o mandante vence {pct(fatos['vit_mandante'])} das partidas, o visitante "
                 f"{pct(fatos['vit_visitante'])}, e {pct(fatos['empates'])} terminam empatadas. "
                 f"Em média, quem joga em casa marca {br(fatos['gols_mandante'], 2)} gols; quem visita, "
                 f"{br(fatos['gols_visitante'], 2)}.")
    elif ang == "gols":
        p.append(f"{nome} tem média de {br(fatos['media'], 2)} gols por partida; {pct(fatos['mais_de_2_5'])} dos jogos "
                 f"tiveram três gols ou mais e {pct(fatos['zero_a_zero'])} terminaram 0 a 0. O placar mais comum é "
                 f"{fatos['placar_mais_comum'].replace('-', ' a ')}, em {pct(fatos['freq'])} das partidas.")
    p.append("Os gráficos abaixo mostram os números que sustentam essa leitura.")
    titulo = TITULO_PADRAO[ang].format(**{**fatos, "vit_mandante_pct": pct(fatos.get("vit_mandante", 0)),
                                          "media_br": br(fatos.get("media", 0), 2),
                                          "diferenca_txt": (f"{fatos.get('diferenca')} ponto" + ("" if fatos.get("diferenca") == 1 else "s"))
                                          if fatos.get("diferenca") else "vantagem mínima"}) if ang in TITULO_PADRAO else nome
    return {"titulo": titulo, "linha_fina": f"{L['liga']} {L['temporada']} · rodada {L['rodada']} de {L['rodadas']}",
            "paragrafos": p}


# --------------------------------------------------------------------------- #
#  Texto: Gemini (com cache pelo conteúdo dos fatos)
# --------------------------------------------------------------------------- #
def _cache():
    try:
        return json.loads(TEXTOS.read_text())
    except Exception:  # noqa: BLE001
        return {}


MODELOS = [m for m in [os.getenv("GEMINI_TEXT_MODEL"), "gemini-3.5-flash", "gemini-3.5-flash-lite",
                        "gemini-flash-latest", "gemini-flash-lite-latest", "gemini-2.5-flash"] if m]
_modelo_ok = {"nome": None}
_sem_cota: set = set()  # modelos que estouraram a cota nesta coleta


def _chamar(modelo, prompt, max_tokens, pensar):
    key = os.getenv("GEMINI_API_KEY")
    cfg = {"responseMimeType": "application/json", "temperature": 0.6, "maxOutputTokens": max_tokens}
    if not pensar:
        cfg["thinkingConfig"] = {"thinkingBudget": 0}  # o raciocínio interno consome tokens e corta o JSON
    body = json.dumps({"contents": [{"parts": [{"text": prompt}]}], "generationConfig": cfg}).encode()
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent?key={key}",
        data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=150) as r:
        js = json.loads(r.read())
    parts = js["candidates"][0]["content"]["parts"]
    txt = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
    txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt)
    return json.loads(txt)


def gemini_json(prompt, max_tokens=8192):
    if not os.getenv("GEMINI_API_KEY"):
        return None
    # o último modelo que funcionou vem primeiro; os demais ficam de reserva (cada um tem cota própria)
    modelos = ([_modelo_ok["nome"]] if _modelo_ok["nome"] else []) + [m for m in MODELOS if m != _modelo_ok["nome"]
                                                                     and m not in _sem_cota]
    for modelo in modelos:
        for pensar in (False, True):
            try:
                out = _chamar(modelo, prompt, max_tokens, pensar)
                _modelo_ok["nome"] = modelo
                GEMINI_STATUS["ok"] += 1
                GEMINI_STATUS["modelo"] = modelo
                return out
            except Exception as e:  # noqa: BLE001
                corpo = ""
                if hasattr(e, "read"):
                    try:
                        corpo = e.read().decode("utf-8", "replace")[:240]
                    except Exception:  # noqa: BLE001
                        pass
                code = getattr(e, "code", None)
                GEMINI_STATUS["erro"] = f"{modelo}: {type(e).__name__} {code or ''} {corpo}"[:400]
                log("gemini", GEMINI_STATUS["erro"])
                if code == 404:
                    break  # modelo indisponível: tenta o próximo
                if code == 400 and not pensar:
                    continue  # talvez o modelo não aceite thinkingConfig: tenta sem
                if code == 429 and "quota" in corpo.lower():
                    _sem_cota.add(modelo)  # cota esgotada: passa ao próximo modelo
                    if _modelo_ok["nome"] == modelo:
                        _modelo_ok["nome"] = None
                    break
                if code in (429, 500, 503):
                    time.sleep(25)  # sobrecarga momentânea: espera e tenta de novo
                    continue
                time.sleep(5)
                break
    GEMINI_STATUS["falhas"] += 1
    return None


GLOSSARIO = {
    "dif": "pontos reais menos pontos esperados pelo saldo de gols",
    "esperados": "pontos esperados, por regressão linear de pontos por jogo sobre saldo de gols por jogo na própria liga",
    "r": "correlação de Pearson entre saldo de gols por jogo e pontos por jogo entre os times da liga (NÃO é R² nem "
         "coeficiente de determinação; NÃO compara pontos reais com esperados)",
    "apertados.saldo": "vitórias por um gol de diferença MENOS derrotas por um gol de diferença (NÃO é saldo de gols)",
    "v1/d1": "vitórias/derrotas por exatamente um gol de diferença",
    "ppg / ppg5": "pontos por jogo na temporada / nos últimos 5 jogos",
    "forma": "sequência de resultados (V vitória, E empate, D derrota), do mais antigo ao mais recente",
    "sg": "saldo de gols", "j": "jogos", "pts": "pontos",
}

REGRAS = (
    "Escreva em português do Brasil, tom de jornalismo de dados (como FiveThirtyEight ou The Athletic). "
    "A PAUTA é o que há de mais recente e relevante nos dados: resultados e atuações dos últimos dias ('recentes'), "
    "mudanças na liderança, sequências, recordes, zebras. Comece pela notícia, com números. O espírito Moneyball "
    "(processo x resultado, amostra, regressão à média) é o NORTE da análise, não o tema obrigatório: use-o quando "
    "ajudar a explicar o que aconteceu. Use SOMENTE os números do JSON; não invente nomes, datas nem estatísticas. "
    "Sem emojis, sem markdown, sem clichês. Números com vírgula decimal; datas como dia/mês. "
    "Respeite o GLOSSÁRIO ao interpretar os campos. Nas matérias de liga NÃO há dados de xG, chutes ou posse: "
    "não mencione essas métricas nelas. Não chame correlação de 'coeficiente de determinação'."
)


# --------------------------------------------------------------------------- #
#  Recentes: o que aconteceu nos últimos dias vira pauta, gráfico e áudio
# --------------------------------------------------------------------------- #
INSTR_NOTICIA = (
    "Se houver 'recentes' com jogos dos últimos dias, a matéria É sobre eles: abra com o fato mais relevante do "
    "período (resultado decisivo, goleada, zebra, atuação individual, artilheiro, sequência) e use a temporada como "
    "contexto. Se não houver jogos recentes, faça o balanço da temporada. "
)


def fatos_recentes(R):
    if not R:
        return None
    return {k: R[k] for k in ("periodo", "n", "media", "maior_vitoria", "mais_gols", "zebras", "artilheiros",
                              "dias_desde_ultimo")} | {
        "ultimos_jogos": R["ultimos"][:10],
        "atuacoes": {c: [{k: x[k] for k in ("atleta", "time", "texto", "valor", "jogo")} for x in v[:4]]
                     for c, v in list(R["atuacoes"].items())[:4]}}


def _jogo_txt(g):
    return f"{g['mandante']} {g['gm']} x {g['gv']} {g['visitante']}"


def paragrafos_recentes(R):
    """Versão sem IA: dois parágrafos sobre os últimos dias."""
    if not R or R["dias_desde_ultimo"] > 10:
        return []
    quando = (f"Em {_dia(R['periodo'][0])}" if R["periodo"][0] == R["periodo"][1]
              else f"Entre {_dia(R['periodo'][0])} e {_dia(R['periodo'][1])}")
    p = [f"{quando} foram {pl(R['n'], 'jogo', 'jogos')}, "
         f"com média de {br(R['media'], 1)} {'gols' if R['tipo'] == 'futebol' else 'pontos'} por partida. "
         f"A maior vitória foi {_jogo_txt(R['maior_vitoria'])}."]
    extra = []
    if R["zebras"]:
        z = R["zebras"][0]
        extra.append(f"A zebra do período: {z['vencedor']}, {z['pos_vencedor']}º colocado, venceu o "
                     f"{z['pos_perdedor']}º ({_jogo_txt(z)}).")
    if R["artilheiros"]:
        a = R["artilheiros"][0]
        extra.append(f"{a['atleta']} ({a['time']}) marcou {pl(a['gols'], 'gol', 'gols')} no período.")
    for cat, v in list(R["atuacoes"].items())[:1]:
        x = v[0]
        extra.append(f"A maior marca individual em {cat} foi de {x['atleta']} ({x['time']}): {x['texto']}, em {x['jogo']}.")
    if extra:
        p.append(" ".join(extra))
    return p


def enriquecer(m, R):
    """Acrescenta à matéria os gráficos dos últimos dias e um número-chave."""
    if not R or R["dias_desde_ultimo"] > 10:
        return m
    sub = _dia(R["periodo"][1]) if R["periodo"][0] == R["periodo"][1] else f"{_dia(R['periodo'][0])} a {_dia(R['periodo'][1])}"
    m["resultados"] = {"titulo": "Resultados recentes", "sub": sub + " · vencedor em destaque",
                       "jogos": R["ultimos"][:12]}
    m.setdefault("barras", [])
    if R["artilheiros"]:
        rows = [{"n": a["atleta"], "v": a["gols"], "tip": f"<b>{_esc(a['atleta'])}</b><br>{_esc(a['time'] or '')}"} for a in R["artilheiros"]]
        m["barras"].append(_barras("Quem marcou nos últimos dias", f"Gols por jogador, {R['dias']} dias", rows, 0))
    else:
        cat, v = max(R["atuacoes"].items(), key=lambda kv: len(kv[1]), default=(None, None))
        if cat:
            rows = [{"n": x["atleta"], "v": x["valor"], "tip": f"<b>{_esc(x['atleta'])}</b> ({_esc(x['time'] or '')})<br>{_esc(x['texto'] or '')}<br><span class=\"m\">{_esc(x['jogo'])} · {_dia(x['data'])}</span>"} for x in v]
            m["barras"].append(_barras(f"Maiores marcas: {cat}", f"Melhor atuação individual por jogo, últimos {R['dias']} dias", rows, 0))
    k = len(m["barras"]) - 1
    graf = [g for g in m["graficos"] if g != "numeros"]
    m["graficos"] = (["resultados"] + ([f"barras{k}"] if k >= 0 and f"barras{k}" not in graf else []) + graf)[:5]
    mv = R["maior_vitoria"]
    m["numeros"] = [{"rotulo": "Maior vitória recente", "valor": f"{mv['gm']}–{mv['gv']}",
                     "detalhe": f"{mv['mandante']} x {mv['visitante']}"}] + (m.get("numeros") or [])[:3]
    if R["dias_desde_ultimo"] <= 3:
        m["score"] = round(m.get("score", 1) * 1.5, 3)
    return m


def escrever(chave, fatos, instrucao, fallback):
    """Gera texto com Gemini; reaproveita se os fatos não mudaram."""
    cache = _cache()
    h = hashlib.sha1(json.dumps([chave, fatos, instrucao, REGRAS, GLOSSARIO], sort_keys=True,
                                ensure_ascii=False).encode()).hexdigest()[:16]
    if cache.get(chave, {}).get("hash") == h:
        return cache[chave]["texto"], cache[chave].get("motor", "modelo")
    out = gemini_json(f"{REGRAS}\n\nGLOSSÁRIO: {json.dumps(GLOSSARIO, ensure_ascii=False)}\n\n{instrucao}\n\n"
                      f"DADOS (JSON):\n{json.dumps(fatos, ensure_ascii=False)[:14000]}")
    ok = (isinstance(out, dict) and out.get("titulo") and isinstance(out.get("paragrafos"), list)
          and 2 <= len(out["paragrafos"]) <= 8)
    if ok:
        texto, motor = {"titulo": out["titulo"].strip(), "linha_fina": (out.get("linha_fina") or "").strip(),
                        "paragrafos": [p.strip() for p in out["paragrafos"] if p and p.strip()]}, "Gemini"
        time.sleep(4)
    else:
        texto, motor = fallback, "modelo"
    if motor == "Gemini" or chave not in cache:
        cache[chave] = {"hash": h if motor == "Gemini" else "", "texto": texto, "motor": motor}
        TEXTOS.write_text(json.dumps(cache, ensure_ascii=False))
    return texto, motor


INSTR_LIGA = (
    "Escreva uma matéria analítica sobre a competição descrita. O ângulo principal está em 'angulo' e seus fatos em "
    "'fatos_principais'; use também 'outros_angulos' quando enriquecerem a análise (no máximo dois). "
    "Devolva JSON: {\"titulo\": até 80 caracteres, afirmativo e específico; \"linha_fina\": uma frase de até 140 "
    "caracteres; \"paragrafos\": 4 a 5 parágrafos, total de 250 a 380 palavras}. O primeiro parágrafo traz a notícia "
    "com números; os seguintes dão contexto da temporada e, quando ajudar, a leitura de processo x resultado; o último "
    "aponta o que observar nas próximas rodadas (ou, se a temporada acabou, para a próxima)."
)


def materia_liga(L, comparacao=None, usados=None, R=None):
    """`usados` conta ângulos já escolhidos por outras matérias: penaliza repetição para variar a página."""
    usados = usados if usados is not None else {}
    A = angulos_liga(L)
    A = sorted(((a, f * (0.55 ** usados.get(a, 0)), x) for a, f, x in A), key=lambda a: -a[1])
    ang, forca, fatos = A[0]
    usados[ang] = usados.get(ang, 0) + 1
    graficos = ["numeros", GRAFICO[ang]]
    if L["situacao"] == "andamento" and "corrida" not in graficos:
        graficos.append("corrida")
    seg = next((a for a in A[1:] if GRAFICO[a[0]] not in graficos), None)
    if seg:
        graficos.append(GRAFICO[seg[0]])
    if "quadrante" not in graficos:
        graficos.append("quadrante")
    base = {"competicao": f"{L['liga']} ({L['pais']}) {L['temporada']}", "situacao": L["situacao"],
            "rodada": L["rodada"], "rodadas": L["rodadas"], "angulo": ang, "fatos_principais": fatos,
            "outros_angulos": {a[0]: a[2] for a in A[1:4]}, "comparacao_edicao_anterior": comparacao,
            "recentes": fatos_recentes(R)}
    fb = texto_modelo(L, ang, fatos, comparacao)
    if len(A) > 1:  # sem IA, acrescenta o segundo ângulo para dar corpo ao texto
        extra = texto_modelo(L, A[1][0], A[1][2])["paragrafos"][:-1]
        fb["paragrafos"] = fb["paragrafos"][:-1] + extra + fb["paragrafos"][-1:]
    fb["paragrafos"] = paragrafos_recentes(R) + fb["paragrafos"]
    texto, motor = escrever(L["id"], base, INSTR_NOTICIA + INSTR_LIGA, fb)
    return enriquecer({
        "id": L["id"], "tipo": "liga", "kicker": f"{L['liga']} · {L['pais']}", "temporada": L["temporada"],
        "situacao": L["situacao"], "angulo": ang, "forca": round(forca, 3),
        "score": round(forca * (1.35 if L["situacao"] == "andamento" else 1.0), 3),
        "texto": texto, "motor_texto": motor, "numeros": numeros_chave(L), "graficos": graficos, "liga": L["id"],
        "fatos": fatos, "fonte": "TheSportsDB (rodadas completas da temporada)",
    }, R)


INSTR_RODADA = (
    "Escreva uma matéria sobre jogos recentes das principais ligas, comparando o placar com o volume de jogo "
    "(chutes, chutes no alvo, posse e, quando houver, xG). Destaque os jogos em que o vencedor produziu menos. "
    "Devolva JSON: {\"titulo\": até 80 caracteres; \"linha_fina\": até 140 caracteres; \"paragrafos\": 3 a 4 "
    "parágrafos, 200 a 320 palavras}."
)


def materia_rodada(R):
    fatos = {"jogos_analisados": R["n"], "periodo": R["periodo"], "ligas": R["ligas"],
             "vitorias_de_quem_produziu_menos": pct(R["pct_contra"], 1),
             "gols_por_chute_no_alvo": pct(R["conv_alvo"] or 0, 1), "gols_por_chute": pct(R["conv_chute"] or 0, 1),
             "tem_xg": R["tem_xg"], "xg_total": R["xg_total"], "gols_nos_jogos_com_xg": R["gols_com_xg"],
             "maior_posse_venceu": pct(R["posse_vence"], 1) if R["posse_vence"] is not None else None}
    fatos["exemplos_contra_o_jogo"] = R["contra_o_jogo"][:5]
    c = R["contra_o_jogo"][0] if R["contra_o_jogo"] else None
    p = [f"Entre {R['n']} jogos recentes das principais ligas, {pct(R['pct_contra'])} terminaram com vitória de quem "
         "produziu menos (menos chutes no alvo ou menor xG).",
         (f"O caso mais claro: {c['mandante']} {c['gm']} a {c['gv']} {c['visitante']} ({c['liga']}), com chutes no alvo "
          f"de {int(c['no_alvo'][0])} contra {int(c['no_alvo'][1])}." if c else "Nenhum jogo recente fugiu do roteiro."),
         f"Na média, {pct(R['conv_alvo'] or 0)} dos chutes no alvo viraram gol"
         + (f", e a posse de bola maior venceu {pct(R['posse_vence'])} dos jogos com vencedor." if R["posse_vence"] else "."),
         "Volume de jogo é processo; placar é resultado. Quem perde produzindo mais tende a voltar a vencer."]
    fb = {"titulo": f"{pct(R['pct_contra'])} das vitórias recentes foram contra o volume de jogo",
          "linha_fina": "Placar x chutes, chutes no alvo e posse nos jogos mais recentes", "paragrafos": p}
    texto, motor = escrever("rodada-apisports", fatos, INSTR_RODADA, fb)
    return {"id": "rodada-apisports", "tipo": "rodada", "kicker": "Rodada recente · " + ", ".join(R["ligas"][:4]),
            "temporada": str(TODAY.year), "situacao": "andamento", "angulo": "volume",
            "forca": round(R["pct_contra"] * 4, 3), "score": round(R["pct_contra"] * 4 * 1.2, 3),
            "texto": texto, "motor_texto": motor, "graficos": ["dominio"],
            "numeros": [{"rotulo": "Jogos analisados", "valor": str(R["n"]), "detalhe": f"{R['periodo'][0]} a {R['periodo'][1]}"},
                        {"rotulo": "Vitórias contra o jogo", "valor": pct(R["pct_contra"]), "detalhe": "venceu quem produziu menos"},
                        {"rotulo": "Gol por chute no alvo", "valor": pct(R["conv_alvo"] or 0), "detalhe": "conversão média"},
                        {"rotulo": "Maior posse venceu", "valor": pct(R["posse_vence"]) if R["posse_vence"] else "—",
                         "detalhe": "jogos com vencedor"}],
            "fonte": "API-SPORTS (estatísticas por partida)"}


INSTR_NBA = (
    "Escreva uma matéria sobre a NBA. Como contexto de temporada há a expectativa pitagórica (expoente 13,91): "
    "vitórias reais x esperadas pelos pontos marcados e sofridos; use-a quando ajudar a explicar a notícia. Devolva JSON: {\"titulo\", \"linha_fina\", "
    "\"paragrafos\": 3 a 4 parágrafos, 220 a 330 palavras}."
)


def materia_nba(N, R=None):
    s = N["sorte"]
    fatos = {"temporada": N["temporada"], "acima": s[:3], "abaixo": s[-3:], "jogos": N["n_jogos"],
             "recentes": fatos_recentes(R)}
    fb = {"titulo": f"{s[0]['time']} tem {br(s[0]['dif'], 1)} vitórias a mais que o esperado",
          "linha_fina": f"NBA {N['temporada']}: expectativa pitagórica",
          "paragrafos": [f"Com {N['n_jogos']} jogos disputados, {s[0]['time']} tem {s[0]['v']} vitórias, mas os pontos "
                         f"marcados e sofridos indicariam {br(s[0]['esperadas'], 1)}. {s[-1]['time']} está "
                         f"{br(abs(s[-1]['dif']), 1)} vitórias abaixo do esperado.",
                         "A expectativa pitagórica nasceu no beisebol e funciona ainda melhor no basquete, onde o "
                         "número de pontos por jogo é alto e a sorte pesa menos em cada partida."]}
    fb["paragrafos"] = paragrafos_recentes(R) + fb["paragrafos"]
    texto, motor = escrever("nba", fatos, INSTR_NOTICIA + INSTR_NBA, fb)
    return enriquecer({"id": "nba", "tipo": "nba", "kicker": "NBA · BALLDONTLIE", "temporada": N["temporada"],
            "situacao": "andamento", "angulo": "sorte", "forca": abs(s[0]["dif"]) / 3,
            "score": abs(s[0]["dif"]) / 3 * 1.35, "texto": texto, "motor_texto": motor, "graficos": ["sorte_nba"],
            "numeros": [{"rotulo": "Jogos", "valor": str(N["n_jogos"]), "detalhe": "temporada atual"},
                        {"rotulo": "Mais acima", "valor": s[0]["time"], "detalhe": f"+{br(s[0]['dif'], 1)} V"},
                        {"rotulo": "Mais abaixo", "valor": s[-1]["time"], "detalhe": f"{br(s[-1]['dif'], 1)} V"}],
            "fonte": "BALLDONTLIE" + (" · placares e líderes: ESPN" if R else "")}, R)


# --------------------------------------------------------------------------- #
#  Roteiro do áudio (≤ 4 min)
# --------------------------------------------------------------------------- #
LIMITE_PALAVRAS = 600


def roteiro(top, outras):
    """Boletim: o assunto principal em profundidade e notas rápidas das outras novidades (cada uma com um número)."""
    notas = [o for o in outras if o.get("nova")][:5] or outras[:3]
    fatos = {"principal": {"competicao": top["kicker"], "materia": top["texto"], "numeros": top.get("numeros")},
             "notas": [{"competicao": o["kicker"].split(" · ")[0], "titulo": o["texto"]["titulo"],
                        "linha_fina": o["texto"].get("linha_fina"), "primeiro_paragrafo": (o["texto"]["paragrafos"] or [""])[0]}
                       for o in notas]}
    instr = ("Transforme o material em um boletim de áudio de 420 a 560 palavras, para ser lido em voz alta. Comece com "
             "'Olá, Adriano. Aqui é o Dados e Esportes.' Conte primeiro a notícia principal com seus números e o "
             "contexto; depois dê uma nota rápida (duas frases, com pelo menos um número) para cada item de 'notas', "
             "dizendo a competição. Use a leitura de processo x resultado só onde ajudar. Encerre em uma frase. "
             "Escreva números e porcentagens como se fala ('sessenta por cento', não '0,6'); datas como 'dia 13'. "
             "Devolva JSON: {\"titulo\": \"...\", \"paragrafos\": [...]}.")
    p = ["Olá, Adriano. Aqui é o Dados e Esportes, com as novidades das competições."]
    p += top["texto"]["paragrafos"][:4]
    for o in notas:
        p.append(f"{o['kicker'].split(' · ')[0]}: {o['texto']['titulo']}.")
    p.append("Esses foram os destaques desta atualização. Até a próxima.")
    fb = {"titulo": top["texto"]["titulo"], "paragrafos": p}
    t, _ = escrever("roteiro", fatos, instr, fb)
    txt = "\n\n".join(t["paragrafos"])
    palavras = txt.split()
    if len(palavras) > LIMITE_PALAVRAS:
        txt = " ".join(palavras[:LIMITE_PALAVRAS])
        txt = txt[: txt.rfind(".") + 1]
    return txt


def falado(txt):
    txt = re.sub(r"(\d)–(\d)", r"\1 a \2", txt)
    txt = re.sub(r"(\d)\.(\d)", r"\1,\2", txt)
    txt = re.sub(r"\bxG\b", "xis gê", txt)
    return txt


# --------------------------------------------------------------------------- #
#  Competições novas: tabelas da ESPN, ligas americanas, seleções e F1
#  Os gráficos dessas matérias vêm prontos em m["barras"] (lista de {titulo, sub, rows, casas}).
# --------------------------------------------------------------------------- #


INSTR_TABELA = (
    "Escreva uma matéria analítica sobre a competição descrita, a partir da classificação (pontos, vitórias, empates, "
    "derrotas, gols pró e contra). Não há dados rodada a rodada nem de chutes. Use 'sorte' (pontos reais menos os "
    "esperados pelo saldo de gols) como contexto. Devolva JSON: {\"titulo\": até 80 caracteres, "
    "afirmativo e específico; \"linha_fina\": até 140 caracteres; \"paragrafos\": 3 a 5 parágrafos, 220 a 340 palavras}. "
    "Se a fase acabou, faça o balanço; se não, diga o que observar nos próximos jogos."
)


def materia_tabela(L, R=None):
    s, T = L["sorte"], L["tabela"]
    nome = f"{L['liga']} {L['temporada']}"
    fatos = {"competicao": nome, "situacao": L["situacao"], "jogos_por_time": L["rodada"], "total_por_time": L["rodadas"],
             "top6": [{k: t[k] for k in ("time", "pts", "j", "v", "e", "d", "gp", "gc", "sg")} for t in T[:6]],
             "diferenca_lider": L["diferenca_lider"], "media_gols": L["gols"]["media"],
             "sorte_acima": s[:2], "sorte_abaixo": s[-2:], "r": L["r_saldo_pontos"],
             "melhor_ataque": L["melhor_ataque"], "melhor_defesa": L["melhor_defesa"], "recentes": fatos_recentes(R)}
    a, b = s[0], s[-1]
    lider = T[0]
    p = [(f"{lider['time']} {'lidera' if L['situacao'] == 'andamento' else 'terminou no topo de'} {nome} com "
          f"{lider['pts']} pontos em {lider['j']} jogos, {pl(L['diferenca_lider'], 'ponto', 'pontos')} à frente de {L['vice']}. "
          f"A média da competição é de {br(L['gols']['media'], 2)} gols por jogo."),
         (f"Pelo saldo de gols, {a['time']} deveria ter {br(a['esperados'], 1)} pontos e tem {a['pts']}: "
          f"{br(a['dif'], 1)} acima do esperado. {b['time']} está no extremo oposto, com {b['pts']} pontos quando o saldo "
          f"indicaria {br(b['esperados'], 1)}."),
         "Saldo de gols prevê o desempenho futuro melhor do que os pontos, porque sofre menos com o acaso de um lance. "
         "Quem está muito acima do esperado tende a desacelerar; quem está abaixo, a se recuperar.",
         "Os gráficos abaixo mostram os números que sustentam essa leitura."]
    dif = L["diferenca_lider"]
    fb = {"titulo": (f"{lider['time']} {'lidera' if L['situacao'] == 'andamento' else 'fecha no topo'} com "
                     f"{pl(dif, 'ponto', 'pontos')} de vantagem") if dif else
                    f"{lider['time']} e {L['vice']} dividem a ponta com {lider['pts']} pontos",
          "linha_fina": f"{nome} · {L['rodada']} de {L['rodadas']} jogos por time", "paragrafos": p}
    fb["paragrafos"] = paragrafos_recentes(R) + fb["paragrafos"]
    texto, motor = escrever(L["id"], fatos, INSTR_NOTICIA + INSTR_TABELA, fb)
    forca = max(abs(a["dif"]), abs(b["dif"])) / 3.2 + 2.0 / (1 + L["diferenca_lider"])
    return enriquecer({"id": L["id"], "tipo": "tabela", "kicker": f"{L['liga']} · {L['pais']}", "temporada": L["temporada"],
            "situacao": L["situacao"], "angulo": "sorte", "forca": round(forca, 3), "score": round(forca, 3),
            "texto": texto, "motor_texto": motor, "liga": L["id"], "graficos": ["sorte", "quadrante"],
            "numeros": [{"rotulo": "Líder" if L["situacao"] == "andamento" else "Primeiro", "valor": lider["time"],
                         "detalhe": f"{lider['pts']} pts em {lider['j']} jogos"},
                        {"rotulo": "Gols por jogo", "valor": br(L["gols"]["media"], 2), "detalhe": f"{L['jogos_disputados']} jogos"},
                        {"rotulo": "Melhor ataque", "valor": L["melhor_ataque"], "detalhe": "gols marcados por jogo"},
                        {"rotulo": "Melhor defesa", "valor": L["melhor_defesa"], "detalhe": "gols sofridos por jogo"}],
            "fonte": L["fonte"] + (" e placares" if R else "")}, R)


INSTR_AMERICANA = (
    "Escreva uma matéria sobre a liga descrita. Como contexto de temporada há a expectativa pitagórica (expoente em "
    "'expoente'): vitórias reais x esperadas pelos {u} marcados e sofridos ('acima', 'abaixo'). Use-a quando ajudar "
    "a explicar a notícia. Devolva JSON: "
    "{{\"titulo\", \"linha_fina\", \"paragrafos\": 3 a 4 parágrafos, 220 a 330 palavras}}."
)


def materia_americana(N, R=None):
    s, u = N["sorte"], N.get("unidade", "pontos")
    nome = f"{N['liga']} {N['temporada']}"
    fatos = {"liga": N["liga"], "temporada": N["temporada"], "situacao": N.get("situacao", "andamento"),
             "expoente": N["expoente"], "jogos": N["n_jogos"], "acima": s[:3], "abaixo": s[-3:],
             "melhor_campanha": N.get("melhor_campanha"), "recentes": fatos_recentes(R)}
    a, b = s[0], s[-1]
    fb = {"titulo": f"{a['time']} tem {br(a['dif'], 1)} vitórias a mais que o esperado",
          "linha_fina": f"{nome}: vitórias reais x expectativa pitagórica",
          "paragrafos": [f"{a['time']} soma {a['v']} vitórias, mas os {u} marcados ({a['pf']}) e sofridos ({a['pa']}) "
                         f"indicariam {br(a['esperadas'], 1)}. {b['time']} está {br(abs(b['dif']), 1)} vitórias abaixo "
                         "do que o próprio saldo sustentaria.",
                         f"A expectativa pitagórica, criada por Bill James no beisebol, estima a porcentagem de vitórias "
                         f"a partir de {u} pró e contra (aqui com expoente {br(N['expoente'], 2)}). Ela costuma prever o "
                         "futuro melhor do que a própria campanha, porque os jogos apertados se decidem quase ao acaso.",
                         "Quem está muito acima do esperado tende a regredir; quem está abaixo, a melhorar."]}
    fb["paragrafos"] = paragrafos_recentes(R) + fb["paragrafos"]
    texto, motor = escrever(N["id"], fatos, INSTR_NOTICIA + INSTR_AMERICANA.format(u=u), fb)
    rows = [{"n": x["time"], "v": x["dif"],
             "tip": f"<b>{_esc(x['time'])}</b><br>{x['v']}V {x['d']}D · esperadas {br(x['esperadas'], 1)}"
                    f"<br><span class=\"m\">{x['pf']} {u} pró · {x['pa']} contra</span>"} for x in s]
    forca = max(abs(a["dif"]), abs(b["dif"])) / (3 if N["liga"] != "MLB" else 6)
    return enriquecer({"id": N["id"], "tipo": "americana", "kicker": f"{N['liga']} · Estados Unidos", "temporada": N["temporada"],
            "situacao": N.get("situacao", "andamento"), "angulo": "sorte", "forca": round(forca, 3), "score": round(forca, 3),
            "texto": texto, "motor_texto": motor, "graficos": ["barras0"],
            "barras": [_barras("Vitórias reais x expectativa pitagórica",
                               f"Vitórias reais menos as esperadas pelos {u} marcados e sofridos (expoente {br(N['expoente'], 2)})",
                               rows)],
            "numeros": [{"rotulo": "Jogos", "valor": str(N["n_jogos"]), "detalhe": "temporada regular"},
                        {"rotulo": "Melhor campanha", "valor": N.get("melhor_campanha", {}).get("time", "—"),
                         "detalhe": f"{N.get('melhor_campanha', {}).get('v', 0)}V {N.get('melhor_campanha', {}).get('d', 0)}D"},
                        {"rotulo": "Mais acima", "valor": a["time"], "detalhe": f"+{br(a['dif'], 1)} V"},
                        {"rotulo": "Mais abaixo", "valor": b["time"], "detalhe": f"{br(b['dif'], 1)} V"}],
            "fonte": N.get("fonte", "ESPN") + (" e placares" if R else "")}, R)


INSTR_SELECOES = (
    "Escreva uma matéria sobre os jogos recentes de seleções (amistosos e Liga das Nações) no período indicado. "
    "Destaque o desempenho do Brasil se houver jogos em 'brasil', as seleções com melhor aproveitamento e os jogos "
    "vencidos por quem chutou menos no alvo. Lembre que amostras de seleções são pequenas e misturam adversários de "
    "níveis muito diferentes. Devolva JSON: {\"titulo\", \"linha_fina\", \"paragrafos\": 3 a 5 parágrafos, 220 a 340 palavras}."
)


def materia_selecoes(S):
    fatos = {k: S[k] for k in ("periodo", "n", "competicoes", "media_gols", "vit_mandante", "empates", "contra_o_jogo",
                               "exemplos_contra", "goleada", "brasil")}
    fatos["ranking"] = [{k: t[k] for k in ("time", "j", "v", "e", "d", "gp", "gc", "ppj")} for t in S["ranking"][:8]]
    for k in ("vit_mandante", "empates", "contra_o_jogo"):  # percentuais prontos, para texto e áudio
        if fatos[k] is not None:
            fatos[k] = pct(fatos[k], 1)
    fatos["periodo"] = [_dia(x) for x in S["periodo"]]
    g = S["goleada"]
    p = [f"Entre {_dia(S['periodo'][0])} e {_dia(S['periodo'][1])}, as seleções fizeram {S['n']} jogos em "
         f"{', '.join(S['competicoes'])}, com média de {br(S['media_gols'], 2)} gols por partida."]
    if S["brasil"]:
        p.append("O Brasil jogou " + str(len(S["brasil"])) + " vezes: " + "; ".join(f"{x['mandante']} {x['gm']} a {x['gv']} {x['visitante']}" for x in S["brasil"]) + ".")
    if S["ranking"]:
        t = S["ranking"][0]
        p.append(f"O melhor aproveitamento no período é de {t['time']}: {br(t['ppj'], 2)} pontos por jogo em {t['j']} partidas.")
    if S["contra_o_jogo"] is not None:
        p.append(f"Em {pct(S['contra_o_jogo'])} dos jogos com vencedor e estatísticas, venceu quem chutou menos no alvo.")
    p.append(f"A maior goleada foi {g['mandante']} {g['gm']} a {g['gv']} {g['visitante']}. Amostras curtas e adversários "
             "desiguais pedem cautela: em seleções, o placar diz menos do que parece.")
    fb = {"titulo": f"{S['n']} jogos de seleções em números", "linha_fina": "Amistosos e Liga das Nações dos últimos 90 dias",
          "paragrafos": p}
    texto, motor = escrever("selecoes", fatos, INSTR_SELECOES, fb)
    rows = [{"n": t["time"], "v": t["ppj"],
             "tip": f"<b>{_esc(t['time'])}</b><br>{t['v']}V {t['e']}E {t['d']}D<br><span class=\"m\">gols {t['gp']}–{t['gc']}</span>"}
            for t in S["ranking"] + S.get("pior", [])]
    rows2 = [{"n": t["time"], "v": t["gp"] - t["gc"], "tip": f"<b>{_esc(t['time'])}</b><br>{t['gp']} marcados · {t['gc']} sofridos em {t['j']} jogos"}
             for t in S["ranking"] + S.get("pior", [])]
    ult = S["brasil"][-1] if S["brasil"] else S["ultimos"][-1]
    return {"id": "selecoes", "tipo": "selecoes", "kicker": "Jogos de Seleções · Mundo", "temporada": S["periodo"][1][:4],
            "situacao": "andamento", "angulo": "selecoes", "forca": 1.0, "score": 1.0, "texto": texto, "motor_texto": motor,
            "graficos": ["barras0", "barras1"],
            "barras": [_barras("Aproveitamento no período", "Pontos por jogo (3 por vitória, 1 por empate), seleções com 3 jogos ou mais", rows, 2),
                       _barras("Saldo de gols no período", "Gols marcados menos sofridos, mesmas seleções", rows2, 0)],
            "numeros": [{"rotulo": "Jogos", "valor": str(S["n"]), "detalhe": f"{_dia(S['periodo'][0])} a {_dia(S['periodo'][1])}"},
                        {"rotulo": "Gols por jogo", "valor": br(S["media_gols"], 2), "detalhe": f"empates {pct(S['empates'])}"},
                        {"rotulo": "Brasil" if S["brasil"] else "Último jogo",
                         "valor": f"{ult['gm']}–{ult['gv']}", "detalhe": f"{ult['mandante']} x {ult['visitante']}"},
                        {"rotulo": "Vitória contra o jogo", "valor": pct(S["contra_o_jogo"]) if S["contra_o_jogo"] is not None else "—",
                         "detalhe": "venceu quem chutou menos no alvo"}],
            "fonte": "ESPN (placares e estatísticas por jogo)"}


INSTR_F1 = (
    "Escreva uma matéria sobre a Fórmula 1. Se a última corrida ('ultima_corrida') foi há poucos dias, ela é a notícia: "
    "vencedor, pódio, quem ganhou ou perdeu mais posições do grid à chegada, abandonos e o efeito no campeonato. "
    "Se a temporada acabou, faça o balanço do campeonato. Como contexto há 'pilotos': 'esperados' são "
    "os pontos que a posição de largada de cada piloto costuma render nesta temporada (média de pontos por posição de "
    "grid), e 'dif' é o que ele somou acima ou abaixo disso; 'pos_ganhas' é a média de posições ganhas do grid à "
    "chegada nas corridas que terminou. Fale da disputa pelo título e de quem transforma largada em pontos. Devolva "
    "JSON: {\"titulo\", \"linha_fina\", \"paragrafos\": 3 a 5 parágrafos, 220 a 340 palavras}."
)


def materia_f1(F):
    P, L, V = F["pilotos"], F["lider"], F["vice"]
    enc = F["situacao"] == "encerrada"
    fatos = {"temporada": F["temporada"], "situacao": F["situacao"], "corridas": f"{F['corridas_disputadas']} de {F['corridas_total']}",
             "classificacao": F["classificacao"][:6], "diferenca_lider_vice": F["diferenca"], "ultima_corrida": F["ultima"],
             "pilotos_acima": P[:3], "pilotos_abaixo": P[-3:], "pontos_por_grid": F["pontos_por_grid"],
             "dias_desde_ultima_corrida": F.get("dias_desde_ultima")}
    a, b = P[0], P[-1]
    fb = {"titulo": f"{L['piloto']} {'campeão' if enc else 'lidera'} com {br(F['diferenca'], 0)} pontos de vantagem",
          "linha_fina": f"Fórmula 1 {F['temporada']} · {F['corridas_disputadas']} de {F['corridas_total']} corridas",
          "paragrafos": [f"{L['piloto']} ({L['equipe']}) {'fechou' if enc else 'chega a'} {br(L['pts'], 0)} pontos e "
                         f"{pl(L['vitorias'], 'vitória', 'vitórias')}, {br(F['diferenca'], 0)} à frente de {V['piloto']}.",
                         f"Pela posição de largada, {a['piloto']} deveria ter somado {br(a['esperados'], 0)} pontos e somou "
                         f"{br(a['pts'], 0)}: {br(a['dif'], 0)} a mais. {b['piloto']} ficou {br(abs(b['dif']), 0)} abaixo do que o grid prometia.",
                         "Largar na frente é metade do trabalho na F1; o resto é ritmo de corrida, estratégia e confiabilidade. "
                         "Medir pontos contra o grid separa o carro rápido em uma volta do pacote que rende no domingo."]}
    U0 = F["ultima"].get("resultado") or []
    fatos["ultima_corrida"] = {**{k: F["ultima"][k] for k in ("nome", "data", "podio")}, "resultado": U0[:10],
                               "abandonos": [r["piloto"] for r in U0 if r["status"] and not r["status"].startswith(("Finished", "+", "Lapped"))]}
    texto, motor = escrever("f1", fatos, INSTR_F1, fb)
    top = F["classificacao"][:10]
    rows = [{"n": d["piloto"].split(" ")[-1], "v": d["pts"], "tip": f"<b>{_esc(d['piloto'])}</b><br>{_esc(d['equipe'])}<br>{d['vitorias']} vitórias"} for d in top]
    rows2 = [{"n": p["piloto"].split(" ")[-1], "v": p["dif"],
              "tip": f"<b>{_esc(p['piloto'])}</b><br>{br(p['pts'], 0)} pontos · esperados pelo grid {br(p['esperados'], 0)}"
                     f"<br><span class=\"m\">{br(p['pos_ganhas'], 1)} posições ganhas por corrida · {p['abandonos']} abandonos</span>"} for p in P]
    U = F["ultima"].get("resultado") or []
    m = {"id": "f1", "tipo": "f1", "kicker": "Fórmula 1 · Mundial de Pilotos", "temporada": F["temporada"],
            "situacao": F["situacao"], "angulo": "grid", "forca": 1.0, "score": 1.0, "texto": texto, "motor_texto": motor,
            "graficos": ["barras0", "barras1"],
            "barras": [_barras("Classificação de pilotos", "Pontos no campeonato, dez primeiros", rows, 0),
                       _barras("Pontos acima do que o grid prometia", "Pontos reais menos a média de pontos da posição de largada nesta temporada", rows2, 0)],
            "numeros": [{"rotulo": "Campeão" if enc else "Líder", "valor": L["piloto"], "detalhe": f"{br(L['pts'], 0)} pts · {L['equipe']}"},
                        {"rotulo": "Vantagem", "valor": br(F["diferenca"], 0), "detalhe": f"sobre {V['piloto']}"},
                        {"rotulo": "Corridas", "valor": f"{F['corridas_disputadas']}/{F['corridas_total']}", "detalhe": "temporada " + F["temporada"]},
                        {"rotulo": "Última", "valor": F["ultima"]["nome"].replace(" Grand Prix", ""), "detalhe": " · ".join(F["ultima"]["podio"])}],
            "fonte": "Jolpica (Ergast) · resultados oficiais"}
    gan = [r for r in U if r["ganhou"] is not None]
    if gan:
        m["barras"].append(_barras(f"{F['ultima']['nome']}: do grid à bandeirada",
                                   "Posições ganhas (ou perdidas) entre a largada e a chegada",
                                   [{"n": r["piloto"].split(" ")[-1], "v": r["ganhou"],
                                     "tip": f"<b>{_esc(r['piloto'])}</b> ({_esc(r['equipe'])})<br>largou {r['grid']}º, chegou {r['pos']}º"
                                            f"<br><span class=\"m\">{_esc(r['status'] or '')}{' · volta mais rápida' if r['volta_rapida'] else ''}</span>"}
                                    for r in gan], 0))
        recente = (F.get("dias_desde_ultima") or 99) <= 10
        m["graficos"] = (["barras2", "barras0", "barras1"] if recente else ["barras0", "barras1", "barras2"])
    return m
