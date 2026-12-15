# Dados & Esportes

Página de análises estatísticas de esporte no espírito *Moneyball*: expectativa pitagórica (sorte x processo),
gols esperados (xG), zebras, fator casa e um **resumo em áudio de até 4 minutos** sobre o tópico mais
interessante do momento.

**Atualização:** 8 vezes por dia, a cada 3 horas (00:41, 03:41, 06:41, 09:41, 12:41, 15:41, 18:41 e 21:41, horário de Brasília),
pelo GitHub Actions (`.github/workflows/atualizar.yml`). Também roda sob demanda em *Actions → Atualizar dados e áudio → Run workflow*.

## O que a página publica

Matérias de jornalismo de dados sobre as **edições do ano corrente** (temporada 2026 ou 2026/27): texto analítico
(escrito pelo Gemini a partir dos números calculados, ou por um modelo próprio quando não há chave) e infográficos —
corrida pela liderança, sorte x processo (pontos reais x esperados pelo saldo), momento (últimos 5 jogos), jogos
decididos por um gol, ataque x defesa, placares mais comuns, mando de campo e placar x volume de jogo.
A matéria mais forte da competição em andamento vira o **tópico do dia**, com áudio de até 4 minutos.

## Fontes

| Fonte | O que entra | Chave (segredo do repositório) |
|---|---|---|
| TheSportsDB | rodadas completas da temporada atual: Premier League, La Liga, Serie A, Bundesliga, Ligue 1, Brasileirão | opcional `THESPORTSDB_KEY` |
| API-SPORTS | estatísticas por partida (chutes, posse, xG); o plano gratuito só libera ontem–amanhã, então o acervo cresce dia a dia | `API_SPORTS_KEY` |
| BALLDONTLIE | NBA da temporada atual (expectativa pitagórica) | `BALLDONTLIE_KEY` |
| API Futebol | Brasileirão da edição anterior, usado só como comparação | `API_FUTEBOL_KEY` |
| StatsBomb Open Data | arquivo histórico de xG (edições anteriores) | não precisa |
| Gemini | textos das matérias, roteiro e voz do áudio | `GEMINI_API_KEY` |

## Estrutura

- `index.html` — a página (instalável como app)
- `scripts/atualizar.py` — orquestra a coleta, as matérias e o áudio
- `scripts/temporadas.py` — reconstrói as temporadas rodada a rodada e calcula as análises
- `scripts/materias.py` — escolhe o ângulo de cada matéria e escreve o texto
- `scripts/rodada_apisports.py` — acervo de estatísticas por partida
- `scripts/sonda.py` — diagnóstico do que cada API entrega
- `data/latest.json` — dados da última coleta; `data/historico/` — um resumo por dia
- `audio/resumo.mp3` — o áudio do tópico do dia (só é regerado quando o roteiro muda)
