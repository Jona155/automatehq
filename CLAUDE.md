# AutomateHQ - Project Context

## Overview
Web application that automates HR processes — primarily work card (timesheet image) processing for staffing/payroll companies. Core use cases: extract structured data from handwritten/scanned work card images using AI vision, manage employees, and export payroll-ready CSVs.

## Architecture

**Monorepo with three services, deployed on Heroku:**

```
frontend/   React 18 + TypeScript + Vite + Tailwind CSS v4
backend/    Flask REST API (Python)
worker/     Background extraction worker (Python)
```

**Database:** PostgreSQL — images stored as BYTEA blobs, no external object storage.

**Queue:** Postgres table-based polling (no Redis/Celery). Worker polls every 5s for `PENDING` jobs.

**External APIs:** OpenAI Vision (gpt-4o-mini) for image extraction, Twilio for WhatsApp messaging.

---

## Service Details

### Frontend (`frontend/`)
- **React 19 + React Router v7 + Tailwind v4 + Recharts**
- Route structure: `/:businessCode/<section>` (multi-tenant via URL)
- Auth: JWT stored in localStorage, Axios interceptor adds `Bearer` header
- `src/api/` — typed Axios clients per domain
- `src/pages/` — 9 full pages; `src/components/` — 19 components
- `src/types/index.ts` — shared TypeScript interfaces (~285 lines)
- `src/context/` — `AuthContext`, `SidebarContext`

### Backend (`backend/app/`)
- **Flask 3 + Flask-SQLAlchemy + Flask-Migrate (Alembic)**
- App factory in `__init__.py`; blueprints registered per domain
- **Layers:** `api/` → `repositories/` → `models/`; `services/` for complex logic
- `repositories/base.py` — generic base repository pattern
- Multi-tenancy: all queries scoped by `business_id` FK
- JWT auth via `auth_utils.py`; `business_context.py` for tenant scoping

**API Blueprints:**
| Route | File | Purpose |
|---|---|---|
| `/api/auth` | `api/auth.py` | Login, current user |
| `/api/businesses` | `api/businesses.py` | Business CRUD |
| `/api/sites` | `api/sites.py` | Site management |
| `/api/employees` | `api/employees.py` | Employee CRUD + bulk import |
| `/api/users` | `api/users.py` | Admin user management |
| `/api/work_cards` | `api/work_cards.py` | Work card lifecycle (note: **underscore**, unlike every other multi-word prefix) |
| `/api/dashboard` | `api/dashboard.py` | Metrics/summaries |
| `/api/employee-imports` | `api/employee_imports.py` | Import history |
| `/api/public` | `api/public_portal.py` | Guest upload via token |
| `/api/analytics` | `api/analytics.py` | Scorecards, site/employee drill-downs |
| `/api/missing-cards` | `api/missing_cards.py` | Missing work card reports |
| `/api/telegram` | `api/telegram_settings.py` | Telegram integration settings |
| `/api/whatsapp` | `api/whatsapp_settings.py` | WhatsApp integration settings |
| `/api/sites/tariff-import` | `api/site_tariff_import.py` | Site tariff bulk import |
| `/api/sites` | `api/site_hours_import.py` | Site hours bulk import (shares the `sites` prefix) |
| `/api/sites` | `api/site_reports.py` | Report preview & editing: `/<site_id>/reports/<summary\|salary>` (shares the `sites` prefix) |
| `/api/payroll-hub` | `api/payroll_hub.py` | Payroll hub: releases to payroll, accountant reads/downloads, notes, folder files, sending reports + contractor replies |

Prefixes above are read from the `Blueprint(...)` declarations in `backend/app/api/`.
`work_cards` is the one that uses an underscore — assuming a hyphen there yields a 404.

### Worker (`worker/`)
- **run.py** — polling loop; picks up `PENDING` extractions, orchestrates pipeline
- **extractor.py** — OpenCV preprocessing + OpenAI Vision API; Pydantic output models; passport normalization; targeted re-reads for low-quality rows
- **matcher.py** — matches extracted employee name/passport to DB (exact → fuzzy → multi-site fallback)
- Max 3 retries per job; 30-min stale lock timeout

---

## Database Schema (Key Tables)

| Table | Purpose |
|---|---|
| `businesses` | Multi-tenancy root |
| `users` | Admin users (email, phone, role, password_hash) |
| `sites` | Work locations (site_name, site_code) |
| `employees` | Worker records (full_name, passport_id, phone) |
| `work_cards` | Uploaded card metadata (month, review_status) |
| `work_card_files` | Image BYTEA blobs |
| `work_card_extraction` | AI extraction results + match status |
| `work_card_day_entries` | Per-day hours with conflict tracking |
| `export_runs` | Payroll export history |
| `audit_events` | Action audit trail |
| `upload_access_requests` | Public portal guest tokens |

---

## Core Workflow
1. **Upload** — Admin uploads work card images (single or batch) by site/month
2. **Extract** — Worker preprocesses image → sends to OpenAI Vision → gets structured JSON (name, passport, daily hours)
3. **Match** — Worker matches extracted identity to employee DB
4. **Review** — Admin reviews/corrects extraction accuracy in UI
5. **Approve** — Admin approves final data
6. **Export** — Generate payroll-ready CSV via `hours_matrix_service.py`

---

## Multi-Tenancy
- Every entity has a `business_id` FK
- Frontend routes include `/:businessCode/` prefix
- `TenantGuard` component validates user-to-business mapping
- All repository queries filter by `business_id`
- Global uniqueness: user email/phone, employee passport_id

---

## Key Files to Know
- `backend/app/__init__.py` — Flask app factory, blueprint registration
- `backend/app/models/work_cards.py` — core work card ORM models
- `backend/app/api/work_cards.py` — work card API (40KB, most complex)
- `backend/app/api/sites.py` — site API (56KB, largest)
- `worker/extractor.py` — AI extraction logic (48KB)
- `worker/run.py` — worker main loop (19KB)
- `frontend/src/types/index.ts` — all shared TS types
- `frontend/src/App.tsx` — route definitions

## Deployment
- **Heroku Procfile:** `web` (gunicorn Flask), `worker` (Python poller), `release` (alembic migrations)
- Flask serves the React build (`frontend/dist/`) as static files in production
- Dev: Vite on port 5173, Flask on 5000, Vite proxies `/api` to backend
- Env vars: `DATABASE_URL`, `SECRET_KEY`, `OPENAI_API_KEY`, `TWILIO_*`, `CORS_ORIGINS`, `JWT_*`

## Site reports (Summary / Salary)
- Generation lives in `backend/app/services/sites/report_export.py` (matrix loader + XLSX writers); `api/sites.py` re-exports the names.
- `backend/tests/golden/` pins the exact XLSX output. A failing `test_report_golden.py` means downloads changed — regenerate only on purpose (`UPDATE_REPORT_GOLDEN=1`).
- **Report editor** (`REPORT_EDITOR_ENABLED=true`, off by default): a saved cell is written straight into the employee's work card day entry (`report_adjustments_service._DayWriter`) — the card the report loader picks for that employee, marked `source='MANUAL'` like a review-screen save. An employee with no card that month gets a `MANUAL` card. The card's approval is left as is (un-approving would make the report fall back to an older card). A day holding another site's data cannot be typed over (one entry per day: that would silently take it from the other site's report); the editor lists those days (`days_at_other_sites`), locks their cells, and offers to move them. A note written in the report is the day entry's `comment` (the field the review screen edits), so it shows in both places and is exported in both reports; a note alone never creates a card.
- **Moving a day between sites** (`move_report_days`, `POST /<site_id>/reports/<type>/move-days`): the report's version of the review screen's per-day site choice. Only `attributed_site_id` changes (hours, status and comment stay; `source` becomes `MANUAL`), in either direction, for one cell or a range. It needs a saved report, bumps the revision of every site involved, and logs `REPORT_DAY_MOVED`.
- **Work cards beside the report** (cards pane and viewer tab) are loaded per employee across all sites, like the report's own card choice; a card filed under another site is labelled with it.
- **Legacy adjustments and notes** (`report_adjustments`, `report_notes`): edits saved by the first editor, which overlaid the data instead of changing it. A row with `migrated_at IS NULL` still overlays the report path; `flask --app run report-edits migrate` (dry run by default, `--apply` to write) or the first save of its site-month writes it into day entries and stamps it (a legacy note replaces the card's day comment). Each site-month is verified to show identical report values before and after. No new rows are created.
- The preview model (`report_model.py`) is read off the generated workbook, so preview and download cannot diverge.
- Days worked at another site show the generic `עבד באתר אחר` marker. `show_other_site_names=true` (editor preview, single-site summary export, all-sites export) names the site instead; it is off by default and the golden files pin the default.

## Payroll hub (מרכז שכר)
- The accountant's workspace (`/:businessCode/payroll-hub`), behind `PAYROLL_HUB_ENABLED=true` (off by default). Service: `backend/app/services/payroll_hub_service.py`; tables `payroll_releases`, `payroll_notes`, `payroll_messages`, `payroll_files`.
- **Release** = an admin freezes a site-month for payroll: both reports' XLSX bytes and preview models are stored on the release (summary built exactly like the download, default other-site marker). Releasing again adds a version; withdrawing hides it. `release-status` compares a fingerprint of the current report values to say whether data changed since. A release never changes attendance data. A missing salary template leaves `salary_error` instead of failing the release.
- **`ACCOUNTANT` role**: `token_required` refuses every blueprint except `auth` and `payroll_hub` (`ACCOUNTANT_BLUEPRINTS` in `auth_utils.py`). The accountant only sees released site-months (reports, work cards filed under the site minus REJECTED, notes); admins see every site. The frontend `Layout` keeps the accountant on the hub page.
- **Notes** are per site-month, optionally about one employee; admins write them from the hub or the report editor's "שכר" pane, the accountant can reply. Authors delete their own (admins any).
- **Sending** reports to the contractor (WhatsApp via the listener, email via Resend with several attachments) only from a release; every attempt is logged in `payroll_messages` (failures too).
- **Contractor replies** (WhatsApp only): a successful send adds the contractor's DM chat to the listener's listen list (work-card intake only reads chats linked in `whatsapp_group_configs`, so this never creates work cards). Opening a site (or the refresh button) reads that chat back (`sync_replies`, 5s listener timeout, never fails the page) and stores the contractor's messages as `direction='IN'` rows, deduped by the listener `messageId` (`external_id`) and filed under the latest send to that number before the reply (`reply_to_id`), so a contractor with several sites gets each answer under the right site-month. Email replies are not read.
- **Folder files** (`payroll_files`): Excel/PDF/docs (20MB, extension allow-list) in a month's own folder or a site's folder. The accountant sees site files only once the site-month is released; uploaders delete their own, admins any. Included in the ZIP downloads.
- Demo data: `scripts/seed_payroll_hub_demo.py` (accountant `payroll@example.com` / `password123`).

## Local DB access (env gotcha)
- The real `DATABASE_URL` lives in the **repo-root `.env`**. The Flask CLI auto-loads it, so `flask db upgrade` / `flask db current` etc. work as-is.
- **Raw `python3 …` scripts and `psql` do NOT load `.env`.** They fall back to the hardcoded default in `backend/app/__init__.py` (`postgresql://…@localhost:5432/automatehq`), whose local credentials are wrong.
- Symptom of the mistake: `FATAL: password authentication failed for user "postgres"`. This means **the env wasn't loaded** — it is *not* a real DB outage or a failed migration.
- For any direct (non-`flask`) DB command, load the env first: `set -a && . ./.env && set +a && <command>`.

## Testing
- Backend tests in `backend/tests/` — API CRUD, hours matrix, export, query efficiency
- Worker tests in `worker/tests/`
- Run backend tests: `pytest backend/tests/`
