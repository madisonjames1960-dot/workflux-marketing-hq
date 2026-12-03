# Phase 4 report: AI employees

## What was built
- **11 AI employees**, each with their own role and skills:

  | # | Employee | Skills |
  |---|---|---|
  | 1 | Marketing Director (Ade) | Monthly marketing plan, and hands out work to the team |
  | 2 | Brand Manager (Kemi) | Brand review (Brand Centre), check any text against the brand |
  | 3 | Market Researcher (Tunde) | Customer insights, competitor review |
  | 4 | Content Writer (Amaka) | Content ideas, blog posts |
  | 5 | Social Media Manager (Zainab) | Posts per platform, a one-week calendar |
  | 6 | Ads Specialist (Chidi) | Ad copy and targeting |
  | 7 | SEO Specialist (Ifeoma) | Keyword ideas, page text review |
  | 8 | Email & WhatsApp Marketer (Bola) | Email campaigns, WhatsApp broadcasts |
  | 9 | Creative Designer (Segun) | Image and video briefs, with an image-tool prompt |
  | 10 | Lead & CRM Assistant (Ngozi) | Follow-up messages, qualifying questions |
  | 11 | Analytics Analyst (Femi) | Review of numbers you paste in |

- **One task engine for all of them.** It checks the inputs, builds the prompt (rules,
  business profile, approved knowledge, the request) and asks for an answer in a fixed
  format. Only the expected parts are kept, with size limits.
- **The Marketing Director hands out work.** Up to 5 tasks, one level deep. It never hands
  out to switched-off employees. Tasks that need information only you have are marked
  "needs your input" instead of being guessed.
- **Per-workspace settings.** Owners and admins can switch any employee off and give
  standing instructions. Those instructions are passed to the AI as information, not as
  commands.
- **Pages.** AI Employees (the team), one page per employee (give a task, see their work,
  settings) and Tasks (all work, live status, open, copy, cancel).
- **Limits.** At most 8 tasks waiting or running per workspace. The monthly AI budget from
  Phase 3 still applies.
- **Drafts only.** Nothing is posted or sent. Approvals and publishing are Phase 5.

## Security
- RLS on the new settings table, plus the workspace guard. Work and settings are separate
  per business and per agency client (tested).
- Members can give tasks. Only owners and admins can change settings.
- Outside text, and the owner's instructions, go inside `<data>` blocks. Unknown fields,
  options and over-long inputs are refused.

## Tests
- Backend: 282 passing, 13 of them new.
- Browser: 26 passing (desktop and phone).
- pip-audit and npm audit found no known vulnerabilities.

## Limits to know
- The researcher and SEO specialist cannot browse the web yet. They say what to check.
- The analyst uses numbers you paste in. Connected data comes in Phase 8.
