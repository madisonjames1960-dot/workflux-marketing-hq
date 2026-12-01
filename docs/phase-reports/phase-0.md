# Phase 0 — Inspection and architecture

Full report (architecture, database design, risks, sequence):
https://claude.ai/artifact/PeWgLuKJrmtKY8MFwnZn7q

## Decisions approved (2026-12-01)

1. Project lives in its own private repo: `workflux-marketing-hq`.
2. Own agent task engine is the core. Hermes Agent comes later, behind an adapter, in a locked-down sandbox.
3. Cloud AI (Anthropic/OpenAI) first. Managed Ollama added once paying customers exist.
4. Paystack first, Stripe second.
5. Workflux brand colours and logo style may be reused. No code or data from other Workflux products.

## Agreed order change

Subscriptions and billing move up to right after the approval centre, so a sellable version comes sooner.
