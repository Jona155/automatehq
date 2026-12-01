import { useMemo, useState } from 'react';
import SearchableSelect from '../SearchableSelect';
import type { ReportDayElsewhere } from '../../api/siteReports';

interface MoveDaysControlProps {
  /** Every site a day can be moved to, the report's own site included. */
  sites: { id: string; name: string }[];
  reportSiteId: string;
  /** The selected days that are counted at another site (locked in this report). */
  elsewhere: ReportDayElsewhere[];
  /** How many of the selected days are counted at this site and hold a value. */
  hereCount: number;
  /** One cell is selected (as opposed to a range). */
  single: boolean;
  /** Text for a day's value, e.g. "9" or "חופשה". */
  describeValue: (day: ReportDayElsewhere) => string;
  /** Why moving is unavailable right now (unsaved changes), if it is. */
  blockedReason?: string | null;
  busy: boolean;
  onMove: (targetSiteId: string) => void;
}

/**
 * The site a day counts toward, in the report's cell popover — the report's
 * counterpart of the per-day site choice in the work card review screen.
 *
 * A day counted at another site cannot be typed over here (an employee has one
 * record per day, so that would take the hours away from the other site's
 * report unasked). Moving it to this site is the explicit way to do that; a
 * day counted here can be sent to another site the same way. Only the site
 * changes: hours, status and note are kept.
 */
export default function MoveDaysControl({
  sites, reportSiteId, elsewhere, hereCount, single, describeValue, blockedReason, busy, onMove,
}: MoveDaysControlProps) {
  const hasElsewhere = elsewhere.length > 0;
  const [opened, setOpened] = useState(false);
  const [chosen, setChosen] = useState('');
  // Days counted elsewhere are usually wanted here: one click away.
  const target = chosen || (hasElsewhere ? reportSiteId : '');

  const options = useMemo(() => {
    const own = sites.find((s) => s.id === reportSiteId);
    return [
      // The hint leads, so a long site name is cut short instead of it.
      ...(own ? [{ value: own.id, label: `האתר הזה · ${own.name}` }] : []),
      ...sites.filter((s) => s.id !== reportSiteId).map((s) => ({ value: s.id, label: s.name })),
    ];
  }, [sites, reportSiteId]);

  const movable = target
    ? elsewhere.filter((d) => d.site_id !== target).length + (target === reportSiteId ? 0 : hereCount)
    : 0;
  const total = elsewhere.length + hereCount;
  if (!total) return null;

  if (!hasElsewhere && !opened) {
    return (
      <button
        type="button"
        data-testid="move-days-open"
        onClick={() => setOpened(true)}
        className="inline-flex items-center gap-1 text-xs font-semibold text-primary"
      >
        <span className="material-symbols-outlined text-[16px]">swap_horiz</span>
        {hereCount === 1 ? 'העברת היום לאתר אחר' : `העברת ${hereCount} ימים לאתר אחר`}
      </button>
    );
  }

  const otherNames = [...new Set(elsewhere.map((d) => d.site_name || 'אתר אחר'))];
  const toHere = target === reportSiteId;

  return (
    <div
      data-testid="move-days"
      className="rounded-md border border-sky-200 bg-sky-50 px-2.5 py-2 text-xs text-sky-900 space-y-2 dark:border-sky-800 dark:bg-sky-900/30 dark:text-sky-100"
    >
      {hasElsewhere && (
        <p data-testid="move-days-where">
          {single ? (
            <>
              היום רשום באתר <b>{otherNames[0]}</b> · {describeValue(elsewhere[0])}.
              {' '}כדי לערוך אותו כאן יש להעביר אותו לאתר הזה.
            </>
          ) : (
            <>
              {elsewhere.length === total ? `${elsewhere.length} הימים שנבחרו רשומים` : `${elsewhere.length} מהימים שנבחרו רשומים`}
              {' '}באתר אחר ({otherNames.length <= 2 ? otherNames.join(', ') : `${otherNames.length} אתרים`}).
              {' '}לא ניתן לערוך אותם כאן עד שיועברו לאתר הזה.
            </>
          )}
        </p>
      )}

      <div className="flex items-center gap-2">
        <SearchableSelect
          options={options}
          value={target}
          onChange={setChosen}
          placeholder="לאיזה אתר להעביר?"
          searchPlaceholder="חיפוש אתר..."
          ariaLabel="אתר היעד"
          disabled={busy}
          className="flex-1 min-w-0 h-8 px-2 rounded-md border border-sky-300 dark:border-sky-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 text-xs text-right"
        />
        <button
          type="button"
          data-testid="move-days-apply"
          disabled={busy || !movable || Boolean(blockedReason)}
          title={blockedReason || undefined}
          onClick={() => onMove(target)}
          className="shrink-0 h-8 px-3 rounded-md bg-sky-700 hover:bg-sky-800 text-white font-semibold disabled:bg-slate-200 disabled:text-slate-400 dark:disabled:bg-slate-700"
        >
          {busy ? 'מעביר…' : movable > 1 ? `העבר ${movable} ימים` : 'העבר'}
        </button>
      </div>

      {blockedReason ? (
        <p data-testid="move-days-blocked" className="text-amber-800 dark:text-amber-200">{blockedReason}</p>
      ) : target && !movable ? (
        <p className="text-sky-800 dark:text-sky-200">הימים שנבחרו כבר רשומים באתר הזה.</p>
      ) : target ? (
        <p className="text-sky-800 dark:text-sky-200">
          {toHere
            ? 'רק האתר משתנה: השעות יעברו מהדוח של האתר האחר לדוח הזה.'
            : 'רק האתר משתנה: השעות יעברו לדוח של האתר שנבחר, וכאן יופיע "עבד באתר אחר".'}
        </p>
      ) : null}
    </div>
  );
}
