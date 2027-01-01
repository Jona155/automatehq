import { useEffect, useState, type ReactNode } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  getCheckinReplies,
  type CheckinReply,
  getCheckinSettings,
  setCheckinEmployeePaused,
  updateCheckinSettings,
  updateCheckinSite,
  type CheckinAction,
  type CheckinLanguage,
  type CheckinMode,
  type CheckinSettings,
  type CheckinSettingsPayload,
  type CheckinSite,
  type CheckinSiteUpdate,
} from '../api/checkins';

const MODES: { value: CheckinMode; label: string; sub: string }[] = [
  { value: 'OFF', label: 'כבוי', sub: 'לא נשלחות שאלות' },
  { value: 'SELECTED_SITES', label: 'אתרים נבחרים', sub: 'רק אתרים שהופעלו ברשימה' },
  { value: 'ALL_SITES', label: 'כל האתרים', sub: 'מלבד אתרים שכובו ברשימה' },
];

// Python weekday numbers (Monday=0 … Sunday=6), shown Sunday first.
const WEEKDAYS: { value: number; label: string }[] = [
  { value: 6, label: 'א' }, { value: 0, label: 'ב' }, { value: 1, label: 'ג' }, { value: 2, label: 'ד' },
  { value: 3, label: 'ה' }, { value: 4, label: 'ו' }, { value: 5, label: 'ש' },
];

const REASONS: Record<CheckinAction, string> = {
  ASK: 'יישאל',
  NO_PHONE: 'אין מספר טלפון תקין',
  SHARED_PHONE: 'מספר הטלפון משותף ליותר מעובד אחד',
  PAUSED: 'מושהה (לא ענה כמה ימים, או הושהה ידנית)',
  NOT_WORKING: 'יום שאינו יום עבודה לעובד',
  CAP: 'תקרת ההודעות החודשית הושגה',
};

const LANGUAGES: { value: CheckinLanguage; label: string }[] = [
  { value: 'en', label: 'אנגלית' },
  { value: 'si', label: 'סינהלית' },
];

const DEFAULT_REMINDER_MINUTES = 30;

// message_preview keys, in the words of the admin.
const PREVIEW_LABELS: Record<string, string> = {
  day: 'השאלה היומית',
  day_reminder: 'תזכורת',
  morning: 'שאלת הבוקר',
  morning_reminder: 'תזכורת בוקר',
  sick_question: 'אין תשובה גם לתזכורת',
  sick_yes: 'ענה "כן" ליום מחלה',
  sick_no: 'ענה "לא" ליום מחלה (עובר לבדיקת מנהל)',
  evening: 'שאלת הערב',
  evening_reminder: 'תזכורת ערב',
  evening_no_start: 'שאלת הערב למי שלא דיווח התחלה',
  recorded_start: 'אישור שעת התחלה',
  recorded: 'אישור יום מלא',
};

const input =
  'rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900 focus:border-primary focus:ring-1 focus:ring-primary/50 disabled:bg-slate-100';

const OUTCOMES: Record<string, { label: string; tone: string }> = {
  RECORDED: { label: 'נרשם', tone: 'bg-emerald-100 text-emerald-800' },
  ASKED_AGAIN: { label: 'נשאל שוב', tone: 'bg-amber-100 text-amber-800' },
  NEEDS_REVIEW: { label: 'דורש בדיקה', tone: 'bg-red-100 text-red-800' },
  NOT_ABOUT_HOURS: { label: 'לא על שעות', tone: 'bg-slate-100 text-slate-600' },
  AFTER_APPROVAL: { label: 'התקבל אחרי אישור', tone: 'bg-amber-100 text-amber-800' },
  REMOVED: { label: 'התשובה נמחקה', tone: 'bg-amber-100 text-amber-800' },
  REACTION: { label: 'תגובת אימוג׳י', tone: 'bg-slate-100 text-slate-600' },
  NOTED: { label: 'נרשם ביומן', tone: 'bg-slate-100 text-slate-600' },
};

const EVENT_LABELS: Record<string, string> = { delete: '(הודעה נמחקה)', edit: '(הודעה נערכה)' };

const DAY_STATUS_LABELS: Record<string, string> = { SICK: 'מחלה', VACATION: 'חופשה', NOT_WORKED: 'לא עבד' };

function recordedLabel(recorded: NonNullable<CheckinReply['recorded']>): string {
  if (recorded.from_time && recorded.to_time) {
    return `${recorded.from_time}–${recorded.to_time}${recorded.total_hours != null ? ` (${recorded.total_hours})` : ''}`;
  }
  return DAY_STATUS_LABELS[recorded.day_status ?? ''] ?? '';
}

function formatDay(iso: string): string {
  const [, month, day] = iso.split('-');
  return `${Number(day)}.${Number(month)}`;
}

const chip = 'inline-block whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold';

export default function CheckinSettingsPage() {
  const { businessCode } = useParams();
  const [data, setData] = useState<CheckinSettingsPayload | null>(null);
  const [draft, setDraft] = useState<CheckinSettings | null>(null);
  const [replies, setReplies] = useState<CheckinReply[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [siteQuery, setSiteQuery] = useState('');
  const [onlyOn, setOnlyOn] = useState(false);

  const apply = (next: CheckinSettingsPayload) => {
    setData(next);
    setDraft(next.settings);
  };

  const loadReplies = () =>
    getCheckinReplies()
      .then(setReplies)
      .catch((err) => setError(errorMessage(err) || 'טעינת התשובות נכשלה'));

  useEffect(() => {
    getCheckinSettings()
      .then(apply)
      .catch((err) => setError(errorMessage(err) || 'טעינת ההגדרות נכשלה'))
      .finally(() => setLoading(false));
    loadReplies();
  }, []);

  const run = async (action: () => Promise<CheckinSettingsPayload>, failure: string) => {
    setError(null);
    setSaved(false);
    try {
      apply(await action());
      return true;
    } catch (err) {
      setError(errorMessage(err) || failure);
      return false;
    }
  };

  const save = async () => {
    if (!draft) return;
    setSaving(true);
    if (await run(() => updateCheckinSettings(draft), 'שמירת ההגדרות נכשלה')) setSaved(true);
    setSaving(false);
  };

  const saveSite = (site: CheckinSite, update: CheckinSiteUpdate) =>
    run(() => updateCheckinSite(site.id, update), 'עדכון האתר נכשל');

  if (loading) {
    return (
      <div className="min-h-full bg-slate-50 flex items-center justify-center">
        <span className="material-symbols-outlined animate-spin text-slate-400 text-4xl">progress_activity</span>
      </div>
    );
  }

  if (!data || !draft) {
    return (
      <div className="min-h-full bg-slate-50 p-9 text-sm text-rose-700">{error || 'הדיווח היומי אינו זמין'}</div>
    );
  }

  const set = <K extends keyof CheckinSettings>(key: K, value: CheckinSettings[K]) => {
    setSaved(false);
    setDraft({ ...draft, [key]: value });
  };
  const dirty = JSON.stringify(draft) !== JSON.stringify(data.settings);
  const siteNames = new Map(data.sites.map((s) => [s.id, s.name]));
  const { usage, today, last_day: lastDay } = data;
  const usagePct = usage.cap > 0 ? Math.min(100, Math.round((usage.messages / usage.cap) * 100)) : 100;
  const sitesOn = data.sites.filter((s) => s.on).length;
  const query = siteQuery.trim().toLowerCase();
  const shownSites = data.sites.filter(
    (s) => (!onlyOn || s.on) && (!query || s.name.toLowerCase().includes(query)),
  );
  const off = data.settings.mode === 'OFF' || sitesOn === 0;
  const dryRun = data.settings.dry_run;

  // The saved state in a sentence, so nobody has to work it out from the controls.
  const state = off
    ? { label: 'כבוי', tone: 'bg-slate-100 text-slate-600', line: 'לא נשלחות שאלות. בחרו מצב הפעלה והפעילו לפחות אתר אחד.' }
    : dryRun
      ? {
          label: `הרצה יבשה · ${sitesOn} אתרים`,
          tone: 'bg-amber-100 text-amber-800',
          line: 'הרצה יבשה: המערכת רושמת את מי הייתה שואלת, ולא שולחת אף הודעה.',
        }
      : {
          label: `פעיל ב-${sitesOn} אתרים`,
          tone: 'bg-emerald-100 text-emerald-800',
          line: `${
            data.settings.morning_enabled
              ? `שתי שאלות ב-WhatsApp בכל יום עבודה: התחלה ב-${data.settings.morning_ask_time} וסיום ב-${data.settings.ask_time}.`
              : 'שאלה אחת ב-WhatsApp בסוף כל יום עבודה.'
          } ${
            !today.working_day
              ? 'היום אינו יום עבודה, ולא נשלחות שאלות.'
              : data.settings.morning_enabled
                ? ''
                : `היום השאלה יוצאת בשעה ${data.settings.ask_time}.`
          }`.trim(),
        };
  // Questions and follow-ups a full month of today's reachable employees could take.
  const monthlyNeed = today.to_ask * usage.per_employee_per_day * Math.max(1, data.settings.work_weekdays.length) * 4.5;
  const capTooLow = !off && !dryRun && monthlyNeed > usage.cap;
  const reminderOn = draft.reminder_minutes !== 0;   // an emptied field is still "on"

  return (
    <div className="min-h-full bg-slate-50">
      <div className="max-w-[1180px] mx-auto px-7 py-8 pb-20 space-y-4">
        <header className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="flex flex-wrap items-center gap-2.5">
              <h1 className="text-2xl font-bold text-slate-900">דיווח שעות יומי</h1>
              <span className={`${chip} bg-amber-100 text-amber-800`}>בטא</span>
              <span className={`${chip} ${state.tone}`}>{state.label}</span>
            </div>
            <p className="mt-1.5 text-sm text-slate-600">{state.line}</p>
          </div>
          <div className="flex items-center gap-3">
            {saved && !dirty && <span className="text-sm text-emerald-700">נשמר</span>}
            {dirty && <span className="text-sm text-slate-500">יש שינויים שלא נשמרו</span>}
            <button
              type="button"
              onClick={save}
              disabled={!dirty || saving}
              className="rounded-lg bg-primary px-5 py-2 text-sm font-semibold text-white disabled:opacity-40"
            >
              {saving ? 'שומר…' : 'שמירה'}
            </button>
          </div>
        </header>

        {error && (
          <div className="bg-rose-50 border border-rose-200 rounded-xl p-3.5 text-sm text-rose-700 flex items-center gap-2">
            <span className="material-symbols-outlined text-[18px]">error</span>
            <span className="flex-1">{error}</span>
          </div>
        )}

        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3.5">
          <Tile
            label="יישאלו היום"
            value={today.to_ask}
            sub={
              off
                ? 'הדיווח כבוי'
                : !today.working_day
                  ? 'היום אינו יום עבודה'
                  : `מתוך ${today.employees}${dryRun ? ' · הרצה יבשה' : ''}`
            }
          />
          <Tile
            label={lastDay ? `ענו ב-${formatDay(lastDay.date)}` : 'ענו ביום האחרון'}
            value={lastDay ? lastDay.answered : '—'}
            sub={lastDay ? `מתוך ${lastDay.asked} שנשאלו` : 'עדיין לא נשלחו שאלות'}
          />
          <Tile label="ממתינים לבדיקה" value={data.needs_review} sub="ימים החודש שלא נקראו בבטחה">
            {data.needs_review > 0 && (
              <Link to={`/${businessCode}/live-hours`} className="text-[13px] font-semibold text-primary hover:underline">
                לטיפול בשעות בזמן אמת
              </Link>
            )}
          </Tile>
          <Tile label="הודעות החודש" value={usage.messages.toLocaleString()} sub={`מתוך ${usage.cap.toLocaleString()}`}>
            <div className="mt-1 h-1.5 rounded-full bg-slate-200 overflow-hidden">
              <div className={`h-full ${usagePct >= 100 ? 'bg-rose-500' : 'bg-primary'}`} style={{ width: `${usagePct}%` }} />
            </div>
          </Tile>
        </div>

        {capTooLow && (
          <div className="bg-amber-50 border border-amber-200 rounded-xl p-3.5 text-sm text-amber-900 flex items-start gap-2">
            <span className="material-symbols-outlined text-[18px]">warning</span>
            <span className="flex-1">
              בהגדרות הנוכחיות עובד יכול לקבל עד {usage.per_employee_per_day} הודעות ביום, כ-
              {Math.round(monthlyNeed).toLocaleString()} הודעות בחודש לכל העובדים. התקרה החודשית היא{' '}
              {usage.cap.toLocaleString()}, ובהגעה אליה השליחה נעצרת. כדאי להגדיל את התקרה.
            </span>
          </div>
        )}

        <section className="bg-white rounded-xl border border-slate-200 p-5 flex flex-wrap gap-5">
          <div className="flex-[3_1_420px] min-w-0">
            <h2 className="text-base font-semibold text-slate-900 mb-2.5">את מי שואלים</h2>
            <div className="flex flex-wrap gap-2.5">
              {MODES.map((mode) => {
                const on = draft.mode === mode.value;
                return (
                  <button
                    key={mode.value}
                    type="button"
                    aria-pressed={on}
                    onClick={() => set('mode', mode.value)}
                    className={`flex-[1_1_150px] rounded-[10px] border px-3.5 py-2.5 text-start ${
                      on ? 'border-primary ring-1 ring-primary bg-primary/5' : 'border-slate-300 bg-white hover:bg-slate-50'
                    }`}
                  >
                    <span className={`block text-sm font-semibold ${on ? 'text-sky-800' : 'text-slate-900'}`}>{mode.label}</span>
                    <span className="block text-[12.5px] text-slate-500">{mode.sub}</span>
                  </button>
                );
              })}
            </div>
          </div>
          <div className="flex-[1_1_260px] min-w-0 flex items-start gap-3 lg:border-s lg:border-slate-200 lg:ps-5">
            <Switch on={draft.dry_run} label="הרצה יבשה" onChange={(v) => set('dry_run', v)} />
            <div>
              <div className="text-sm font-semibold text-slate-900">הרצה יבשה</div>
              <div className="text-[12.5px] leading-snug text-slate-500">
                כשהיא פועלת, המערכת רק רושמת את מי הייתה שואלת. לא נשלחת אף הודעה.
              </div>
            </div>
          </div>
        </section>

        <div className="flex flex-wrap items-start gap-4">
          <div className="flex-[2_1_560px] min-w-0 space-y-4">
            <Card title="אתרים" sub="שינוי באתר נשמר מיד.">
              {data.sites.length === 0 ? (
                <p className="text-sm text-slate-500">אין אתרים פעילים.</p>
              ) : (
                <>
                <div className="mb-3 flex flex-wrap items-center gap-2.5">
                  <div className="relative flex-[1_1_220px]">
                    <span className="material-symbols-outlined pointer-events-none absolute start-2.5 top-1/2 -translate-y-1/2 text-[18px] text-slate-400" aria-hidden>
                      search
                    </span>
                    <input
                      type="search"
                      value={siteQuery}
                      onChange={(e) => setSiteQuery(e.target.value)}
                      placeholder="חיפוש אתר"
                      aria-label="חיפוש אתר"
                      className={`${input} w-full ps-9`}
                    />
                  </div>
                  <button
                    type="button"
                    aria-pressed={onlyOn}
                    onClick={() => setOnlyOn(!onlyOn)}
                    className={`rounded-lg border px-3 py-1.5 text-[13px] font-semibold ${
                      onlyOn ? 'border-primary bg-primary/5 text-sky-800' : 'border-slate-300 bg-white text-slate-600 hover:bg-slate-50'
                    }`}
                  >
                    רק פעילים ({sitesOn})
                  </button>
                  <span className="text-[12.5px] text-slate-500">
                    {shownSites.length === data.sites.length
                      ? `${data.sites.length} אתרים`
                      : `${shownSites.length} מתוך ${data.sites.length} אתרים`}
                  </span>
                </div>
                {shownSites.length === 0 ? (
                  <p className="py-6 text-center text-sm text-slate-500">לא נמצאו אתרים מתאימים.</p>
                ) : (
                <div className="max-h-[380px] overflow-auto rounded-lg border border-slate-100">
                  <table className="w-full min-w-[480px] text-right text-sm">
                    <thead className="sticky top-0 z-10 bg-white shadow-[0_1px_0_0_#e2e8f0]">
                      <tr className="text-[12.5px] text-slate-500">
                        <th className="py-2 ps-3 font-medium">אתר</th>
                        <th className="py-2 font-medium">מצב</th>
                        <th className="py-2 font-medium">ניתן לשאול</th>
                        <th className="py-2 pe-3 font-medium">{lastDay ? `ענו ב-${formatDay(lastDay.date)}` : 'ענו'}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {shownSites.map((site) => (
                        <tr key={site.id} className="border-b border-slate-100 last:border-0">
                          <td className="py-2.5 ps-3 font-medium text-slate-900">{site.name}</td>
                          <td className="py-2.5">
                            <div className="flex items-center gap-2.5">
                              <Switch
                                on={site.on}
                                label={site.name}
                                disabled={data.settings.mode === 'OFF'}
                                onChange={(v) => saveSite(site, { enabled: v })}
                              />
                              <span className={`text-[13px] font-medium ${site.on ? 'text-emerald-700' : 'text-slate-500'}`}>
                                {site.on ? 'פעיל' : 'כבוי'}
                              </span>
                            </div>
                          </td>
                          <td className="py-2.5 text-slate-600" dir="ltr">
                            {site.on ? `${site.reachable} / ${site.employees}` : '—'}
                          </td>
                          <td className="py-2.5 pe-3 text-slate-600" dir="ltr">
                            {site.last_day ? `${site.last_day.answered} / ${site.last_day.asked}` : '—'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                )}
                </>
              )}
              {data.settings.mode === 'OFF' && (
                <p className="mt-2.5 text-[12.5px] text-slate-500">כדי להפעיל אתרים יש לבחור קודם מצב הפעלה ולשמור.</p>
              )}
            </Card>

            <Card
              title="תשובות אחרונות"
              sub="מה העובד כתב ומה נרשם בעקבות זה."
              action={
                <button type="button" onClick={loadReplies} className="text-[13px] font-semibold text-primary hover:underline">
                  רענון
                </button>
              }
            >
              {!replies || replies.length === 0 ? (
                <p className="text-sm text-slate-500">עדיין אין תשובות.</p>
              ) : (
                <div className="max-h-[420px] overflow-auto">
                  <table className="w-full min-w-[560px] text-right text-sm">
                    <thead>
                      <tr className="text-[12.5px] text-slate-500 border-b border-slate-200">
                        <th className="py-2 font-medium">עובד</th>
                        <th className="py-2 font-medium">יום</th>
                        <th className="py-2 font-medium">מה נכתב</th>
                        <th className="py-2 font-medium">מה נרשם</th>
                        <th className="py-2 font-medium">תוצאה</th>
                      </tr>
                    </thead>
                    <tbody>
                      {replies.map((reply) => {
                        const outcome = OUTCOMES[reply.outcome ?? ''] ?? { label: reply.outcome ?? '—', tone: 'bg-slate-100 text-slate-600' };
                        const recorded = reply.recorded && reply.outcome === 'RECORDED' ? recordedLabel(reply.recorded) : '';
                        return (
                          <tr key={reply.id} className="border-b border-slate-100 last:border-0 align-top">
                            <td className="py-2.5 pe-2 font-medium text-slate-900">{reply.full_name ?? '—'}</td>
                            <td className="py-2.5 pe-2 text-slate-500">{reply.work_date ? formatDay(reply.work_date) : '—'}</td>
                            <td className="py-2.5 pe-2 text-slate-600 break-words max-w-[260px]">
                              <div dir="auto">
                                {reply.text ?? EVENT_LABELS[reply.event_type] ?? (reply.media_type ? `(${reply.media_type})` : '—')}
                              </div>
                              {reply.why && reply.outcome !== 'RECORDED' && (
                                <div dir="auto" className="mt-0.5 text-xs text-slate-500">{reply.why}</div>
                              )}
                            </td>
                            <td className="py-2.5 pe-2 text-slate-900">{recorded ? <span dir="ltr">{recorded}</span> : '—'}</td>
                            <td className="py-2.5"><span className={`${chip} ${outcome.tone}`}>{outcome.label}</span></td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
          </div>

          <div className="flex-[1_1_300px] min-w-0 space-y-4">
            <Card
              title="דורש טיפול"
              sub={
                data.not_reachable.length === 0
                  ? 'כל העובדים באתרים הפעילים ניתנים לפנייה.'
                  : `${data.not_reachable.length} עובדים באתרים פעילים לא יישאלו.`
              }
            >
              {data.not_reachable.length > 0 && (
                <ul className="max-h-[320px] overflow-y-auto divide-y divide-slate-100 -mt-1">
                  {data.not_reachable.map((row) => (
                    <li key={row.employee_id} className="py-2 flex items-center justify-between gap-3">
                      <div className="min-w-0">
                        <div className="text-sm font-medium text-slate-900 truncate">{row.full_name}</div>
                        <div className="text-[12.5px] text-slate-500">
                          {siteNames.get(row.site_id) ?? ''} · {REASONS[row.action]}
                        </div>
                      </div>
                      {row.action === 'PAUSED' && (
                        <button
                          type="button"
                          className="shrink-0 rounded-lg border border-slate-300 bg-white px-3 py-1 text-[13px] font-semibold text-primary hover:bg-slate-50"
                          onClick={() => run(() => setCheckinEmployeePaused(row.employee_id, false), 'חידוש השליחה נכשל')}
                        >
                          חידוש
                        </button>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </Card>

            <Card title="מתי שואלים">
              <div className="flex gap-2">
                {[
                  { value: false, label: 'פעם ביום', sub: 'התחלה וסיום, בסוף היום' },
                  { value: true, label: 'פעמיים ביום', sub: 'התחלה בבוקר, סיום בערב' },
                ].map((option) => {
                  const on = draft.morning_enabled === option.value;
                  return (
                    <button
                      key={String(option.value)}
                      type="button"
                      aria-pressed={on}
                      onClick={() => setDraft({ ...draft, morning_enabled: option.value, sick_question: option.value && draft.sick_question })}
                      className={`flex-1 rounded-[10px] border px-3 py-2 text-start ${
                        on ? 'border-primary ring-1 ring-primary bg-primary/5' : 'border-slate-300 bg-white hover:bg-slate-50'
                      }`}
                    >
                      <span className={`block text-sm font-semibold ${on ? 'text-sky-800' : 'text-slate-900'}`}>{option.label}</span>
                      <span className="block text-[12.5px] text-slate-500">{option.sub}</span>
                    </button>
                  );
                })}
              </div>
              <div className="mt-2">
                {draft.morning_enabled && (
                  <Row label="שאלת הבוקר" hint="באיזו שעה התחלת לעבוד">
                    <input type="time" className={input} value={draft.morning_ask_time} onChange={(e) => set('morning_ask_time', e.target.value)} />
                  </Row>
                )}
                <Row
                  label={draft.morning_enabled ? 'שאלת הערב' : 'שעת השאלה'}
                  hint={draft.morning_enabled ? 'באיזו שעה סיימת לעבוד' : 'לכל האתרים, שעון ישראל'}
                >
                  <input type="time" className={input} value={draft.ask_time} onChange={(e) => set('ask_time', e.target.value)} />
                </Row>
              </div>
              <div className="mt-1.5 border-t border-slate-100 pt-2.5 space-y-2.5">
                <div className="flex items-start gap-3">
                  <Switch
                    on={reminderOn}
                    label="תזכורת"
                    onChange={(v) =>
                      setDraft({ ...draft, reminder_minutes: v ? DEFAULT_REMINDER_MINUTES : 0, sick_question: v && draft.sick_question })
                    }
                  />
                  <div className="flex-1">
                    <div className="text-sm font-medium text-slate-900">תזכורת למי שלא ענה</div>
                    <div className="text-[12.5px] leading-snug text-slate-500">תזכורת אחת לכל שאלה, רק אם לא התקבלה תשובה.</div>
                  </div>
                  {reminderOn && (
                    <label className="flex items-center gap-1.5 text-[12.5px] text-slate-500">
                      אחרי
                      <NumberInput value={draft.reminder_minutes} min={10} max={180} step={5} onChange={(v) => set('reminder_minutes', v)} narrow />
                      דק׳
                    </label>
                  )}
                </div>
                {draft.morning_enabled && reminderOn && (
                  <div className="flex items-start gap-3">
                    <Switch on={draft.sick_question} label="שאלת יום מחלה" onChange={(v) => set('sick_question', v)} />
                    <div>
                      <div className="text-sm font-medium text-slate-900">שאלת יום מחלה</div>
                      <div className="text-[12.5px] leading-snug text-slate-500">
                        אם אין תשובה גם לתזכורת הבוקר, העובד נשאל אם לדווח יום מחלה. "כן" נרשם כמחלה והעובד מופנה למנהל השטח;
                        "לא" עובר לבדיקת מנהל.
                      </div>
                    </div>
                  </div>
                )}
              </div>
              <div className="mt-2 text-sm font-medium text-slate-900 mb-2">ימי עבודה</div>
              <div className="flex flex-wrap gap-1.5">
                {WEEKDAYS.map((day) => {
                  const on = draft.work_weekdays.includes(day.value);
                  return (
                    <button
                      key={day.value}
                      type="button"
                      aria-pressed={on}
                      onClick={() =>
                        set('work_weekdays', on ? draft.work_weekdays.filter((d) => d !== day.value) : [...draft.work_weekdays, day.value].sort())
                      }
                      className={`size-9 rounded-lg text-sm font-semibold border ${
                        on ? 'bg-primary text-white border-primary' : 'bg-white text-slate-500 border-slate-300'
                      }`}
                    >
                      {day.label}
                    </button>
                  );
                })}
              </div>
              <p className="mt-2 text-[12.5px] text-slate-500">חגים שסומנו בדוח ההיעדרויות מדולגים.</p>
            </Card>

            <Card title="נוסח ההודעות" sub="מה העובדים מקבלים, לפי ההגדרות השמורות.">
              <Row label="שפת ההודעות">
                <select
                  className={input}
                  value={draft.language}
                  onChange={(e) => set('language', e.target.value as CheckinLanguage)}
                >
                  {LANGUAGES.map((language) => (
                    <option key={language.value} value={language.value}>{language.label}</option>
                  ))}
                </select>
              </Row>
              {dirty && <p className="text-[12.5px] text-slate-500">הנוסח יתעדכן אחרי שמירה.</p>}
              <ul className="mt-2 max-h-[360px] overflow-y-auto space-y-2.5">
                {data.message_preview.map((message) => (
                  <li key={message.key}>
                    <div className="text-[12.5px] font-medium text-slate-500">{PREVIEW_LABELS[message.key] ?? message.key}</div>
                    <div dir="auto" className="mt-0.5 whitespace-pre-line rounded-lg bg-slate-50 px-3 py-2 text-[13px] leading-snug text-slate-800">
                      {message.text}
                    </div>
                  </li>
                ))}
              </ul>
            </Card>

            <Card title="התראות ותקרה">
              <Row label="ימי חוסר בחודש" hint="התראה מהמספר הזה">
                <NumberInput value={draft.missing_days_threshold} min={1} max={31} onChange={(v) => set('missing_days_threshold', v)} />
              </Row>
              <Row label="שעות ביום" hint="התראה מעל">
                <NumberInput value={draft.daily_hours_threshold} min={1} max={24} step={0.5} onChange={(v) => set('daily_hours_threshold', v)} />
              </Row>
              <Row label="שעות בחודש" hint="התראה מעל">
                <NumberInput value={draft.monthly_hours_threshold} min={1} max={744} onChange={(v) => set('monthly_hours_threshold', v)} />
              </Row>
              <div className="mt-1.5 border-t border-slate-100 pt-1.5">
                <Row label="תקרת הודעות חודשית" hint="בהגעה לתקרה השליחה נעצרת">
                  <NumberInput value={draft.monthly_message_cap} min={0} max={1000000} onChange={(v) => set('monthly_message_cap', v)} />
                </Row>
              </div>
            </Card>
          </div>
        </div>
      </div>
    </div>
  );
}

function Tile({ label, value, sub, children }: { label: string; value: ReactNode; sub: string; children?: ReactNode }) {
  return (
    <div className="bg-white rounded-xl border border-slate-200 px-4 py-3.5">
      <div className="text-[13px] font-medium text-slate-600">{label}</div>
      <div className="mt-0.5 flex flex-wrap items-baseline gap-x-2">
        <span className="text-3xl font-bold leading-tight text-slate-900">{value}</span>
        <span className="text-[13px] text-slate-500">{sub}</span>
      </div>
      {children}
    </div>
  );
}

function Switch({ on, label, disabled, onChange }: { on: boolean; label: string; disabled?: boolean; onChange: (on: boolean) => void }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!on)}
      className={`shrink-0 flex h-6 w-10 items-center rounded-full p-[3px] transition-colors disabled:opacity-50 ${
        on ? 'bg-primary justify-end' : 'bg-slate-300 justify-start'
      }`}
    >
      <span className="block size-[18px] rounded-full bg-white shadow-sm" />
    </button>
  );
}

function Card({ title, sub, action, children }: { title: string; sub?: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="bg-white rounded-xl border border-slate-200 p-5">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-slate-900">{title}</h2>
          {sub && <p className="text-[13px] text-slate-500 mt-0.5">{sub}</p>}
        </div>
        {action}
      </div>
      <div className="mt-3">{children}</div>
    </section>
  );
}

function Row({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="flex items-center justify-between gap-3 py-2">
      <span>
        <span className="block text-sm font-medium text-slate-900">{label}</span>
        {hint && <span className="block text-[12.5px] text-slate-500">{hint}</span>}
      </span>
      {children}
    </label>
  );
}

function NumberInput({ value, min, max, step, narrow, onChange }: { value: number; min: number; max: number; step?: number; narrow?: boolean; onChange: (value: number) => void }) {
  return (
    <input
      type="number"
      dir="ltr"
      className={`${input} ${narrow ? 'w-[72px]' : 'w-28'}`}
      value={Number.isFinite(value) ? value : ''}
      min={min}
      max={max}
      step={step ?? 1}
      onChange={(e) => onChange(e.target.value === '' ? NaN : Number(e.target.value))}
    />
  );
}

function errorMessage(err: unknown): string | null {
  const axiosErr = err as { response?: { data?: { message?: string; error?: string } }; message?: string };
  return axiosErr?.response?.data?.message || axiosErr?.response?.data?.error || axiosErr?.message || null;
}
