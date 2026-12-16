# Dados & Esportes

Página de análises estatísticas de esporte no espírito *Moneyball*: expectativa pitagórica (sorte x processo),
gols esperados (xG), zebras, fator casa e um destaque para o tópico mais
interessante do momento.

**Atualização:** uma vez por dia, às 16h (horário de Brasília). Uma tarefa agendada edita `.github/gatilho.txt`, o que dispara
o workflow `.github/workflows/atualizar.yml`, que puxa das APIs os dados e gera matérias novas. Não há limite de competições:
as que tiverem dados novos são atualizadas e sobem para o topo; as demais permanecem como estavam, na mesma ordem.
Também roda sob demanda em *Actions → Atualizar dados → Run workflow*.

## O que a página publica

Matérias de jornalismo de dados sobre as **edições do ano corrente** (temporada 2026 ou 2026/27): texto analítico
(escrito pelo Gemini a partir dos números calculados, ou por um modelo próprio quando não há chave) e infográficos —
corrida pela liderança, sorte x processo (pontos reais x esperados pelo saldo), momento (últimos 5 jogos), jogos
decididos por um gol, ataque x defesa, placares mais comuns, mando de campo e placar x volume de jogo.
A matéria mais forte da competição em andamento vira o **tópico do dia**.

## Fontes

| Fonte | O que entra | Chave (segredo do repositório) |
|---|---|---|
| TheSportsDB | rodadas completas da temporada atual: Premier League, La Liga, Serie A, Bundesliga, Ligue 1, Brasileirão | opcional `THESPORTSDB_KEY` |
| API-SPORTS | estatísticas por partida (chutes, posse, xG); o plano gratuito só libera ontem–amanhã, então o acervo cresce dia a dia | `API_SPORTS_KEY` |
| BALLDONTLIE | NBA da temporada atual (expectativa pitagórica) | `BALLDONTLIE_KEY` |
| API Futebol | Brasileirão da edição anterior, usado só como comparação | `API_FUTEBOL_KEY` |
| StatsBomb Open Data | arquivo histórico de xG (edições anteriores) | não precisa |
| Gemini | textos das matérias | `GEMINI_API_KEY` |

## Estrutura

- `index.html` — a página (instalável como app)
- `scripts/atualizar.py` — orquestra a coleta e as matérias
- `scripts/temporadas.py` — reconstrói as temporadas rodada a rodada e calcula as análises
- `scripts/materias.py` — escolhe o ângulo de cada matéria e escreve o texto
- `scripts/rodada_apisports.py` — acervo de estatísticas por partida
- `scripts/sonda.py` — diagnóstico do que cada API entrega
- `data/latest.json` — dados da última coleta; `data/historico/` — um resumo por dia
