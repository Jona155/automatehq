import { useEffect, useMemo, useState } from 'react';
import { addHubNote, deleteHubNote, getHubNotes, hubErrorMessage, type HubNote } from '../../api/payrollHub';

const ROLE_BADGE: Record<string, { label: string; className: string }> = {
  ADMIN: { label: 'מנהל', className: 'bg-sky-50 text-sky-700 dark:bg-sky-900/30 dark:text-sky-300' },
  ACCOUNTANT: { label: 'חשב/ת שכר', className: 'bg-violet-50 text-violet-700 dark:bg-violet-900/30 dark:text-violet-300' },
};

export function formatDateTime(iso: string | null | undefined) {
  if (!iso) return '';
  const date = new Date(iso);
  return date.toLocaleString('he-IL', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
}

interface NotesThreadProps {
  siteId: string;
  /** 'YYYY-MM' */
  month: string;
  employees: { id: string; full_name: string }[];
  /** Notes already loaded by the page; the thread loads them itself when omitted. */
  initialNotes?: HubNote[];
  /** The employee currently selected in the report: preselected as the note's subject. */
  focusEmployeeId?: string | null;
  onChange?: (notes: HubNote[]) => void;
  placeholder?: string;
  emptyText?: string;
}

/**
 * Notes on a site-month: what whoever prepared the reports wants payroll to
 * know (about the site, or about one employee), and the accountant's replies.
 */
export default function NotesThread({
  siteId, month, employees, initialNotes, focusEmployeeId, onChange, placeholder, emptyText,
}: NotesThreadProps) {
  const [notes, setNotes] = useState<HubNote[]>(initialNotes ?? []);
  const [loading, setLoading] = useState(!initialNotes);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [body, setBody] = useState('');
  const [employeeId, setEmployeeId] = useState<string>('');
  const [onlyFocused, setOnlyFocused] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (initialNotes) {
      setNotes(initialNotes);
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setLoadError(null);
    getHubNotes(siteId, month)
      .then((value) => { if (!cancelled) setNotes(value); })
      .catch((err) => { if (!cancelled) setLoadError(hubErrorMessage(err, 'טעינת ההערות נכשלה')); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [siteId, month, initialNotes]);

  // Follow the employee selected in the report, unless the user is mid-sentence.
  useEffect(() => {
    if (!body.trim()) setEmployeeId(focusEmployeeId ?? '');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusEmployeeId]);

  const focusName = employees.find((e) => e.id === focusEmployeeId)?.full_name;
  const shown = useMemo(
    () => (onlyFocused && focusEmployeeId ? notes.filter((n) => n.employee_id === focusEmployeeId) : notes),
    [notes, onlyFocused, focusEmployeeId],
  );

  const update = (next: HubNote[]) => {
    setNotes(next);
    onChange?.(next);
  };

  const submit = async () => {
    const text = body.trim();
    if (!text) return;
    setBusy(true);
    setError(null);
    try {
      update(await addHubNote(siteId, month, text, employeeId || null));
      setBody('');
    } catch (err) {
      setError(hubErrorMessage(err, 'שמירת ההערה נכשלה'));
    } finally {
      setBusy(false);
    }
  };

  const remove = async (note: HubNote) => {
    if (!window.confirm('למחוק את ההערה?')) return;
    try {
      await deleteHubNote(note.id);
      update(notes.filter((n) => n.id !== note.id));
    } catch (err) {
      setError(hubErrorMessage(err, 'מחיקת ההערה נכשלה'));
    }
  };

  return (
    <div className="flex flex-col h-full min-h-0" data-testid="notes-thread">
      {focusEmployeeId && focusName && notes.some((n) => n.employee_id === focusEmployeeId) && (
        <label className="shrink-0 mb-2 inline-flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300 cursor-pointer">
          <input type="checkbox" className="accent-sky-600" checked={onlyFocused} onChange={(e) => setOnlyFocused(e.target.checked)} />
          רק הערות על {focusName}
        </label>
      )}
      <div className="flex-1 min-h-0 overflow-y-auto space-y-2 pe-1">
        {loading && <p className="text-sm text-slate-400 py-6 text-center">טוען הערות…</p>}
        {loadError && <p className="text-sm text-red-600 py-6 text-center">{loadError}</p>}
        {!loading && !loadError && shown.length === 0 && (
          <div className="text-center py-8 text-slate-400">
            <span className="material-symbols-outlined text-3xl">forum</span>
            <p className="text-sm mt-1">{emptyText ?? 'אין עדיין הערות לאתר בחודש זה'}</p>
          </div>
        )}
        {shown.map((note) => {
          const badge = ROLE_BADGE[note.author_role ?? ''];
          const highlighted = focusEmployeeId && note.employee_id === focusEmployeeId;
          return (
            <div
              key={note.id}
              data-testid="note-item"
              className={`group rounded-lg border px-3 py-2 text-sm ${
                highlighted
                  ? 'border-sky-300 bg-sky-50/60 dark:border-sky-700 dark:bg-sky-900/20'
                  : 'border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800'
              }`}
            >
              <div className="flex items-center gap-1.5 text-xs text-slate-500 dark:text-slate-400">
                <span className="font-semibold text-slate-700 dark:text-slate-200">{note.author_name ?? 'משתמש'}</span>
                {badge && <span className={`rounded px-1.5 py-px text-[10px] font-semibold ${badge.className}`}>{badge.label}</span>}
                <span className="ms-auto">{formatDateTime(note.created_at)}</span>
                {note.is_mine && (
                  <button
                    type="button"
                    onClick={() => { void remove(note); }}
                    title="מחיקה"
                    className="opacity-0 group-hover:opacity-100 focus:opacity-100 text-slate-400 hover:text-red-600"
                  >
                    <span className="material-symbols-outlined text-[16px]">delete</span>
                  </button>
                )}
              </div>
              {note.employee_name && (
                <div className="mt-1 inline-flex items-center gap-1 rounded-full bg-slate-100 dark:bg-slate-700 px-2 py-px text-[11px] text-slate-600 dark:text-slate-300">
                  <span className="material-symbols-outlined text-[13px]">person</span>
                  {note.employee_name}
                </div>
              )}
              <p className="mt-1 whitespace-pre-wrap break-words text-slate-800 dark:text-slate-100">{note.body}</p>
            </div>
          );
        })}
      </div>

      <div className="shrink-0 mt-2 border-t border-slate-200 dark:border-slate-700 pt-2 space-y-2">
        <select
          aria-label="הערה על"
          value={employeeId}
          onChange={(e) => setEmployeeId(e.target.value)}
          className="w-full h-8 rounded-md border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-800 text-xs px-2"
        >
          <option value="">על האתר כולו</option>
          {employees.map((e) => <option key={e.id} value={e.id}>{e.full_name}</option>)}
        </select>
        <textarea
          data-testid="note-input"
          value={body}
          onChange={(e) => setBody(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); void submit(); }
          }}
          rows={3}
          placeholder={placeholder ?? 'כתבו הערה לשכר… (Ctrl+Enter לשליחה)'}
          className="w-full rounded-md border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-800 text-sm px-2 py-1.5 resize-none"
        />
        {error && <p className="text-xs text-red-600">{error}</p>}
        <button
          type="button"
          data-testid="note-submit"
          onClick={() => { void submit(); }}
          disabled={busy || !body.trim()}
          className="w-full h-8 rounded-md bg-primary text-white text-sm font-semibold disabled:bg-slate-100 disabled:text-slate-400 dark:disabled:bg-slate-700"
        >
          {busy ? 'שומר…' : 'הוספת הערה'}
        </button>
      </div>
    </div>
  );
}
