# Dados & Esportes

Página de análises estatísticas de esporte no espírito *Moneyball*: expectativa pitagórica (sorte x processo),
gols esperados (xG), zebras, fator casa e um **resumo em áudio de até 4 minutos** sobre o tópico mais
interessante do momento.

**Atualização:** 8 vezes por dia, a cada 3 horas (00:41, 03:41, 06:41, 09:41, 12:41, 15:41, 18:41, 21:41 – Brasília),
pelo GitHub Actions (`.github/workflows/atualizar.yml`). Também roda sob demanda em *Actions → Atualizar dados e áudio → Run workflow*.

## Fontes

| Fonte | O que entra | Chave (segredo do repositório) |
|---|---|---|
| TheSportsDB | tabelas e últimos jogos: Brasileirão, Premier League, La Liga, NBA, NFL | opcional `THESPORTSDB_KEY` (sem ela usa a gratuita `123`) |
| API-SPORTS | tabelas Brasileirão e Premier League | `API_SPORTS_KEY` |
| BALLDONTLIE | todos os jogos da NBA na temporada → pitagórica | `BALLDONTLIE_KEY` |
| StatsBomb Open Data | xG por chute: Euro 2024, Copa América 2024, Copa 2022 | não precisa |
| API Futebol | tabela e artilharia do Brasileirão | `API_FUTEBOL_KEY` |
| Gemini (opcional) | texto do roteiro e voz (TTS) | `GEMINI_API_KEY` |

Sem a chave do Gemini, o roteiro sai de um modelo próprio e a voz vem do `edge-tts` (pt-BR-AntonioNeural), sem custo.
Fonte sem chave ou fora do ar é marcada como inativa na seção "Fontes" e o resto da página continua.

Para adicionar chaves: *Settings → Secrets and variables → Actions → New repository secret*.

## Estrutura

- `index.html` — a página (instalável como app)
- `scripts/atualizar.py` — coleta, análises, tópico do dia, roteiro e áudio
- `data/latest.json` — dados da última coleta; `data/historico/` — um resumo por dia
- `audio/resumo.mp3` — o áudio do tópico do dia (só é regerado quando o roteiro muda)
