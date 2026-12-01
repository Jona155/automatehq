import { useCallback, useEffect, useState } from 'react';
import {
  getReleaseStatus,
  hubErrorMessage,
  releaseSiteMonth,
  withdrawRelease,
  type HubReleaseStatus,
} from '../../api/payrollHub';
import { formatDateTime } from './format';

interface ReleasePanelProps {
  siteId: string;
  /** 'YYYY-MM' */
  month: string;
  /** Bumped by the page when the report data may have changed (e.g. after a save). */
  refreshKey?: string | number;
  onChanged?: (status: HubReleaseStatus) => void;
  compact?: boolean;
}

/**
 * Admin control: release the site-month's reports to the vault (freezing them),
 * release again after changes, or withdraw. Shows whether the data changed
 * since the last release.
 */
export default function ReleasePanel({ siteId, month, refreshKey, onChanged, compact }: ReleasePanelProps) {
  const [status, setStatus] = useState<HubReleaseStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState('');

  const load = useCallback(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    getReleaseStatus(siteId, month)
      .then((value) => { if (!cancelled) setStatus(value); })
      .catch((err) => { if (!cancelled) setError(hubErrorMessage(err, 'טעינת מצב השחרור נכשלה')); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [siteId, month]);

  useEffect(() => load(), [load, refreshKey]);

  const run = async (action: 'release' | 'withdraw') => {
    if (action === 'withdraw' && !window.confirm('להוציא את האתר מהכספת? הדוחות וכרטיסי העבודה של האתר לחודש זה לא יופיעו עוד בכספת.')) return;
    setBusy(true);
    setError(null);
    try {
      const next = action === 'release' ? await releaseSiteMonth(siteId, month, note) : await withdrawRelease(siteId, month);
      setStatus(next);
      setNote('');
      onChanged?.(next);
    } catch (err) {
      setError(hubErrorMessage(err, action === 'release' ? 'השחרור נכשל' : 'ההוצאה מהכספת נכשלה'));
    } finally {
      setBusy(false);
    }
  };

  const release = status?.release ?? null;
  const tone = !release
    ? { icon: 'lock_open', text: 'עדיין לא בכספת', className: 'border-slate-200 bg-slate-50 text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200' }
    : status?.is_stale
      ? { icon: 'sync_problem', text: `בכספת (גרסה ${release.version}) · הנתונים השתנו מאז`, className: 'border-amber-200 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-900/20 dark:text-amber-200' }
      : { icon: 'verified', text: `בכספת · גרסה ${release.version}`, className: 'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800 dark:bg-emerald-900/20 dark:text-emerald-200' };

  return (
    <div className="space-y-2" data-testid="release-panel">
      {loading && !status && <p className="text-sm text-slate-400">בודק מצב שחרור…</p>}
      {status && (
        <div className={`rounded-lg border px-3 py-2 text-sm ${tone.className}`} data-testid="release-state">
          <div className="flex items-center gap-2 font-semibold">
            <span className={`material-symbols-outlined text-[18px] ${loading ? 'animate-spin' : ''}`}>{loading ? 'progress_activity' : tone.icon}</span>
            {tone.text}
          </div>
          {release && (
            <div className="mt-0.5 text-xs opacity-80">
              {formatDateTime(release.released_at)}{release.released_by ? ` · ${release.released_by}` : ''} · {release.employee_count} עובדים
            </div>
          )}
          {release?.salary_error && <div className="mt-1 text-xs">דוח השכר לא נכלל: {release.salary_error}</div>}
        </div>
      )}
      {status && status.employee_count === 0 && !release && (
        <p className="text-xs text-slate-500">אין עובדים בדוח של האתר בחודש זה, ולכן אין מה לשחרר.</p>
      )}
      {status && !compact && status.has_unapproved_cards && (
        <p className="text-xs text-slate-500">שימו לב: יש בדוח עובדים עם כרטיסים שטרם אושרו. הדוח ישוחרר כפי שהוא מוצג.</p>
      )}
      {status && (!release || status.is_stale) && (
        <textarea
          value={note}
          onChange={(e) => setNote(e.target.value)}
          rows={2}
          placeholder={release ? 'מה השתנה? (לא חובה)' : 'הערה לשחרור (לא חובה)'}
          className="w-full rounded-md border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-800 text-sm px-2 py-1.5 resize-none"
        />
      )}
      {error && <p className="text-xs text-red-600">{error}</p>}
      {status && (
        <div className="flex gap-2">
          {(!release || status.is_stale) && (
            <button
              type="button"
              data-testid="release-button"
              onClick={() => { void run('release'); }}
              disabled={busy || status.employee_count === 0}
              title={status.employee_count === 0 ? 'אין עובדים בדוח' : undefined}
              className="flex-1 h-9 rounded-lg bg-emerald-600 text-white text-sm font-semibold inline-flex items-center justify-center gap-1.5 hover:bg-emerald-700 disabled:bg-slate-100 disabled:text-slate-400 dark:disabled:bg-slate-700"
            >
              <span className={`material-symbols-outlined text-[18px] ${busy ? 'animate-spin' : ''}`}>{busy ? 'progress_activity' : 'send_and_archive'}</span>
              {release ? `עדכון הכספת (גרסה ${release.version + 1})` : 'שחרור לכספת'}
            </button>
          )}
          {release && (
            <button
              type="button"
              data-testid="withdraw-button"
              onClick={() => { void run('withdraw'); }}
              disabled={busy}
              className={`${status.is_stale ? '' : 'flex-1'} h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 text-sm font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700`}
            >
              הוצאה מהכספת
            </button>
          )}
        </div>
      )}
    </div>
  );
}
