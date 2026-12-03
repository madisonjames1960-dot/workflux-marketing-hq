# Phase 7 and 8 report: Social, CRM, Leads, Integrations and Analytics

## Phase 7

### Leads and CRM
- **Pipeline:** New → Contacted → Qualified → Quote sent → Won or Lost. Each lead can have
  a value, a follow-up date, tags and a marketing consent flag.
- **Activity log:** notes, calls, messages and meetings. Stage changes are logged
  automatically.
- **Website contact form:** a public address (stored hashed) that can be replaced or turned
  off. It has a hidden bot trap and rate limits, and it records consent. Every message
  becomes a new lead.
- **CSV import and export.** Import checks every row and skips duplicates. Export is
  protected against spreadsheet formula tricks.
- **"Write follow-ups with AI".** The Lead & CRM Assistant writes messages using the lead's
  details. The lead's own words are passed to the AI as information only.

### Integrations and automatic posting
- **Webhook (works today).** Each post is sent, signed, to Zapier, Make, n8n or your own
  server. From there it can reach Instagram, LinkedIn, X, TikTok and more.
  - Only https addresses are accepted.
  - Private, local and cloud-metadata addresses are refused, checked both when saved and
    before every send.
  - Redirects are not followed.
- **Facebook Page.** Full connection and posting are built. They switch on once the
  platform's Meta app keys are added (`META_APP_ID`, `META_APP_SECRET`, `API_PUBLIC_URL`).
- **Scheduling with a destination posts automatically.** At the scheduled time, a
  background task re-checks that the content is unchanged since approval, then posts it.
  - "Post now" is available.
  - Outages are retried.
  - Every attempt is logged.
  - A row lock stops anything being posted twice.
  - Changing the destination unschedules the content.
- **Social Media page:** what's coming up, what was published, and the posting log.

## Phase 8: Analytics and reports
- **Counted only from real records:**
  - new leads, wins, win rate, value won, days to win
  - leads by source and the pipeline
  - content created, published and waiting, and published by channel
  - average time to approve
  - automatic posts sent or failed
  - AI tasks by employee, and AI cost against the budget
- **Weekly charts for the last 12 weeks** (leads and content published). Each can be viewed
  as a table.
- **Channel numbers per month, typed in by the team:** followers, reach, engagements,
  clicks, messages.
- **"Write my report".** The AI Analyst explains the real numbers and suggests next steps.
- **CSV export** (owners and admins).

## Tests
- Backend: 356 passing. 6 new tables and tables with RLS: leads, lead_activities,
  lead_forms, connected_accounts, publish_attempts, channel_metrics.
- Browser: 34 passing, on desktop and phone.
- pip-audit and npm audit found no known vulnerabilities.

## Waiting on
- **Meta app keys,** to switch on direct Facebook posting.
- **Direct Instagram, LinkedIn, X and TikTok posting.** Each needs its own developer app.
  The webhook covers them today.
- **Phase 6, Billing,** is planned last, as agreed.
