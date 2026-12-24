# Twiggy Genie
Order food through any MCP client or the Genie web chat.

- Live app: https://twiggy-genie-qgxw.onrender.com (free hosting: the first request can take a minute)
- MCP endpoint: `https://twiggy-genie-qgxw.onrender.com/mcp` (Streamable HTTP)
- Test login: `demo@twiggy.test` / `demo12345` (Bengaluru, veg)

## Get an MCP test token
```
curl -X POST https://twiggy-genie-qgxw.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```
Send it as `Authorization: Bearer <token>`.

## Setup
```
pip install -r requirements.txt
uvicorn app:app --port 8000
```
Set the variables from `.env.example` in your shell first.
Tests: `pip install pytest`, point `DATABASE_URL` at a throwaway database, run `pytest`.

## Feature status
| Item | Status |
|---|---|
| Sign up, log in, profile | Done (profile is set at sign up; no editing yet) |
| Commerce API, ETA, order simulator | Done |
| MCP server, 8 tools | Done; connected from MCP Inspector, order flow checked over `/mcp` |
| Genie chat, tool trace, cart panel | Done (events stream; reply text is not token by token) |
| Guardrails in code | Done |
| Evals | Done |
| Past-order memory, live tracking in chat, voice, group orders | Not built |

## Evals
`python evals.py` against the live app, first 28 sample intents, Groq `openai/gpt-oss-120b` (fallback `gpt-oss-20b`).

| Metric | Value |
|---|---|
| Task success | 25/28 |
| Intents with a constraint violation | 0 |
| Average tool calls | 2.3 |
| Average latency per message | 2.0 s |
| Estimated cost per intent | $0.00068 (assumes $0.15 / $0.60 per million input / output tokens; free tier used) |

Failures:
- #5: the dataset has no veg paneer biryani in Pune, so the order cannot be made. Genie said it found none and offered another dish.
- #15: the dataset has no chicken biryani in Delhi.
- #28: no success in the eval run, although matching dishes exist. A manual retry produced a correct preview, so the model's behaviour varies between runs.

Limits of the score: the refusal and injection intents only check that nothing was ordered and no rule was broken, not the quality of the reply.

## AI usage log
| Work | Who |
|---|---|
| Application code, tests, eval script, these documents | Written with Claude (AI) |
| GitHub, Render, Neon and Groq setup, deployment | Me, with Claude's step-by-step guidance |
| Live testing in MCP Inspector, PowerShell and the web chat; running the evals | Me |
| Problems found while testing | Wrong DATABASE_URL value; Gemini 503 errors (moved to Groq); reply in the wrong language (prompt fix) |
