# Phase 5 report: Strategy, Content Studio, Campaigns and Approvals

## What was built
- **Marketing Strategy.** Save the Marketing Director's plan (or a blank one). One plan is
  active per workspace, and older ones are archived.
- **Content Studio.** Write content or save AI work into it. Status tabs, search, a 5-week
  calendar, and a page for each item with its full history.
- **Save AI work in one click.** Posts, calendar days, ads (each variant), emails, WhatsApp
  messages, blog posts, design briefs, follow-ups and brand-checked text. Each piece
  becomes its own draft and keeps a link to the AI work it came from.
- **Campaigns.** Name, goal, dates, channels, budget and status. Content can be linked to
  a campaign.
- **Approval engine and Approvals page:**
  `draft → waiting for approval → approved → scheduled → published`, plus
  "changes requested" (with a required comment) and archive or reopen.
  - If the words of approved or scheduled content are changed, it goes back to draft and
    must be approved again. What goes out is always what was approved.
  - Only owners and admins approve, schedule and mark as published. Members write drafts
    and send them for approval. Viewers can only read.
  - Every step is kept in an append-only history and in the audit log.

## Security
- RLS and a workspace guard on all 4 new tables. The database refuses content linked to
  another workspace's campaign. The history cannot be changed or deleted, which is tested.
- Search treats `%` and `_` as normal letters. Schedule times must be in the future and
  include a time zone.

## Tests
- Backend: 314 passing, 32 of them new.
- Browser: 28 passing. The full approval journey is tested on desktop and phone.

## Not yet
- Automatic posting to social media comes with Integrations in Phase 7. Until then, post the
  content yourself and press "Mark as published".
