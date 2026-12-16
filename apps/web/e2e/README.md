# End-to-end tests

Real browser (desktop + phone size) → real web app → real backend → real database.

1. Create a separate database `wmhq_e2e` (never the dev or production one).
2. Start the backend against it on port 8801, writing emails to a file the tests read
   (`EMAIL_BACKEND=file EMAIL_FILE_PATH=/tmp/wmhq-e2e-emails.jsonl APP_BASE_URL=http://127.0.0.1:3100`),
   with the background worker on (`RUN_AI_WORKER=true`), because sending and website health checks run as background jobs:

   ```
   cd apps/api
   DATABASE_URL=postgresql+psycopg://...@localhost:5432/wmhq_e2e alembic upgrade head
   uvicorn app.main:app --port 8801
   ```

   CI also blocks the backend's own web requests (`HTTPS_PROXY=http://127.0.0.1:9`), so
   background checks never wait on outside sites:

   ```
   HTTPS_PROXY=http://127.0.0.1:9 HTTP_PROXY=http://127.0.0.1:9 NO_PROXY=127.0.0.1,localhost uvicorn app.main:app --port 8801
   ```

3. Build and test the web app (API_ORIGIN is fixed at build time):

   ```
   cd apps/web
   API_ORIGIN=http://127.0.0.1:8801 npm run build
   npx playwright install chromium
   npx playwright test
   ```
