import { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import HubDrive, { type DrivePath } from '../components/payroll/HubDrive';
import { getHubOverview, hubErrorMessage, type HubOverview } from '../api/payrollHub';
import { useToast } from '../hooks/useToast';

/**
 * הכספת — the company's internal drive for finished payroll material: per
 * month, the released reports of each site, its work cards and any files
 * people add. Opens on the list of months.
 */
export default function VaultPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const { showToast, ToastContainer } = useToast();

  const monthParam = searchParams.get('month');
  const month = monthParam && /^\d{4}-\d{2}$/.test(monthParam) ? monthParam : null;
  const path: DrivePath = {
    root: month === null,
    siteId: searchParams.get('dsite') ?? undefined,
    folder: searchParams.get('dfolder') === 'cards' ? 'cards' : undefined,
    employee: searchParams.get('demp') ?? undefined,
  };

  const [overview, setOverview] = useState<HubOverview | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!month) return;
    let cancelled = false;
    setOverview(null);
    setError(null);
    getHubOverview(month)
      .then((value) => { if (!cancelled) setOverview(value); })
      .catch((err) => { if (!cancelled) setError(hubErrorMessage(err, 'טעינת הכספת נכשלה')); });
    return () => { cancelled = true; };
  }, [month]);

  const navigate = useCallback((next: DrivePath, nextMonth?: string) => {
    const params = new URLSearchParams();
    const target = next.root ? null : (nextMonth ?? month);
    if (target) params.set('month', target);
    if (!next.root && next.siteId) params.set('dsite', next.siteId);
    if (!next.root && next.folder) params.set('dfolder', next.folder);
    if (!next.root && next.employee) params.set('demp', next.employee);
    setSearchParams(params);
  }, [month, setSearchParams]);

  return (
    <div className="h-full min-h-0 flex flex-col bg-background-light dark:bg-background-dark" dir="rtl" data-testid="vault">
      <ToastContainer />
      <div className="shrink-0 border-b border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-4 py-3 flex flex-wrap items-center gap-3">
        <span className="w-10 h-10 grid place-items-center rounded-xl bg-violet-100 text-violet-700 dark:bg-violet-900/40 dark:text-violet-300">
          <span className="material-symbols-outlined" style={{ fontVariationSettings: "'FILL' 1" }}>inventory_2</span>
        </span>
        <div>
          <h1 className="text-lg font-bold leading-6 text-slate-900 dark:text-white">הכספת</h1>
          <p className="text-xs text-slate-500">כל החומר הסופי של החודש במקום אחד: דוחות, כרטיסי עבודה וקבצים</p>
        </div>
      </div>

      {error && <div className="m-4 rounded-lg border border-red-200 bg-red-50 text-red-800 px-3 py-2 text-sm">{error}</div>}

      <div className="flex-1 min-h-0 p-4">
        <HubDrive
          month={month ?? ''}
          sites={overview?.sites ?? []}
          sitesLoading={Boolean(month) && !overview}
          path={path}
          onNavigate={navigate}
          onNotice={showToast}
        />
      </div>
    </div>
  );
}
