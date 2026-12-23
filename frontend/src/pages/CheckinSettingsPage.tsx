import { useEffect, useState, type ReactNode } from 'react';
import {
  getCheckinPreview,
  getCheckinReplies,
  type CheckinReply,
  getCheckinSettings,
  setCheckinEmployeePaused,
  updateCheckinSettings,
  updateCheckinSite,
  type CheckinAction,
  type CheckinMode,
  type CheckinPreview,
  type CheckinSettings,
  type CheckinSettingsPayload,
  type CheckinSite,
  type CheckinSiteUpdate,
} from '../api/checkins';

const MODES: { value: CheckinMode; label: string; sub: string }[] = [
  { value: 'OFF', label: 'כבוי', sub: 'לא נשלחות שאלות לאף עובד.' },
  { value: 'SELECTED_SITES', label: 'אתרים נבחרים', sub: 'רק אתרים שהופעלו ברשימה למטה.' },
  { value: 'ALL_SITES', label: 'כל האתרים', sub: 'כל האתרים הפעילים, מלבד אתרים שכובו ברשימה.' },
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
  PAUSED: 'מושהה',
  NOT_WORKING: 'יום שאינו יום עבודה לעובד',
  CAP: 'תקרת ההודעות החודשית הושגה',
};

const input =
  'rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900 focus:border-primary focus:ring-1 focus:ring-primary/50 disabled:bg-slate-100';

const OUTCOMES: Record<string, { label: string; tone: string }> = {
  RECORDED: { label: 'נרשם', tone: 'text-emerald-700' },
  ASKED_AGAIN: { label: 'נשאל שוב', tone: 'text-amber-700' },
  NEEDS_REVIEW: { label: 'דורש בדיקה', tone: 'text-red-700' },
  NOT_ABOUT_HOURS: { label: 'לא על שעות', tone: 'text-slate-500' },
  AFTER_APPROVAL: { label: 'התקבל אחרי אישור', tone: 'text-amber-700' },
  REMOVED: { label: 'התשובה נמחקה, היום הוסר', tone: 'text-amber-700' },
  REACTION: { label: 'תגובת אימוג׳י', tone: 'text-slate-500' },
  NOTED: { label: 'נרשם ביומן', tone: 'text-slate-500' },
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

function promptLabel(prompt: { status: string; dry_run: boolean; skip_reason: string | null }): string {
  if (prompt.status === 'PLANNED') return prompt.dry_run ? 'תוכנן (הרצה יבשה)' : 'ממתין לשליחה';
  if (prompt.status === 'SENT') return 'נשלח';
  if (prompt.status === 'ANSWERED') return 'נענה';
  if (prompt.status === 'NO_REPLY') return 'לא נענה';
  if (prompt.status === 'FAILED') return 'השליחה נכשלה';
  if (prompt.skip_reason === 'LATE') return 'לא נשלח: חלון השליחה עבר';
  if (prompt.skip_reason === 'TURNED_OFF') return 'לא נשלח: הדיווח כובה';
  return 'לא נשלח';
}

export default function CheckinSettingsPage() {
  const [data, setData] = useState<CheckinSettingsPayload | null>(null);
  const [draft, setDraft] = useState<CheckinSettings | null>(null);
  const [preview, setPreview] = useState<CheckinPreview | null>(null);
  const [replies, setReplies] = useState<CheckinReply[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  const apply = (next: CheckinSettingsPayload) => {
    setData(next);
    setDraft(next.settings);
    setPreview(null);
  };

  useEffect(() => {
    getCheckinSettings()
      .then(apply)
      .catch((err) => setError(errorMessage(err) || 'טעינת ההגדרות נכשלה'))
      .finally(() => setLoading(false));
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

  const loadReplies = () =>
    getCheckinReplies()
      .then(setReplies)
      .catch((err) => setError(errorMessage(err) || 'טעינת התשובות נכשלה'));

  useEffect(() => {
    loadReplies();
  }, []);

  const loadPreview = async () => {
    setError(null);
    try {
      setPreview(await getCheckinPreview());
    } catch (err) {
      setError(errorMessage(err) || 'טעינת התצוגה המקדימה נכשלה');
    }
  };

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
  const usagePct = data.usage.cap > 0 ? Math.min(100, Math.round((data.usage.messages / data.usage.cap) * 100)) : 100;

  return (
    <div className="min-h-full bg-slate-50">
      <div className="max-w-[860px] mx-auto px-7 py-9 pb-20 space-y-4">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-2xl font-bold text-slate-900">דיווח שעות יומי ב-WhatsApp</h1>
            <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-semibold text-amber-700">Beta</span>
          </div>
          <p className="mt-1 text-sm text-slate-500">
            פעם ביום, בסוף המשמרת, כל עובד נשאל ב-WhatsApp מתי התחיל ומתי סיים. התשובות בונות תמונה שוטפת של החודש,
            ואינן מחליפות את כרטיסי העבודה.
          </p>
        </div>

        {error && (
          <div className="bg-rose-50 border border-rose-200 rounded-xl p-3.5 text-sm text-rose-700 flex items-center gap-2">
            <span className="material-symbols-outlined text-[18px]">error</span>
            <span className="flex-1">{error}</span>
          </div>
        )}

        <Card title="הפעלה">
          <div className="space-y-2">
            {MODES.map((mode) => (
              <label key={mode.value} className="flex items-start gap-3 cursor-pointer">
                <input
                  type="radio"
                  name="mode"
                  className="mt-1"
                  checked={draft.mode === mode.value}
                  onChange={() => set('mode', mode.value)}
                />
                <span>
                  <span className="block text-sm font-medium text-slate-900">{mode.label}</span>
                  <span className="block text-xs text-slate-500">{mode.sub}</span>
                </span>
              </label>
            ))}
          </div>
          <label className="mt-4 flex items-start gap-3 border-t border-slate-100 pt-4 cursor-pointer">
            <input type="checkbox" className="mt-1" checked={draft.dry_run} onChange={(e) => set('dry_run', e.target.checked)} />
            <span>
              <span className="block text-sm font-medium text-slate-900">הרצה יבשה</span>
              <span className="block text-xs text-slate-500">
                המערכת רושמת את מי הייתה שואלת ומתי, בלי לשלוח אף הודעה. מומלץ לפני הפעלת אתר חדש.
              </span>
            </span>
          </label>
        </Card>

        <Card title="תזמון">
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <Field label="שעת השאלה" hint="שעון ישראל">
              <input type="time" className={input} value={draft.ask_time} onChange={(e) => set('ask_time', e.target.value)} />
            </Field>
          </div>
          <div className="mt-4">
            <div className="text-sm font-medium text-slate-900 mb-1.5">ימי עבודה</div>
            <div className="flex gap-1.5">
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
            <p className="mt-1.5 text-xs text-slate-500">ימים שסומנו כלא-עבודה בדוח ההיעדרויות (חגים) מדולגים גם כאן.</p>
          </div>
        </Card>

        <Card title="התראות ותקרת הודעות">
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <Field label="ימי חוסר בחודש" hint="התראה מהמספר הזה ומעלה">
              <NumberInput value={draft.missing_days_threshold} min={1} max={31} onChange={(v) => set('missing_days_threshold', v)} />
            </Field>
            <Field label="שעות ביום" hint="התראה מעל">
              <NumberInput value={draft.daily_hours_threshold} min={1} max={24} step={0.5} onChange={(v) => set('daily_hours_threshold', v)} />
            </Field>
            <Field label="שעות בחודש" hint="התראה מעל">
              <NumberInput value={draft.monthly_hours_threshold} min={1} max={744} onChange={(v) => set('monthly_hours_threshold', v)} />
            </Field>
          </div>
          <div className="mt-4 grid grid-cols-1 sm:grid-cols-3 gap-4 items-end">
            <Field label="תקרת הודעות חודשית" hint="בהגעה לתקרה השליחה נעצרת">
              <NumberInput value={draft.monthly_message_cap} min={0} max={1000000} onChange={(v) => set('monthly_message_cap', v)} />
            </Field>
            <div className="sm:col-span-2">
              <div className="flex justify-between text-xs text-slate-500 mb-1">
                <span>שימוש בחודש {data.usage.month}</span>
                <span dir="ltr">{data.usage.messages} / {data.usage.cap}</span>
              </div>
              <div className="h-2 rounded-full bg-slate-100 overflow-hidden">
                <div className={`h-full ${usagePct >= 100 ? 'bg-rose-500' : 'bg-primary'}`} style={{ width: `${usagePct}%` }} />
              </div>
            </div>
          </div>
        </Card>

        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={save}
            disabled={!dirty || saving}
            className="rounded-lg bg-primary px-5 py-2 text-sm font-semibold text-white disabled:opacity-50"
          >
            {saving ? 'שומר…' : 'שמירת הגדרות'}
          </button>
          {saved && !dirty && <span className="text-sm text-emerald-600">נשמר</span>}
          {dirty && <span className="text-sm text-slate-500">יש שינויים שלא נשמרו</span>}
        </div>

        <Card title="אתרים" sub="שינוי באתר נשמר מיד.">
          {data.sites.length === 0 ? (
            <p className="text-sm text-slate-500">אין אתרים פעילים.</p>
          ) : (
            <table className="w-full text-right text-sm">
              <thead>
                <tr className="text-xs text-slate-500 border-b border-slate-200">
                  <th className="py-2 font-medium">אתר</th>
                  <th className="py-2 font-medium">עובדים שניתן לשאול</th>
                  <th className="py-2 font-medium">שעת שאלה לאתר</th>
                  <th className="py-2 font-medium">מצב</th>
                </tr>
              </thead>
              <tbody>
                {data.sites.map((site) => (
                  <tr key={site.id} className="border-b border-slate-100 last:border-0">
                    <td className="py-2 text-slate-900">{site.name}</td>
                    <td className="py-2 text-slate-600" dir="ltr">
                      {site.on ? `${site.reachable} / ${site.employees}` : '—'}
                    </td>
                    <td className="py-2">
                      <input
                        type="time"
                        className={input}
                        defaultValue={site.ask_time ?? ''}
                        key={`${site.id}-${site.ask_time}`}
                        aria-label={`שעת שאלה לאתר ${site.name}`}
                        onBlur={(e) => {
                          const value = e.target.value || null;
                          if (value !== site.ask_time) saveSite(site, { ask_time: value });
                        }}
                      />
                    </td>
                    <td className="py-2">
                      <label className="inline-flex items-center gap-2 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={site.on}
                          disabled={data.settings.mode === 'OFF'}
                          onChange={(e) => saveSite(site, { enabled: e.target.checked })}
                        />
                        <span className={site.on ? 'text-emerald-700' : 'text-slate-500'}>{site.on ? 'פעיל' : 'כבוי'}</span>
                      </label>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {data.settings.mode === 'OFF' && (
            <p className="mt-2 text-xs text-slate-500">כדי להפעיל אתרים יש לבחור קודם מצב הפעלה ולשמור.</p>
          )}
        </Card>

        <Card title="מי יישאל היום" sub="בדיקה בלבד: לא נשלח ולא נרשם דבר.">
          <button type="button" onClick={loadPreview} className="rounded-lg border border-slate-300 bg-white px-4 py-1.5 text-sm font-medium text-slate-700">
            הצג
          </button>
          {preview && (
            <div className="mt-3 text-sm">
              {!preview.working_day ? (
                <p className="text-slate-600">היום אינו יום עבודה: לא נשלחות שאלות.</p>
              ) : preview.employees.length === 0 ? (
                <p className="text-slate-600">אין עובדים באתרים פעילים.</p>
              ) : (
                <>
                  <p className="text-slate-900 font-medium">
                    {preview.to_ask} עובדים יישאלו{preview.dry_run ? ' (הרצה יבשה: בפועל לא תישלח הודעה)' : ''}
                  </p>
                  <ul className="mt-2 max-h-64 overflow-y-auto divide-y divide-slate-100">
                    {preview.employees.map((row) => (
                      <li key={row.employee_id} className="py-1.5 flex justify-between gap-3">
                        <span className="text-slate-900">
                          {row.full_name} <span className="text-slate-400">· {siteNames.get(row.site_id) ?? ''}</span>
                        </span>
                        <span className={row.action === 'ASK' ? 'text-slate-600' : 'text-amber-700'}>
                          {row.action === 'ASK' ? <span dir="ltr">{row.ask_time}</span> : REASONS[row.action]}
                          {row.prompt && row.action === 'ASK' && (
                            <span
                              className={`ms-2 ${row.prompt.status === 'FAILED' ? 'text-red-700' : row.prompt.status === 'SENT' ? 'text-emerald-700' : 'text-slate-500'}`}
                              title={row.prompt.last_error ?? undefined}
                            >
                              · {promptLabel(row.prompt)}
                            </span>
                          )}
                        </span>
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </div>
          )}
        </Card>

        <Card title="תשובות אחרונות" sub="מה העובדים ענו, ואיך המערכת קראה את התשובה.">
          <div className="mb-2">
            <button type="button" onClick={loadReplies} className="text-sm font-medium text-primary hover:underline">
              רענון
            </button>
          </div>
          {!replies || replies.length === 0 ? (
            <p className="text-sm text-slate-500">עדיין אין תשובות.</p>
          ) : (
            <ul className="max-h-96 overflow-y-auto divide-y divide-slate-100 text-sm">
              {replies.map((reply) => {
                const outcome = OUTCOMES[reply.outcome ?? ''] ?? { label: reply.outcome ?? '—', tone: 'text-slate-500' };
                return (
                  <li key={reply.id} className="py-2">
                    <div className="flex items-center justify-between gap-3">
                      <span className="text-slate-900">
                        {reply.full_name ?? '—'}
                        {reply.work_date && <span className="text-slate-400"> · {formatDay(reply.work_date)}</span>}
                      </span>
                      <span className={`shrink-0 font-medium ${outcome.tone}`}>
                        {outcome.label}
                        {reply.recorded && reply.outcome === 'RECORDED' && (
                          <span dir="ltr" className="ms-2 font-normal text-slate-700">{recordedLabel(reply.recorded)}</span>
                        )}
                      </span>
                    </div>
                    <div dir="auto" className="mt-0.5 text-slate-600 break-words">
                      {reply.text ?? EVENT_LABELS[reply.event_type] ?? (reply.media_type ? `(${reply.media_type})` : '—')}
                    </div>
                    {reply.why && reply.outcome !== 'RECORDED' && (
                      <div dir="auto" className="mt-0.5 text-xs text-slate-400">{reply.why}</div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </Card>

        <Card title="עובדים שלא ניתן לפנות אליהם" sub="באתרים פעילים בלבד.">
          {data.not_reachable.length === 0 ? (
            <p className="text-sm text-slate-500">אין.</p>
          ) : (
            <ul className="divide-y divide-slate-100 text-sm">
              {data.not_reachable.map((row) => (
                <li key={row.employee_id} className="py-2 flex items-center justify-between gap-3">
                  <span className="text-slate-900">
                    {row.full_name} <span className="text-slate-400">· {siteNames.get(row.site_id) ?? ''}</span>
                  </span>
                  <span className="flex items-center gap-3">
                    <span className="text-amber-700">{REASONS[row.action]}</span>
                    {row.action === 'PAUSED' && (
                      <button
                        type="button"
                        className="text-primary font-medium"
                        onClick={() => run(() => setCheckinEmployeePaused(row.employee_id, false), 'חידוש השליחה נכשל')}
                      >
                        חידוש
                      </button>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}

function Card({ title, sub, children }: { title: string; sub?: string; children: ReactNode }) {
  return (
    <section className="bg-white rounded-xl border border-slate-200 p-5">
      <h2 className="text-base font-semibold text-slate-900">{title}</h2>
      {sub && <p className="text-xs text-slate-500 mt-0.5">{sub}</p>}
      <div className="mt-3">{children}</div>
    </section>
  );
}

function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="block">
      <span className="block text-sm font-medium text-slate-900 mb-1">{label}</span>
      {children}
      {hint && <span className="block text-xs text-slate-500 mt-1">{hint}</span>}
    </label>
  );
}

function NumberInput({ value, min, max, step, onChange }: { value: number; min: number; max: number; step?: number; onChange: (value: number) => void }) {
  return (
    <input
      type="number"
      dir="ltr"
      className={`${input} w-28`}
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
