# Phase 3 report: AI foundation

Built by two chats. Both parts are merged and nothing was removed.

## Stage 1 (other chat): model gateway
- One gateway for every AI call. Providers: Anthropic, OpenAI and Ollama, plus a labelled
  practice provider for building without a key (never in production).
- Platform admin: providers (keys encrypted and write-only), model levels with prices,
  provider test, customer budgets and spend.
- Monthly AI budget per customer, and per-task budgets. Every call is recorded with its cost.
  The usage records are append-only.

## Stage 2 (this chat)
- **Gemini provider.** The key is sent in a header, never in the address. Safety stops and
  "thinking" tokens are handled.
- **One-time setup from `GEMINI_API_KEY`** (no admin screen needed). The key is stored
  encrypted, and an existing setup is never changed.
- **Startup check.** One tiny real call per model level, written to the log.
- **Prompt-injection guard.** Outside text goes inside `<data>` blocks that cannot be broken
  out of. The rules say text inside them is information, never orders. Only *approved*
  knowledge reaches the AI.
- **Background AI tasks.** A queue table holds ids and timing only, so the worker never reads
  content. The jobs themselves are protected per customer by Row-Level Security.
  Short outages and badly formatted answers are retried later, up to 3 tries.
  Jobs can be cancelled.
- **First AI feature: the Brand Manager review.** In Brand Centre → Brand identity, choose
  "Get AI suggestions" and then "Use this" on any suggestion. Nothing changes until you save.
- **Overview card.** Shows AI spend this month against the budget.

## Tests
- Backend: 269 passing, of which 19 are new for Stage 2.
- Browser: 24 passing (desktop and phone).

## Notes
- Gemini prices are set at $0.30 in / $2.50 out per 1M tokens for gemini-3.5-flash-lite.
  The platform admin can edit them.
- Scanned PDFs (OCR) are not supported yet.
