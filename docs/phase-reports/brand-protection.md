# Brand Protection — Bayo, Digital Supervisor

## What it does
- Every day Bayo checks for fake copies of the business online:
  - look-alike web addresses (typos, swapped letters, other endings, added words like "login" or "promo")
  - new security certificates that use the business name (crt.sh, free)
  - cloned pages: compares the fake page to the real site (same text, same title, password or card forms, files loaded from the real site)
- Each finding gets a score (0–100) and a risk: low, medium or high, with plain reasons.
- Owners and admins get an email for new medium and high risks. Addresses in emails and on screen are shown as `name[.]com` and are never clickable.
- Each finding is a case: New → Watching → Reported → Taken down, or "Not a threat" (never flagged again).
- If a reported fake site goes offline, it is marked Taken down automatically.
- Team members can report a fake website or social media account by hand.
- Bayo writes takedown requests (to the registrar or hosting company, with the evidence) and warnings for customers (WhatsApp, Instagram, Facebook or email).

## Cost
$0. Uses DNS lookups, crt.sh and RDAP, which are free. Only Bayo's writing uses AI credit.

## Safety
- Fetching a suspect page refuses private network addresses, checks every redirect, and reads at most 1 MB.
- Page content is treated as untrusted data.
- Data is separated per business by database row security.

## Limits
- Social media accounts are not scanned automatically (no free, allowed API). They are reported by hand.
- Manual "Check now" is limited to once every 30 minutes.
