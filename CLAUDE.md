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
| `/api/drive` | `api/drive.py` | Drive: browse work cards, live reports and files by site or employee (field managers: own sites, no reports) |
| `/api/checkins` | `api/checkins.py` | Daily WhatsApp check-ins: status, settings, per-site switches, preview (admin only) |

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
- **Who may open the reports screen** (`site_reports.REPORT_VIEW_ROLES` / `REPORT_EDIT_ROLES`): `ADMIN` reads and writes; `OPERATOR_MANAGER` reads only — the preview loads and one site's XLSX downloads (`/<site_id>/summary/export`, `/<site_id>/salary-template/export`), while save, move-days, approve-employee, the all-sites batches and the email/WhatsApp sends return 403. The GET sends `can_edit`, and the editor drops every editing control when it is false (no save/undo/redo, no cell popover, grid `readOnly`, no card approve/exemption actions). The routes `/:businessCode/reports`, `/:businessCode/sites/:siteId/reports` and `.../reports/cards` sit behind `AdminRoute allowRoles={['OPERATOR_MANAGER']}`, so every other role is redirected to the dashboard instead of reaching a shell that only 403s. The Drive follows the same split (`drive.NO_REPORT_ROLES` is field managers only).
- **Moving a day between sites** (`move_report_days`, `POST /<site_id>/reports/<type>/move-days`): the report's version of the review screen's per-day site choice. Only `attributed_site_id` changes (hours, status and comment stay; `source` becomes `MANUAL`), in either direction, for one cell or a range. It needs a saved report, bumps the revision of every site involved, and logs `REPORT_DAY_MOVED`.
- **Work cards beside the report** (cards pane and viewer tab) are loaded per employee across all sites, like the report's own card choice; a card filed under another site is labelled with it.
- **Legacy adjustments and notes** (`report_adjustments`, `report_notes`): edits saved by the first editor, which overlaid the data instead of changing it. A row with `migrated_at IS NULL` still overlays the report path; `flask --app run report-edits migrate` (dry run by default, `--apply` to write) or the first save of its site-month writes it into day entries and stamps it (a legacy note replaces the card's day comment). Each site-month is verified to show identical report values before and after. No new rows are created.
- **Inactive employees in the Salary report:** the editor and the Drive load it with `include_inactive=True` (`REPORT_LOAD_OPTIONS`), but `load_salary_matrix_for_sites` lists a deactivated employee only when they have a reported day that month — a stale record (e.g. the old passport of a renewed one) gets no empty row. The site-page and all-sites download buttons ask for active employees only.
- The preview model (`report_model.py`) is read off the generated workbook, so preview and download cannot diverge.
- **Salary report: one row per employee, at one site** (`load_salary_matrix_for_sites`; `load_report_site_data` picks the loader by report type). The Summary report splits an employee's days between the sites they worked at; the Salary report lists every employee once across all sites, with the whole month in that row. The site is the employee's current site (`Employee.site_id`, as of the moment the report is produced); when that is `ללא אתר` (`WITHOUT_SITE_NAME`), it is the site of the latest day reported for them that month at a real site, and with no such day they stay under `ללא אתר`. The all-sites Salary export keeps an inactive site's sheet when it holds reported days. In the editor the Salary view locks no day and offers no move: a day worked at another site is edited in place and stays at that site (`_DayWriter(keep_day_site=True)`, bumping that site's revision). Legacy adjustments and notes follow the employee into their Salary row.
- **Hours across sites** (`services/sites/multi_site_hours.py::load_multi_site_hours`): for an employee whose month is split between sites, their hours per site and in all, read off the card the reports use (so each site's figure is that site's Summary total and the sum is the Salary row). Sent as `multi_site_hours` by the report editor GET, the site matrix (`/api/sites/<id>/matrix`), the work card monthly breakdown and the live hours rows, and shown by one component, `MultiSiteHoursChip` ("בכל האתרים N", click for the hours per site), always next to the site's own figure, never instead of it. Analytics computes the same figures itself (`utilization_service`). No XLSX export shows it.
- Days worked at another site show the generic `עבד באתר אחר` marker. `show_other_site_names=true` (editor preview, single-site summary export, all-sites export) names the site instead; it is off by default and the golden files pin the default.

## Drive
- The organization's drive at `/:businessCode/drive` ("Drive" in the sidebar), behind `DRIVE_ENABLED=true` (off by default). API `api/drive.py` (`/api/drive`), logic `services/drive_service.py`, table `drive_files` (the only stored data: files people add).
- Everything else is **live**: browse **by site** (site › months › the site's Summary/Salary reports built on download exactly like the existing exports, work cards by employee, files) or **by employee** (employee › months › their work cards and files from every site). A month is listed only if it has a visible work card (has a file, not `REJECTED`/`SPLITTING`) or a drive file; whoever may edit can open any other month of a site or an employee ("הוספת חודש"), and it stays listed once a file is added. Inactive sites are listed only if they hold material; every active employee is listed, inactive ones only if they have a visible card or a file (search by name/passport, first 200).
- Files: Excel/PDF/docs (20MB, extension allow-list) in a site's month folder, or tagged to an employee as well (`drive_files.employee_id`; always with a site, by default the employee's current one) and then shown in both views. A file marked `kind='WORK_CARD'` is **only stored**: it never enters `work_cards`, extraction, review or the reports, and the UI says so. Uploaders delete their own, admins any. ZIPs per site-month and per employee-month.
- **Who sees what** (`drive_service.Scope`, built per request in `api/drive.py::_scope`): `ADMIN` and `ACCOUNTANT` see every site with reports; `FIELD_MANAGER` sees only sites where `Site.field_manager_id` is them — the employees who are there now or have material there, and the cards and files of those sites — and **no reports** (403). `OPERATOR_MANAGER` is **view-only** (`Scope.can_edit=False`): every site, browse and download reports, cards, files and ZIPs — reports because they may read them on the reports screen too (`site_reports.REPORT_VIEW_ROLES`) — while uploads/deletes return 403; the UI hides them via `/status` → `can_edit`. Other roles have no access. `token_required` refuses every blueprint except `auth` and `drive` for `ACCOUNTANT` (`ACCOUNTANT_BLUEPRINTS`); the frontend `Layout` keeps the accountant on the drive page.
- Demo data: `scripts/seed_drive_demo.py` (accountant `payroll@example.com` / `password123`, generated SVG card images for demo cards, sample files). Field manager to test with: `absdemo-fm@example.com` / `password123` (manages "הדגמה – אתר צפון").

## Daily check-ins (WhatsApp, Beta)
- Full guide (flow, how replies are read, debugging checklists, where to change what): `docs/daily-checkins.md`.
- Employees are asked on WhatsApp when they started and finished: once a working day after the shift, or (account setting `morning_enabled`) twice, the start in the morning and the finish in the evening. The answers build a live view of the month before work cards arrive. Behind `CHECKINS_ENABLED=true` (off by default). Plan and decisions: self-reported hours live in their own tables and reach the reports only when an admin approves them; a later card that disagrees is flagged for the admin, never silently applied.
- **Built so far:** tables (`models/checkins.py`, two migrations), settings and per-site rollout (`services/checkins/settings_service.py`), the planner (`scheduler.py`), sending (`sender.py`), reading replies (`inbox.py` + `interpreter.py` + `time_parser.py`), API `api/checkins.py`, settings page `/:businessCode/settings/checkins` (admin; includes a "latest replies" list), two worker threads in `worker/checkin_runner.py` (plan + send every 60s; read replies every 15s). **Not built:** approval into reports, Twilio.
- **Two questions a day, reminders, sick-day question, language** (`checkin_settings.morning_enabled` / `morning_ask_time` / `reminder_minutes` / `sick_question` / `language`, all off or English by default; `settings_service.slots`): a prompt has a `kind` (`DAY`, `START`, `END`; unique per employee, date and kind). Each answer fills its half of the same `checkin_day_reports` row (a day with one time is `PARTIAL` on the Live hours page); a reply with both times fills both, except a morning "7 to 4" whose finish is still ahead (start only). The evening question asks only for the finish when the start is known, for both otherwise, and is skipped (`REPORTED`) when the day is complete or a day off. A question still `SENT` (no reply about hours; "good morning" does not count) gets one reminder after `reminder_minutes`, and the morning one then one sick-day question (`sender.send_followups`): "yes" records `SICK` and tells the employee to contact the field manager, "no" is `NEEDS_REVIEW`. Follow-ups are counted on the prompt before sending (never twice), count toward the monthly cap, stop 4 hours after the ask time, are not sent to an employee whose reply is still unread in the feed or who ignored 2 whole days, and never follow a dry-run prompt. Every text sent to employees lives in `services/checkins/texts.py` (English and Sinhala; the settings page shows the exact messages). The no-reply streak counts days, not questions.
- **Sending:** prompts that are not dry-run go over the WhatsApp listener, one at a time (the listener paces them 3–8s apart, and the sender adds its own random pause, `CHECKIN_SEND_GAP_SECONDS`, default `2-5`). Marked `SENT` before the send so nothing goes twice; 503/429 or a listener that is not running (connection refused) → back to `PLANNED`, retried every 5 minutes (`sender.RETRY_AFTER`) until 3 hours after the ask time; 404 or another refusal → `FAILED`; a timeout stays `SENT` and is never retried. `chat_id` and the sent message id are kept on the prompt. A question unanswered for 36 hours becomes `NO_REPLY`; 5 in a row pause the employee.
- **Replies:** one feed for everyone (`GET /api/messages?scope=direct`, listener spec v0.2.0), read by cursor (`checkin_channel_state`), each entry stored once (`checkin_messages.provider_message_id`). A reply is matched to the latest open prompt of its chat (36h). Outcomes: recorded in `checkin_day_reports` (`CONFIRMED`) and echoed back; one follow-up question; then `NEEDS_REVIEW`. A later message or an `edit` replaces the day, a `delete` of the source answer removes it, `reaction`s are only logged, a voice note or picture gets "please send text". An `APPROVED` day is never changed. A recorded (`CONFIRMED`) day changes only when a message is read as a new report: one that cannot be read, or arrives past the reading limit (12 per question), is marked `NOTED` and leaves the day as it is. A message that is not about hours (`NOT_ABOUT_HOURS`, `NOTED`) is not kept: its text and the model's reasoning are blanked, and it is not listed in "latest replies". If the model is unreachable the feed stops at that entry and retries (3 times, then `NEEDS_REVIEW`).
- **Live hours page** (`/:businessCode/live-hours`, "שעות בזמן אמת" under the sidebar's "דיווח יומי" category (בטא badge) when `/status` → `can_view`; `services/checkins/live_view.py`, `GET /api/checkins/live/sites`, `GET /live?site_id&month=YYYY-MM`, `PUT /live/day`): one site's month, employee rows × days, each cell the self-reported value coloured by how it relates to what the **Summary report** shows for that day at that site (read with `load_report_site_data`). States: `SELF`, `MATCH` (within half an hour), `DIFFERENT`, `REPORT_ONLY`, `NO_ANSWER`, `WAITING`, `NEEDS_REVIEW`, `NOT_SENT`, `OTHER_SITE`, `APPROVED`. Only sites with check-ins on are listed; any other site is 403. `ADMIN` may set, correct or clear a day by hand (this is how a `NEEDS_REVIEW` day is settled; sets `updated_by_user_id`); `OPERATOR_MANAGER` reads only (`can_edit`), as on the reports. Alerts use the settings' thresholds (missing days = unanswered or "did not work"; long day; monthly total, which counts what the employee reported at every site; paused for not answering). A multi-site employee's row carries `multi_site_hours`. Nothing here writes to work cards or reports. There is no Salary layout yet.
- **Guardrails on reading** (`interpreter.py`, `inbox.py`): a reply over 300 characters is never sent to the model (the employee is asked once for a short answer); the context is bounded (4 earlier messages of 120 characters, 300 output tokens); 12 readings per question; `CHECKIN_MAX_READINGS_PER_DAY` per account (default 2000), past which replies wait for an admin unread; "your manager will check" is said once per day however many messages follow. The model only fills a fixed structure and code writes every message sent to employees, so a reply can at most change that employee's own day.
- The check-in tests run against the local database: they plan, send and read only for their own account (`business_id=`) and their own channel cursor.
- **Rollout:** account mode `OFF` / `SELECTED_SITES` / `ALL_SITES` (`checkin_settings.mode`) plus `checkin_site_settings.enabled` (selected mode: on only if true; all-sites mode: on unless false). `dry_run` (on by default) plans without sending. The "ללא אתר" site never takes check-ins.
- **Planner:** one `checkin_prompts` row per employee per date per question kind (unique), created from the question's ask time (Israel time; one time for every site, `checkin_site_settings.ask_time` is no longer read) until 3 hours after it. Skips non-working weekdays, the month's `AbsenceMonthSettings.ignored_days`, the employee's own ignored days, paused employees, no/shared phone, and the monthly message cap (dry-run prompts are not counted).
- **Reading replies:** the model decides what a reply means, with the employee's own recent days as context — there is **no configured shift** (no usual start/end, no night-shift switch; shifts vary by site and by day). Code (`time_parser.py`) only checks the model: it lists the readings the written times allow and a day is recorded only when the model's reading is one of them (`allows`). The moment the reply was sent never rules a reading out — the employee is assumed to know what they worked, and may answer before the shift ends or starts ("9-16" sent at 15:43 is 09:00–16:00). It only says which reading code itself would pick when several are possible (a day of 1–16 hours finished by then, else begun by then, else still to come; a shorter or longer day only when the times allow nothing else, so "05:00-23:00" is recorded as 18 hours while "7 to 4" is never 21); the model may choose another one when the employee's earlier days support it. The employee gets the recorded times echoed back and can correct them. `checkin_day_reports` mirrors `work_card_day_entries` (month + day, from/to, total hours, status, comment) so the two can be compared directly.

## Local DB access (env gotcha)
- The real `DATABASE_URL` lives in the **repo-root `.env`**. The Flask CLI auto-loads it, so `flask db upgrade` / `flask db current` etc. work as-is.
- **Raw `python3 …` scripts and `psql` do NOT load `.env`.** They fall back to the hardcoded default in `backend/app/__init__.py` (`postgresql://…@localhost:5432/automatehq`), whose local credentials are wrong.
- Symptom of the mistake: `FATAL: password authentication failed for user "postgres"`. This means **the env wasn't loaded** — it is *not* a real DB outage or a failed migration.
- For any direct (non-`flask`) DB command, load the env first: `set -a && . ./.env && set +a && <command>`.

## Testing
- Backend tests in `backend/tests/` — API CRUD, hours matrix, export, query efficiency
- Worker tests in `worker/tests/`
- Run backend tests: `pytest backend/tests/`
