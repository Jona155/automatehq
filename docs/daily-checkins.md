# Daily check-ins (WhatsApp, Beta)

Employees are asked on WhatsApp when they started and finished: once a working day after the shift, or twice (the start in the morning, the finish in the evening). The answers build a live view of the month, weeks before work cards arrive. This page explains what the feature does, how it works, how to debug it and where to make changes.

It does not replace work cards. Self-reported hours live in their own tables and do not reach the Summary or Salary reports yet.

## Contents

1. [What it does](#what-it-does)
2. [Switching it on](#switching-it-on)
3. [How a day flows](#how-a-day-flows)
4. [How a reply is read](#how-a-reply-is-read)
5. [Guardrails and cost](#guardrails-and-cost)
6. [Data model](#data-model)
7. [Code map](#code-map)
8. [Debugging](#debugging)
9. [Testing and the simulation](#testing-and-the-simulation)
10. [Where to make changes](#where-to-make-changes)
11. [Not built yet](#not-built-yet)
12. [Design decisions](#design-decisions)

## What it does

| For | What they get |
|---|---|
| Employee | One WhatsApp question per working day after the shift, or two (morning: when did you start; evening: when did you finish), in English or Sinhala. They answer in their own words ("7 to 4", "עבדתי בין 9-16", "sick"). They get the recorded times back and can correct them. |
| Admin | A settings page to roll the feature out per site, and a **Live hours** page: one site's month, employee rows by day columns, each cell coloured by how the employee's answer relates to the Summary report. Alerts for missing days, long days, high monthly totals (counting what the employee reported at every site) and employees who stopped answering. |
| Operator manager | The Live hours page, read only. |

Pages:

- Settings: `/:businessCode/settings/checkins` (admin only). Sidebar: "הגדרות דיווח", under the "דיווח יומי" category (בטא badge). The page opens with today's figures (`today`, `last_day`, `needs_review` in `GET /settings`).
- Live hours: `/:businessCode/live-hours`. Sidebar: "שעות בזמן אמת", in the same category, shown only when at least one site has check-ins on.

## Switching it on

There are three levels, and all three must allow a site before anything is sent.

| Level | Where | Values |
|---|---|---|
| Platform | `CHECKINS_ENABLED=true` in the environment | Off by default. When off the API returns 404 and the worker threads do not start. |
| Account | `checkin_settings.mode` | `OFF`, `SELECTED_SITES`, `ALL_SITES` |
| Site | `checkin_site_settings.enabled` | Selected mode: on only if true. All-sites mode: on unless false. |

Two more switches:

- **Dry run** (`checkin_settings.dry_run`, on by default): questions are planned and listed, nothing is sent.
- **Pause per employee** (`checkin_employee_state.paused_at`): set by an admin, or automatically after 5 unanswered days.

The "ללא אתר" site never takes check-ins.

### The day's schedule (account settings)

| Setting | Default | Meaning |
|---|---|---|
| `morning_enabled`, `morning_ask_time` | off, 07:00 | Two questions a day: the start at the morning time, the finish at `ask_time`. The morning time must be at least 2 hours before `ask_time`. |
| `reminder_minutes` | 0 (off) | A question nobody answered is asked once more after this long (10–180). |
| `sick_question` | off | Morning only, needs the reminder: when the reminder goes unanswered too, ask whether to report a sick day. |
| `language` | `en` | The language of everything sent to employees (`en`, `si`). |

A full two-question day for one employee who never answers is 5 messages: question, reminder, sick-day question, evening question, reminder. Raise `monthly_message_cap` to match (the settings page warns when it is too low).

### Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `CHECKINS_ENABLED` | off | The platform switch |
| `WA_LISTENER_URL`, `WA_LISTENER_API_KEY` | none | The WhatsApp listener used to send and to read replies |
| `OPENAI_API_KEY` | none | The model that reads replies |
| `CHECKIN_MODEL` | `gpt-4.1` | Model name |
| `CHECKIN_MODEL_TEMPERATURE` | `0` | `none` omits the parameter |
| `CHECKIN_MODEL_TIMEOUT_SECONDS` | `30` | Per call |
| `CHECKIN_MAX_READINGS_PER_DAY` | `2000` | Model calls per account per day |
| `CHECKIN_SEND_GAP_SECONDS` | `2-5` | Our own random pause after each send, on top of the listener's 3–8 seconds; `0` turns it off |
| `CHECKIN_TICK_SECONDS` | `60` | How often the worker plans and sends |
| `CHECKIN_POLL_SECONDS` | `15` | How often the worker reads replies |

## How a day flows

Two worker threads do everything (`worker/checkin_runner.py`, started from `worker/run.py`).

```
every 60s   plan  ->  send questions  ->  send follow-ups  ->  close unanswered
every 15s   read replies  ->  interpret  ->  record / ask again / hand to admin
```

### 1. Plan (`scheduler.plan_due`)

One `checkin_prompts` row per employee per date per question (`kind`: `DAY`, or `START` and `END` on a two-question day; unique), created from the question's ask time (Israel time) until 3 hours after it. The times are the account's, the same for every site. When the schedule is changed during a day, nobody already asked is asked again in the other form. An employee is skipped when:

- the weekday is not a working day, the month's `AbsenceMonthSettings.ignored_days` holds the date, or the employee's own ignored days do;
- they are paused, have no phone, or share a phone with another employee;
- the account reached its monthly message cap (dry-run prompts are not counted).

### 2. Send (`sender.send_due`)

A prompt is marked `SENT` and committed **before** the message goes out, so nothing is sent twice. What the listener answers decides the rest:

| Listener says | Prompt becomes |
|---|---|
| Sent | `SENT`, with `chat_id` and the WhatsApp message id |
| Not running, not connected, or too busy (connection refused, 503, 429) | Back to `PLANNED`; retried every 5 minutes inside the window |
| Number not on WhatsApp, or another refusal | `FAILED`, not retried that day |
| Timeout | Stays `SENT` (it may have gone out; asking twice is worse) |
| Window passed, site turned off, employee paused | `SKIPPED` with a reason |
| The day already holds what the question asks for (answered earlier, a day off, set by an admin) | `SKIPPED`, reason `REPORTED` |

The evening question asks only for the finish when the start is recorded, and for both times otherwise.

### 2b. Follow up (`sender.send_followups`)

Only for a question still `SENT`: nobody replied about hours ("good morning" does not count, a reply that could not be read does and gets its own follow-up question).

1. `reminder_minutes` after the question: one reminder.
2. Morning question only, with `sick_question` on: the same wait after the reminder, "would you like to report a sick day?". "Yes" records `SICK` and tells the employee to contact their field manager; "no" marks the day `NEEDS_REVIEW` and tells them the manager will be in touch; a time is recorded as the start.

A follow-up is counted on the prompt and committed before it goes out, so it is never sent twice (a timeout counts as sent; "not connected" undoes the count and retries). None is sent: more than 4 hours after the ask time; for the morning question once the evening one is due; in dry run or with the site off; past the monthly cap; to an employee who ignored 2 working days in a row; or while a reply from that chat is in the feed but not read yet (if the feed cannot be fetched, no follow-ups go out that tick).

### Pacing and the risk to the number

The listener is a linked WhatsApp device, not the Business API. WhatsApp publishes no safe limit for it; what gets such a number restricted is volume, bursts, identical messages at machine-regular intervals and recipients who block or report. What the code does about it: one send at a time, the listener's random 3–8 second gap plus our own random pause, 20 sends per tick, messages that carry the employee's name, at most 5 unasked messages per employee per day by construction, no follow-ups to people who ignore us, and a pause after 5 unanswered days. This lowers the risk and does not remove it; 200 employees on two questions is roughly 400–1,000 outgoing messages a day. The real fix is the Twilio channel.

### 3. Close (`sender.close_unanswered`)

A question unanswered for 36 hours becomes `NO_REPLY`. Five working days in a row pause the employee (`paused_reason='NO_REPLY'`); a day with two questions counts once, and not at all when one of them was answered.

### 4. Read replies (`inbox.poll`)

One feed for everyone: `GET /api/messages?scope=direct` on the listener (spec v0.2.0), read by cursor (`checkin_channel_state`). Each entry is stored once (`checkin_messages.provider_message_id`).

A reply is matched to a day like this:

1. An edit, delete or reaction goes to the question of the message it targets.
2. A reply that quotes one of our questions goes to that question's day.
3. Otherwise, the latest question sent to that chat in the 36 hours **before** the reply (on a two-question day, the later of the two). A reply quoting a reminder or the sick-day question goes to its question.
4. No such question: the entry is skipped.

| Event | What happens |
|---|---|
| Text message | Read by the model (next section) |
| Edit | Read again; replaces the day |
| Delete of the answer the day came from | The day is removed |
| Reaction | Logged only |
| Voice note, picture, sticker | "Please send text" |

## How a reply is read

The model decides what a reply means. Code only checks that the model's answer matches what the employee wrote. There is **no configured shift**: no usual hours and no night-shift setting.

### What the model gets (`interpreter.build_messages`)

The reply, the date asked about, the time the reply was sent, what the question asked for (both times, the start only, or the finish only with the recorded start), the employee's last recorded days, what is already recorded for that day, and up to 4 earlier messages about it. The question is always described to the model in English, whatever language it was sent in.

It returns a fixed structure (`ModelReading`): intent (`WORKED`, `SICK`, `VACATION`, `NOT_WORKED`, `NO`, `UNCLEAR`, `OTHER`), start, end, confidence and a one-line reason. `NO` means something only after the sick-day question.

### One time or two

| Question | Reply | Recorded |
|---|---|---|
| Start only | one time | the start; the day is partial until the finish arrives |
| Start only | two times, finish still ahead ("7 to 4" at 07:10) | the start only: the finish is a plan |
| Start only | two times, already finished | the whole day; the evening question is skipped |
| Finish only (start recorded) | one time | the finish, read against the recorded start |
| Both | one time | nothing; asked once more |
| Any | two times | the whole day |

A single time is checked like a pair (`time_parser.read_single`): it must be a time the reply allows, and when both its morning and evening reading are possible the model may choose only with confidence and an earlier day to go by.

### What code checks (`time_parser.py`, `interpreter.decide`)

`time_parser` lists every 24-hour reading the written numbers allow. The model's times must be one of them, also with the finish written first ("finish 5 start 8").

Neither the time the reply was sent nor the length of the day rejects a reading. They only order the readings, which is how "7 to 4" becomes 07:00–16:00:

1. a day of 1–16 hours that had finished when the reply was sent;
2. else one that had begun;
3. else one still to come;
4. a shorter or longer day only when the times allow nothing else ("05:00-23:00" is 18 hours; "7 to 4" is never 21).

### Outcomes (`checkin_messages.outcome`)

| Outcome | When | Employee gets |
|---|---|---|
| `RECORDED` | The model's reading passes the check | The recorded times, "reply to correct" |
| `ASKED_AGAIN` | Unclear, low confidence (under 0.75), no finish time, or two readings with no earlier days to go by | One follow-up question |
| `NEEDS_REVIEW` | Still unclear after the follow-up | "Your manager will check this day", once |
| `NOT_ABOUT_HOURS` | "ok thanks", small talk, instructions aimed at the model | Nothing; the text is not kept |
| `NOTED` | Could not be read but the day is already recorded, or a delete that changes nothing | Nothing; the text is not kept |
| `REMOVED` | The source answer was deleted | Nothing |
| `REACTION` | A reaction | Nothing |
| `AFTER_APPROVAL` | The day is already approved | Nothing |

Rules worth knowing:

- A recorded (`CONFIRMED`) day changes only when a message is read as a new report. A message that cannot be read never damages it. A day with only one of its two times is the exception: it keeps the time it has and goes to the admin.
- A reply that is not about hours leaves the question open, so its reminder still goes out.
- When code, reading the reply by itself, reaches the same times as the model, the day is recorded whatever the confidence.
- If the model cannot be reached, the feed stops at that entry and retries. After 3 failures the day goes to the admin.

## Guardrails and cost

| Guardrail | Limit | Past it |
|---|---|---|
| Who is read | Only chats we sent a question to, within 36 hours | Skipped |
| Reply length | 300 characters | Not sent to the model; asked once for a short answer |
| Context per reading | 4 earlier messages, 120 characters each | Cut |
| Model output | 300 tokens | The call fails; the day goes to the admin |
| Readings per question | 12 | Messages are not read |
| Readings per account per day | `CHECKIN_MAX_READINGS_PER_DAY` (2000) | Replies wait for the admin, unread; an error is logged |
| "Manager will check" message | Once per day per employee | No further replies |
| Monthly questions and follow-ups per account | `checkin_settings.monthly_message_cap` | Planning and follow-ups stop |

The model only fills a fixed structure. Code writes to the database and writes every message sent to employees, so a reply can at most change that employee's own day, with times that appear in their message.

A reading costs about 750 input and 50 output tokens on `gpt-4.1`. At 200 employees and 20 working days that is roughly 4,000–8,000 readings a month. Check the model's current price list before quoting a figure.

## Data model

All tables carry `business_id`. Models: `backend/app/models/checkins.py`. Migrations: `f2b3c4d5e6f7_add_checkins.py`, `g3c4d5e6f7a8_checkin_replies.py`, `i5e6f7a8b9c0_checkin_morning_question.py`.

| Table | One row per | Notes |
|---|---|---|
| `checkin_settings` | account | mode, dry run, ask time, morning question and its time, reminder minutes, sick-day question, language, working weekdays, alert thresholds, monthly cap, channel |
| `checkin_site_settings` | site | enabled (`ask_time` is no longer read) |
| `checkin_employee_state` | employee | paused, unanswered streak |
| `checkin_prompts` | employee per date per `kind` | status `PLANNED` / `SENT` / `ANSWERED` / `NO_REPLY` / `FAILED` / `SKIPPED`, `chat_id`, sent message id, `last_error`, `skip_reason`, follow-ups (`reminders_sent`, `reminded_at`, `sick_asked_at`, `followup_message_ids`) |
| `checkin_messages` | incoming entry | text, event type, outcome, the model's and the code's reading, token counts |
| `checkin_day_reports` | employee per day | from/to (one may be missing on a two-question day; hours are set when both are there), hours, status, state `CONFIRMED` / `NEEDS_REVIEW` / `APPROVED`, source message |
| `checkin_channel_state` | channel | the feed cursor |
| `checkin_card_conflicts` | (unused) | Reserved for approval into reports |

`checkin_day_reports` mirrors `work_card_day_entries` (month + day, from/to, total hours, status, comment) so the two can be compared directly.

## Code map

| Concern | File |
|---|---|
| Feature flag | `backend/app/services/checkins/__init__.py` |
| Settings and rollout | `backend/app/services/checkins/settings_service.py` |
| Planning | `backend/app/services/checkins/scheduler.py` |
| Sending questions and follow-ups, pacing, closing unanswered | `backend/app/services/checkins/sender.py` |
| Every text sent to employees, per language | `backend/app/services/checkins/texts.py` |
| The reply feed, matching, outcomes | `backend/app/services/checkins/inbox.py` |
| The model call, its instructions, the decision | `backend/app/services/checkins/interpreter.py` |
| Clock-time parsing and possible readings | `backend/app/services/checkins/time_parser.py` |
| Live hours grid, cell states, alerts, manual edits | `backend/app/services/checkins/live_view.py` |
| API (`/api/checkins`) | `backend/app/api/checkins.py` |
| Listener client | `backend/app/services/whatsapp_listener_client.py` |
| Worker threads | `worker/checkin_runner.py` |
| Settings page | `frontend/src/pages/CheckinSettingsPage.tsx` |
| Live hours page | `frontend/src/pages/LiveHoursPage.tsx` |
| API client and hook | `frontend/src/api/checkins.ts`, `frontend/src/hooks/useCheckins.ts` |

API routes, all under `/api/checkins`:

| Route | Who | Purpose |
|---|---|---|
| `GET /status` | any signed-in user | Whether to show the pages |
| `GET` / `PUT /settings` | admin | Account settings |
| `PUT /sites/<id>` | admin | Per-site switch and ask time |
| `GET /preview` | admin | Who would be asked today, and who is not reachable |
| `GET /replies` | admin | Latest replies and what each was read as |
| `POST /employees/<id>/pause`, `/resume` | admin | Pause one employee |
| `GET /live/sites` | admin, operator manager | Sites with check-ins on |
| `GET /live?site_id&month=YYYY-MM` | admin, operator manager | The month grid |
| `PUT /live/day` | admin | Set, correct or clear one day |

## Debugging

Every log line starts with `[Checkins]`, in the worker's output.

### Nothing was sent

Work down this list; each step names what to look at.

1. **Flag:** is `CHECKINS_ENABLED=true` in the environment of both the backend and the worker? Without it the pages are missing and the worker logs no `[Checkins] runner started`.
2. **Worker:** is it running, and was it restarted after the last code change? A worker started before a checkout keeps running the old code.
3. **Rollout:** mode is not `OFF`, the site is enabled, dry run is off.
4. **Ask time:** one time for every site, set on the settings page. A time stored on a site before this change is ignored. Questions are planned only from the ask time until 3 hours after it.
5. **The employee:** has a phone, does not share it, is not paused, and today is a working day for them. `GET /preview` lists who would be asked and who is not reachable.
6. **The prompt row:** look at today's `checkin_prompts` rows. `status`, `skip_reason` and `last_error` say what happened. There is one row per employee per date per question: a `FAILED` or `SKIPPED` row is final for that day, and changing the ask time does not create another. The same goes for dry run: a question planned while dry run was on is never sent, so switch dry run off before the ask time.

### No reminder went out

The question must still be `SENT` (any reply about hours ends the reminders), `reminder_minutes` must be set, and the wait is counted from `sent_at` of that employee's question, not from the ask time (200 questions take about half an hour to go out). Then the list in "2b. Follow up" above: the 4-hour window, the cap, the 2-day rule (`checkin_employee_state.unanswered_streak`), an unread reply. `last_error` starting with `reminder:` or `sick_question:` is a send that failed.
7. **The listener:** `WA_LISTENER_URL` set, the listener running and connected (`GET /api/status` on it).

### A reply was not recorded

1. **Did it reach the listener?** Its feed, `GET /api/messages?scope=direct`, should list the reply. If not, the problem is on the listener side.
2. **Same number:** a reply sent from the number the listener itself is linked to is the listener's own outgoing message and never enters the feed. Test from a different phone.
3. **Did we read it?** Look for the `checkin_messages` row. `outcome` says what was decided; `model_reading` holds the model's answer and `why`; `code_reading` holds what code found.
4. **No row at all:** the chat had no question sent in the 36 hours before the reply, or the prompt has no `chat_id`.
5. **`ASKED_AGAIN` on a clear reply:** read `model_reading.why`. "the times do not fit what was written" means the model returned times that are not in the reply; "low confidence" and "more than one reading" are the model or the missing history.
6. **The feed is stuck:** `[Checkins] model unavailable, will retry` means the model could not be reached; the cursor waits at that entry.

### A recorded day changed or disappeared

- A later message read as a new report replaces the day: check the newest `RECORDED` message for that prompt.
- The employee deleted the source answer: outcome `REMOVED`.
- An admin cleared it in the day dialog on the Live hours page. Manual edits set `updated_by_user_id` on the row, but a clear deletes the row and is **not logged** today.

### Local set-up notes

- Raw Python scripts do not load `.env`; use `load_dotenv('.env')` or `set -a && . ./.env && set +a`.
- The check-in tests run against the local database, scoped to their own account and their own channel cursor.

## Testing and the simulation

Unit tests, from the repo root:

```
PYTHONPATH=. venv/bin/pytest backend/tests/test_checkin_time_parser.py \
  backend/tests/test_checkin_scheduler.py backend/tests/test_checkin_inbox.py \
  backend/tests/test_checkin_live_view.py
```

The simulation runs about 35 scenarios (one and two questions a day, the sick-day question, Sinhala) through the real reader and the real model, with a stand-in for the listener so nothing reaches WhatsApp:

```
venv/bin/python scripts/simulate_checkins_demo.py            # build and run
venv/bin/python scripts/simulate_checkins_demo.py --remove   # delete the demo
```

It creates the site "הדגמה – דיווח יומי" with demo employees (no phone numbers, so they are never asked for real), prints pass or fail per scenario with what we would have answered, and leaves the data for the Live hours page. It refuses to run against a database that is not local, and each run costs a few cents of model use.

Run it after any change to `interpreter.py`, `time_parser.py` or `inbox.py`. Model behaviour is not covered by the unit tests, which use a scripted reader.

## Where to make changes

| To change | Look at |
|---|---|
| Any wording sent to employees, or a new language | `texts.py` (the settings page shows the result under "נוסח ההודעות") |
| What the model is told | `interpreter.SYSTEM_PROMPT`, `interpreter.build_messages` |
| When a reading is recorded or asked about | `interpreter.decide` |
| Which readings the written times allow | `time_parser.resolve` |
| How a reply is matched to a day | `inbox.handle_entry`, `inbox._find_prompt` |
| Limits (readings, length, retries, windows) | Constants at the top of `inbox.py`, `interpreter.py`, `sender.py`, `scheduler.py` |
| Who is asked and when | `scheduler.py` |
| A new setting | `models/checkins.py`, a migration, `settings_service.py`, `api/checkins.py`, `CheckinSettingsPage.tsx` |
| Cell states, alerts, the grid | `live_view.py`, `LiveHoursPage.tsx` |
| A new channel (Twilio) | Give it the two methods the code uses on the listener client, `send(chat_id, text)` and `fetch_direct(after, limit)`, and its own `checkin_channel_state` row |

Three things to keep when changing the reading:

- Never let code reject a reply the employee wrote clearly. Code may refuse times that are not in the reply; everything else is a preference between readings.
- Only a message read as a new report may change a recorded day.
- Do not store what is not about hours.

## Not built yet

- **Approval into the reports.** The plan: an admin approves a cell, an employee or a site; days are written through `report_adjustments_service._DayWriter` with `source='SELF_REPORTED'`; a later card that disagrees is flagged for the admin, never applied silently (`checkin_card_conflicts`).
- **Twilio channel.** The pilot runs on the WhatsApp listener.
- **A Salary layout** on the Live hours page; it compares with the Summary report only.
- **Retry of our own replies.** A confirmation or follow-up is lost if the listener is down at that moment.
- **An audit trail** for manual edits on the Live hours page.
- **An alert** when the daily reading limit is reached; it is only logged.

## Design decisions

- **The model reads, code checks.** Shifts vary by site and by day, so there is no configured shift. Reliability comes from the model plus a check that its times are in the reply, and from echoing the result to the employee.
- **Assume the employee knows what they worked.** An answer sent before the shift ends, a night shift reported before it starts and a very long day are all recorded as written.
- **Self-reported hours stay separate** until an admin approves them.
- **Asking twice is worse than not asking.** A send that timed out is treated as sent.
- **One follow-up at most.** After that a person decides.
- **A question is two things: when it is asked and what it asks for.** The morning and evening questions are two prompts filling one day report, so everything built on the day (the grid, the alerts, approval later) is unchanged.
- **Reminders go only to silence.** Whoever wrote anything about hours is in a conversation and gets answers, not reminders.
- **Other conversation is none of our business.** Messages that are not about hours are read once to rule out a correction, then forgotten.
