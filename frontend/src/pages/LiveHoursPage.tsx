import { useCallback, useEffect, useMemo, useState } from 'react';
import { useParams } from 'react-router-dom';
import {
  getLiveMonth,
  getLiveSites,
  setLiveDay,
  type LiveAlert,
  type LiveCell,
  type LiveCellState,
  type LiveEmployeeRow,
  type LiveMonth,
} from '../api/checkins';
import Modal from '../components/Modal';
import MultiSiteHoursChip from '../components/MultiSiteHoursChip';
import MonthPicker from '../components/MonthPicker';

/** Python weekday (Monday=0) → Hebrew day letter. */
const WEEKDAY_LETTERS = ['ב', 'ג', 'ד', 'ה', 'ו', 'ש', 'א'];

const STATES: Record<LiveCellState, { label: string; hint: string; cell: string; swatch: string }> = {
  SELF: { label: 'דיווח עובד', hint: 'רק תשובת העובד ב-WhatsApp', cell: 'bg-sky-100 text-sky-900', swatch: 'bg-sky-200' },
  APPROVED: { label: 'אושר לדוחות', hint: 'מנהל אישר את הדיווח', cell: 'bg-emerald-600 text-white', swatch: 'bg-emerald-600' },
  MATCH: { label: 'תואם לדוח', hint: 'הדוח והדיווח זהים (עד חצי שעה)', cell: 'bg-emerald-100 text-emerald-900', swatch: 'bg-emerald-200' },
  DIFFERENT: { label: 'שונה מהדוח', hint: 'הדוח והדיווח שונים', cell: 'bg-amber-200 text-amber-950', swatch: 'bg-amber-300' },
  REPORT_ONLY: { label: 'רק בדוח', hint: 'קיים בדוח, העובד לא דיווח', cell: 'bg-slate-100 text-slate-600', swatch: 'bg-slate-300' },
  NO_ANSWER: { label: 'לא ענה', hint: 'נשאל ולא ענה', cell: 'bg-rose-100 text-rose-800', swatch: 'bg-rose-200' },
  WAITING: { label: 'ממתין לתשובה', hint: 'נשאל, התשובה עדיין פתוחה', cell: 'bg-white text-slate-400 border border-dashed border-slate-300', swatch: 'bg-white border border-dashed border-slate-400' },
  NEEDS_REVIEW: { label: 'דורש בדיקה', hint: 'התשובה לא הובנה', cell: 'bg-red-600 text-white', swatch: 'bg-red-600' },
  NOT_SENT: { label: 'לא נשלח', hint: 'השאלה לא נמסרה', cell: 'bg-white text-rose-600 border border-rose-200', swatch: 'bg-white border border-rose-300' },
  PARTIAL: { label: 'דיווח חלקי', hint: 'דווחה רק שעת התחלה או רק שעת סיום', cell: 'bg-sky-50 text-sky-700 border border-dashed border-sky-300', swatch: 'bg-sky-50 border border-dashed border-sky-400' },
  OTHER_SITE: { label: 'באתר אחר', hint: 'בדוח היום נספר באתר אחר', cell: 'bg-white text-slate-300', swatch: 'bg-white border border-slate-200' },
};

const LEGEND: LiveCellState[] = ['SELF', 'PARTIAL', 'MATCH', 'DIFFERENT', 'REPORT_ONLY', 'NO_ANSWER', 'WAITING', 'NEEDS_REVIEW', 'APPROVED'];

const STATUS_SHORT: Record<string, string> = {
  SICK: 'מח׳', VACATION: 'חופ׳', NOT_WORKED: 'ל״ע', HOLIDAY: 'חג', INTERNATIONAL_VISA: 'ויזה', WORK_ACCIDENT: 'ת״ע',
};

const ALERTS: Record<LiveAlert['kind'], (alert: LiveAlert) => string> = {
  MISSING_DAYS: (a) => `${a.count} ימים בלי עבודה מדווחת (${(a.days ?? []).join(', ')})`,
  LONG_DAY: (a) => `יום ארוך מהסף (${(a.days ?? []).join(', ')})`,
  MONTH_HOURS: (a) => (a.site_hours !== undefined
    ? `${formatHours(a.hours ?? 0)} שעות החודש בכל האתרים (${formatHours(a.site_hours)} באתר זה), מעל הסף`
    : `${formatHours(a.hours ?? 0)} שעות החודש, מעל הסף`),
  NOT_ANSWERING: () => 'הופסקה הפנייה: לא עונה כמה ימים ברצף',
};

function formatHours(value: number): string {
  return Number.isInteger(value) ? String(value) : value.toFixed(2).replace(/0$/, '');
}

function currentMonth(): string {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`;
}

function valueText(value: { hours: number | null; status: string | null } | undefined): string {
  if (!value) return '';
  if (value.status) return STATUS_SHORT[value.status] ?? value.status;
  return value.hours != null ? formatHours(value.hours) : '';
}

function cellText(cell: LiveCell): string {
  switch (cell.state) {
    case 'NO_ANSWER': return '✕';
    case 'WAITING': return '…';
    case 'NEEDS_REVIEW': return '?';
    case 'NOT_SENT': return '!';
    case 'OTHER_SITE': return '↗';
    case 'PARTIAL': return '½';
    case 'REPORT_ONLY': return valueText(cell.report);
    default: return valueText(cell.self);
  }
}

interface Selection {
  row: LiveEmployeeRow;
  day: number;
  cell: LiveCell | null;
}

export default function LiveHoursPage() {
  const { businessCode = '' } = useParams();
  const siteKey = `live-hours-site:${businessCode}`;
  const [sites, setSites] = useState<{ id: string; name: string }[] | null>(null);
  const [siteId, setSiteId] = useState('');
  const [month, setMonth] = useState(currentMonth());
  const [data, setData] = useState<LiveMonth | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selection, setSelection] = useState<Selection | null>(null);

  useEffect(() => {
    getLiveSites()
      .then((list) => {
        setSites(list);
        let remembered: string | null = null;
        try {
          remembered = localStorage.getItem(siteKey);
        } catch {
          remembered = null;
        }
        setSiteId((list.find((site) => site.id === remembered) ?? list[0])?.id ?? '');
      })
      .catch(() => setError('טעינת האתרים נכשלה'));
  }, [siteKey]);

  const load = useCallback(() => {
    if (!siteId) return;
    setLoading(true);
    setError(null);
    getLiveMonth(siteId, month)
      .then(setData)
      .catch(() => {
        setData(null);
        setError('טעינת הנתונים נכשלה');
      })
      .finally(() => setLoading(false));
  }, [siteId, month]);

  useEffect(load, [load]);

  const chooseSite = (id: string) => {
    setSiteId(id);
    try {
      localStorage.setItem(siteKey, id);
    } catch {
      /* private mode */
    }
  };

  const cellsByRow = useMemo(() => {
    const map = new Map<string, Map<number, LiveCell>>();
    data?.employees.forEach((row) => map.set(row.employee_id, new Map(row.cells.map((cell) => [cell.day, cell]))));
    return map;
  }, [data]);

  const decisions = useMemo(() => {
    if (!data) return [];
    return data.employees.flatMap((row) =>
      row.cells
        .filter((cell) => cell.state === 'NEEDS_REVIEW' || cell.state === 'DIFFERENT')
        .map((cell) => ({ row, cell })),
    );
  }, [data]);

  if (sites && sites.length === 0) {
    return (
      <div className="min-h-full bg-slate-50 p-9 text-sm text-slate-600">
        אין אתרים שהדיווח היומי פעיל בהם. ההפעלה נעשית בהגדרות ← דיווח יומי.
      </div>
    );
  }

  const [year, monthNumber] = month.split('-').map(Number);
  const todayDay = data && data.today.startsWith(month) ? Number(data.today.slice(8, 10)) : null;
  const isFuture = (day: number) => !!data && `${month}-${String(day).padStart(2, '0')}` > data.today;

  return (
    <div className="min-h-full bg-slate-50 p-6 lg:p-9" dir="rtl">
      <div className="max-w-[1600px] mx-auto space-y-5">
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2">
              שעות בזמן אמת
              <span className="text-xs font-semibold px-2 py-0.5 rounded-full bg-amber-100 text-amber-800">בטא</span>
            </h1>
            <p className="text-sm text-slate-500 mt-1">
              מה שהעובדים דיווחו ב-WhatsApp החודש, מול מה שמופיע בדוח הסיכום. הדיווחים אינם משנים את הדוחות.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <select
              aria-label="אתר"
              value={siteId}
              onChange={(e) => chooseSite(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900"
            >
              {(sites ?? []).map((site) => (
                <option key={site.id} value={site.id}>{site.name}</option>
              ))}
            </select>
            <MonthPicker value={month} onChange={setMonth} />
            <button
              type="button"
              onClick={load}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700 hover:bg-slate-50"
            >
              רענון
            </button>
          </div>
        </header>

        {error && <div className="rounded-lg bg-rose-50 border border-rose-200 px-4 py-3 text-sm text-rose-800">{error}</div>}
        {data && !data.reports_available && (
          <div className="rounded-lg bg-amber-50 border border-amber-200 px-4 py-3 text-sm text-amber-900">
            לא ניתן היה לטעון את נתוני הדוחות, ולכן מוצגים רק דיווחי העובדים.
          </div>
        )}

        {!data ? (
          <div className="py-20 flex justify-center">
            {loading && <span className="material-symbols-outlined animate-spin text-slate-400 text-4xl">progress_activity</span>}
          </div>
        ) : (
          <>
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
              <Tile label="ענו היום" value={`${data.tiles.answered_today} / ${data.tiles.asked_today}`} sub="מתוך מי שנשאל היום" />
              <Tile label="שעות שדווחו החודש" value={formatHours(data.tiles.self_hours)} sub="לפי דיווחי העובדים" />
              <Tile label="ימים שדורשים החלטה" value={String(data.tiles.to_decide)} sub="לא הובנו, או שונים מהדוח" tone={data.tiles.to_decide ? 'warn' : undefined} />
              <Tile label="עובדים עם התראה" value={String(data.tiles.employees_with_alerts)} sub="חוסרים, ימים ארוכים, חריגה חודשית" tone={data.tiles.employees_with_alerts ? 'warn' : undefined} />
            </div>

            <section className="bg-white rounded-xl border border-slate-200">
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 px-4 py-3 border-b border-slate-100 text-xs text-slate-600">
                {LEGEND.map((state) => (
                  <span key={state} className="inline-flex items-center gap-1.5" title={STATES[state].hint}>
                    <span className={`inline-block size-3 rounded-sm ${STATES[state].swatch}`} />
                    {STATES[state].label}
                    <span className="text-slate-400">{data.counts[state] || ''}</span>
                  </span>
                ))}
              </div>
              {data.employees.length === 0 ? (
                <p className="p-6 text-sm text-slate-500">אין עובדים באתר הזה.</p>
              ) : (
                <div className={`overflow-x-auto ${loading ? 'opacity-60' : ''}`}>
                  <table className="border-separate border-spacing-0 text-xs w-full">
                    <thead>
                      <tr>
                        <th className="sticky right-0 z-10 bg-white text-right font-medium text-slate-500 px-3 py-2 border-b border-slate-200 min-w-36">עובד</th>
                        {data.weekdays.map((weekday, index) => {
                          const day = index + 1;
                          const off = !data.work_weekdays.includes(weekday);
                          return (
                            <th
                              key={day}
                              className={`px-0 py-1 border-b border-slate-200 font-medium text-center min-w-7 ${
                                day === todayDay ? 'text-primary' : off ? 'text-slate-300' : 'text-slate-500'
                              }`}
                            >
                              <div>{WEEKDAY_LETTERS[weekday]}</div>
                              <div className={day === todayDay ? 'font-bold' : ''}>{day}</div>
                            </th>
                          );
                        })}
                        <th className="px-2 py-2 border-b border-slate-200 font-medium text-slate-500 text-center whitespace-nowrap">דווח</th>
                        <th className="px-2 py-2 border-b border-slate-200 font-medium text-slate-500 text-center whitespace-nowrap">בדוח</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.employees.map((row) => (
                        <tr key={row.employee_id}>
                          <th className="sticky right-0 z-10 bg-white text-right font-normal px-3 py-1 border-b border-slate-100 whitespace-nowrap">
                            <span className={row.is_active ? 'text-slate-900' : 'text-slate-400'}>{row.full_name}</span>
                            {row.paused && <span className="ms-1.5 text-[10px] text-amber-700">מושהה</span>}
                            {row.multi_site_hours && (
                              <MultiSiteHoursChip info={row.multi_site_hours} currentSiteId={data.site.id} className="ms-1.5" />
                            )}
                          </th>
                          {data.weekdays.map((weekday, index) => {
                            const day = index + 1;
                            const cell = cellsByRow.get(row.employee_id)?.get(day) ?? null;
                            const off = !data.work_weekdays.includes(weekday);
                            const clickable = !!cell || (data.can_edit && !isFuture(day));
                            return (
                              <td key={day} className={`p-px border-b border-slate-100 ${off ? 'bg-slate-50' : ''}`}>
                                <button
                                  type="button"
                                  disabled={!clickable}
                                  onClick={() => setSelection({ row, day, cell })}
                                  title={cell ? STATES[cell.state].label : undefined}
                                  aria-label={`${row.full_name}, ${day}.${monthNumber}${cell ? `, ${STATES[cell.state].label}` : ''}`}
                                  className={`w-full h-7 rounded text-[11px] leading-none tabular-nums whitespace-nowrap ${
                                    cell ? STATES[cell.state].cell : 'text-transparent'
                                  } ${clickable ? 'hover:ring-2 hover:ring-primary/40 cursor-pointer' : 'cursor-default'}`}
                                >
                                  {cell ? cellText(cell) : '·'}
                                </button>
                              </td>
                            );
                          })}
                          <td className="px-2 py-1 border-b border-slate-100 text-center tabular-nums font-semibold text-slate-900">
                            {formatHours(row.self_hours)}
                          </td>
                          <td className="px-2 py-1 border-b border-slate-100 text-center tabular-nums text-slate-500">
                            {formatHours(row.report_hours)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
              <section className="bg-white rounded-xl border border-slate-200 p-5">
                <h2 className="text-base font-semibold text-slate-900">ימים שדורשים החלטה</h2>
                <p className="text-xs text-slate-500 mt-0.5">תשובות שלא הובנו, וימים שבהם הדיווח שונה מהדוח.</p>
                {decisions.length === 0 ? (
                  <p className="mt-3 text-sm text-slate-500">אין.</p>
                ) : (
                  <ul className="mt-3 divide-y divide-slate-100 text-sm max-h-80 overflow-y-auto">
                    {decisions.map(({ row, cell }) => (
                      <li key={`${row.employee_id}-${cell.day}`}>
                        <button
                          type="button"
                          onClick={() => setSelection({ row, day: cell.day, cell })}
                          className="w-full text-right py-2 flex items-start justify-between gap-3 hover:bg-slate-50"
                        >
                          <span>
                            <span className="text-slate-900">{row.full_name}</span>
                            <span className="text-slate-400"> · {cell.day}.{monthNumber}</span>
                            {cell.state === 'NEEDS_REVIEW' && cell.self?.text && (
                              <span dir="auto" className="block text-xs text-slate-500 mt-0.5">{cell.self.text}</span>
                            )}
                            {cell.state === 'DIFFERENT' && (
                              <span className="block text-xs text-slate-500 mt-0.5">
                                דיווח: {valueText(cell.self)} · דוח: {valueText(cell.report)}
                              </span>
                            )}
                          </span>
                          <span className={`shrink-0 text-xs font-medium px-2 py-0.5 rounded ${STATES[cell.state].cell}`}>
                            {STATES[cell.state].label}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <section className="bg-white rounded-xl border border-slate-200 p-5">
                <h2 className="text-base font-semibold text-slate-900">התראות</h2>
                <p className="text-xs text-slate-500 mt-0.5">
                  ספים: {data.thresholds.missing_days} ימי חוסר · {formatHours(data.thresholds.daily_hours)} שעות ביום ·{' '}
                  {formatHours(data.thresholds.monthly_hours)} שעות בחודש
                </p>
                {data.alerts.length === 0 ? (
                  <p className="mt-3 text-sm text-slate-500">אין התראות.</p>
                ) : (
                  <ul className="mt-3 divide-y divide-slate-100 text-sm max-h-80 overflow-y-auto">
                    {data.alerts.map((alert, index) => (
                      <li key={index} className="py-2">
                        <span className="text-slate-900">{alert.full_name}</span>
                        <span className="block text-xs text-amber-800 mt-0.5">{ALERTS[alert.kind](alert)}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </div>
          </>
        )}
      </div>

      {selection && data && (
        <DayDialog
          key={`${selection.row.employee_id}-${selection.day}`}
          data={data}
          selection={selection}
          date={`${year}-${String(monthNumber).padStart(2, '0')}-${String(selection.day).padStart(2, '0')}`}
          onClose={() => setSelection(null)}
          onSaved={(next) => {
            setData(next);
            setSelection(null);
          }}
        />
      )}
    </div>
  );
}

function Tile({ label, value, sub, tone }: { label: string; value: string; sub: string; tone?: 'warn' }) {
  return (
    <div className="bg-white rounded-xl border border-slate-200 p-4">
      <div className="text-xs text-slate-500">{label}</div>
      <div className={`mt-1 text-2xl font-bold tabular-nums ${tone === 'warn' ? 'text-amber-700' : 'text-slate-900'}`} dir="ltr">
        {value}
      </div>
      <div className="text-xs text-slate-400 mt-0.5">{sub}</div>
    </div>
  );
}

function DayDialog({ data, selection, date, onClose, onSaved }: {
  data: LiveMonth;
  selection: Selection;
  date: string;
  onClose: () => void;
  onSaved: (next: LiveMonth) => void;
}) {
  const { row, day, cell } = selection;
  const self = cell?.self;
  const [mode, setMode] = useState<'hours' | 'status'>(self?.status ? 'status' : 'hours');
  const [from, setFrom] = useState(self?.from_time ?? '');
  const [to, setTo] = useState(self?.to_time ?? '');
  const [status, setStatus] = useState(self?.status ?? 'NOT_WORKED');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const locked = cell?.state === 'APPROVED';
  const editable = data.can_edit && !locked;

  const send = async (update: { from_time?: string; to_time?: string; day_status?: string; clear?: boolean }) => {
    setSaving(true);
    setError(null);
    try {
      onSaved(await setLiveDay({ site_id: data.site.id, employee_id: row.employee_id, date, ...update }));
    } catch (err) {
      const message = (err as { response?: { data?: { message?: string } } })?.response?.data?.message;
      setError(message || 'השמירה נכשלה');
      setSaving(false);
    }
  };

  const [, monthNumber] = data.month.split('-').map(Number);
  const input = 'rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900';

  return (
    <Modal isOpen onClose={onClose} title={`${row.full_name} · ${day}.${monthNumber}`} maxWidth="md">
      <div className="space-y-4 text-sm" dir="rtl">
        {cell && (
          <span className={`inline-block text-xs font-medium px-2 py-0.5 rounded ${STATES[cell.state].cell}`}>
            {STATES[cell.state].label}
          </span>
        )}
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2">
          <dt className="text-slate-500">דיווח העובד</dt>
          <dd className="text-slate-900">
            {self && (self.from_time || self.to_time || self.status) ? (
              self.from_time && self.to_time
                ? <span dir="ltr">{self.from_time}–{self.to_time} ({formatHours(self.hours ?? 0)})</span>
                : self.status
                  ? data.status_labels[self.status] ?? self.status
                  : self.from_time
                    ? <>התחלה <span dir="ltr">{self.from_time}</span>, עדיין אין שעת סיום</>
                    : <>סיום <span dir="ltr">{self.to_time}</span>, אין שעת התחלה</>
            ) : '—'}
            {self?.edited_by_admin && <span className="ms-2 text-xs text-slate-400">עודכן ידנית</span>}
          </dd>
          {self?.text && (
            <>
              <dt className="text-slate-500">מה נכתב</dt>
              <dd dir="auto" className="text-slate-700 break-words">{self.text}</dd>
            </>
          )}
          <dt className="text-slate-500">בדוח הסיכום</dt>
          <dd className="text-slate-900">
            {cell?.report
              ? cell.report.status ? data.status_labels[cell.report.status] ?? cell.report.status : `${formatHours(cell.report.hours ?? 0)} שעות`
              : '—'}
          </dd>
        </dl>

        {locked && <p className="text-xs text-slate-500">היום אושר לדוחות ואינו ניתן לשינוי כאן.</p>}

        {editable && (
          <div className="border-t border-slate-100 pt-4 space-y-3">
            <div className="text-sm font-medium text-slate-900">עדכון הדיווח</div>
            <div className="flex gap-4">
              <label className="inline-flex items-center gap-2 cursor-pointer">
                <input type="radio" checked={mode === 'hours'} onChange={() => setMode('hours')} /> שעות
              </label>
              <label className="inline-flex items-center gap-2 cursor-pointer">
                <input type="radio" checked={mode === 'status'} onChange={() => setMode('status')} /> לא עבד / מחלה / חופשה
              </label>
            </div>
            {mode === 'hours' ? (
              <div className="flex items-center gap-3">
                <label className="flex items-center gap-2">התחלה
                  <input type="time" className={input} value={from} onChange={(e) => setFrom(e.target.value)} />
                </label>
                <label className="flex items-center gap-2">סיום
                  <input type="time" className={input} value={to} onChange={(e) => setTo(e.target.value)} />
                </label>
              </div>
            ) : (
              <select className={input} value={status} onChange={(e) => setStatus(e.target.value)} aria-label="סטטוס">
                <option value="NOT_WORKED">לא עבד</option>
                <option value="SICK">מחלה</option>
                <option value="VACATION">חופשה</option>
              </select>
            )}
            {error && <p className="text-sm text-rose-700">{error}</p>}
            <div className="flex items-center justify-between gap-3 pt-1">
              <button
                type="button"
                disabled={saving || (mode === 'hours' && (!from || !to))}
                onClick={() => send(mode === 'hours' ? { from_time: from, to_time: to } : { day_status: status })}
                className="rounded-lg bg-primary text-white px-4 py-2 text-sm font-semibold disabled:opacity-50"
              >
                שמירה
              </button>
              {self && (
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => send({ clear: true })}
                  className="text-sm text-rose-700 hover:underline disabled:opacity-50"
                >
                  מחיקת הדיווח
                </button>
              )}
            </div>
          </div>
        )}
      </div>
    </Modal>
  );
}
