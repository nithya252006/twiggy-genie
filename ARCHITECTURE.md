# Architecture
```mermaid
flowchart LR
  Browser -->|/api/chat| Genie
  Client[MCP client] -->|/mcp + bearer token| Tools[MCP tools]
  Genie -->|MCP over HTTP, user's token| Tools
  Genie --> LLM[Groq]
  REST[REST API] --> Tools
  Tools --> DB[(Neon Postgres)]
  Tools --> Data[Catalogue JSON in memory]
```
One Python process. `app.py`: rules, commerce logic, MCP tools, auth. `genie.py`: agent. `rest.py`: REST. `index.html`: UI.

## Data model
| Table | Columns |
|---|---|
| users | id, email, pw (scrypt + salt), token (SHA-256), profile (JSON) |
| cart | uid, dish, qty |
| confirms | id, uid, cart snapshot, total, expires |
| orders | id, uid, items, total, placed, cancelled |

## Safety
- One function, `blocked()`, checks allergen, diet and city for search, menu, cart and order.
- `place_order` needs a confirmation id that belongs to the user, matches the current cart, is under 5 minutes old and unused.
- Totals above ₹2,000 need a second approval.
- Genie's model is not given `place_order`. Code places the order only when the user replies yes to a preview.
- Restaurant descriptions are never sent to any client, so instructions hidden in them cannot reach a model.

## Trade-offs and known gaps
- An outside MCP client can call `place_order` straight after `preview_order`; the server cannot prove a human said yes.
- Chat history and pending previews live in memory and are lost on restart.
- Order status is computed from elapsed time (one stage per minute), so there is no background worker.
- Catalogue is read from JSON, not the database: simple, but changes need a redeploy.
- One token per user: logging in again invalidates the old token.
- `/api/eval/token` is open because the test contract requires it. There is no rate limiting.
- Database calls are synchronous, which limits concurrency.
