# Email setup (Resend)

Marketing HQ sends: email confirmation, password reset, team invitations, security alerts.

## One-time setup in Resend

1. **Domain.** Resend → **Domains** → add the sending domain (for example `workfluxhq.site`)
   and add the DNS records it shows at your domain provider. Wait until it says **Verified**.
2. **API key.** Resend → **API Keys** → **Create API Key**
   - Name: `marketing-hq-production` (separate key per environment; never reuse another app's key)
   - Permission: **Sending access**, limited to that domain
3. Put it in the server's environment settings (Render → service → Environment), never in git
   or chat:

   ```
   EMAIL_BACKEND=resend
   RESEND_API_KEY=re_...
   EMAIL_FROM=Workflux Marketing HQ <no-reply@workfluxhq.site>
   APP_BASE_URL=https://<your web app address>
   ```

The backend refuses to start in staging/production if these are missing or unsafe.

## Checking it works

Sign up with a real inbox: the confirmation email should arrive within a minute. Results of
every send (sent / failed and the reason) are in the `email_log` table. Resend's dashboard
shows delivery, bounces and spam reports.
