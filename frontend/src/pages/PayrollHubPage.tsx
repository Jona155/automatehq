import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import MonthPicker from '../components/MonthPicker';
import LoadingIndicator from '../components/LoadingIndicator';
import ReportSheetView from '../components/payroll/ReportSheetView';
import NotesThread, { formatDateTime } from '../components/payroll/NotesThread';
import ReleasePanel from '../components/payroll/ReleasePanel';
import SendReportsDialog from '../components/payroll/SendReportsDialog';
import HubDrive, { CardLightbox, CardThumb, type DrivePath } from '../components/payroll/HubDrive';
import FolderFiles from '../components/payroll/FolderFiles';
import MessagesThread from '../components/payroll/MessagesThread';
import type { ReportType } from '../api/siteReports';
import {
  downloadHubReport,
  downloadHubZip,
  getHubOverview,
  getHubReport,
  getHubSite,
  hubErrorMessage,
  type HubCardGroup,
  type HubOverview,
  type HubReleasedReport,
  type HubSiteDetail,
} from '../api/payrollHub';
import { useAuth } from '../context/AuthContext';
import { usePayrollHub } from '../hooks/usePayrollHub';
import { useToast } from '../hooks/useToast';
import { downloadBlobFile } from '../utils/fileDownload';
import { getDefaultMonth } from '../utils/monthUtils';

const REPORT_LABELS: Record<ReportType, string> = { summary: 'סיכום', salary: 'שכר' };
type PanelTab = 'notes' | 'cards' | 'messages' | 'release';

const monthTitle = (month: string) => {
  const [year, monthNumber] = month.split('-').map(Number);
  return new Date(year, (monthNumber || 1) - 1, 1).toLocaleDateString('he-IL', { year: 'numeric', month: 'long' });
};

// --- report pane ---------------------------------------------------------------

interface ReportPaneProps {
  siteId: string;
  month: string;
  reportType: ReportType;
  onReportType: (type: ReportType) => void;
  version?: number;
  /** Shown before the type toggle (e.g. a site selector in compare mode). */
  leading?: ReactNode;
  onEmployeeSelect?: (employeeId: string | null) => void;
  onClose?: () => void;
  onNotice: (message: string, type: 'success' | 'error' | 'info') => void;
}

function ReportPane({
  siteId, month, reportType, onReportType, version, leading, onEmployeeSelect, onClose, onNotice,
}: ReportPaneProps) {
  const [report, setReport] = useState<HubReleasedReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [downloading, setDownloading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setReport(null);
    setError(null);
    getHubReport(siteId, month, reportType, version)
      .then((value) => { if (!cancelled) setReport(value); })
      .catch((err) => { if (!cancelled) setError(hubErrorMessage(err, 'טעינת הדוח נכשלה')); });
    return () => { cancelled = true; };
  }, [siteId, month, reportType, version]);

  const download = async () => {
    setDownloading(true);
    try {
      const blob = await downloadHubReport(siteId, month, reportType, version);
      downloadBlobFile(blob, report?.filename ?? `${reportType}_${month}.xlsx`);
    } catch (err) {
      onNotice(hubErrorMessage(err, 'ההורדה נכשלה'), 'error');
    } finally {
      setDownloading(false);
    }
  };

  return (
    <div className="flex-1 min-w-0 min-h-0 flex flex-col rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/50 dark:bg-slate-900/40 p-3" data-testid="report-pane">
      <div className="shrink-0 flex flex-wrap items-center gap-2 mb-2">
        {leading}
        <div role="tablist" className="inline-flex h-9 items-center rounded-lg border border-slate-200 dark:border-slate-700 p-0.5 bg-white dark:bg-slate-800">
          {(['summary', 'salary'] as ReportType[]).map((type) => (
            <button
              key={type}
              role="tab"
              aria-selected={reportType === type}
              data-testid={`hub-report-type-${type}`}
              onClick={() => onReportType(type)}
              className={`h-8 px-3 text-sm font-semibold rounded-md ${
                reportType === type ? 'bg-primary/10 text-primary' : 'text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
              }`}
            >
              {REPORT_LABELS[type]}
            </button>
          ))}
        </div>
        {report && (
          <span className="text-xs text-slate-500">
            גרסה {report.release.version} · שוחרר {formatDateTime(report.release.released_at)}
          </span>
        )}
        <div className="ms-auto flex items-center gap-1">
          <button
            type="button"
            onClick={() => { void download(); }}
            disabled={!report || downloading}
            title="הורדת הדוח כקובץ Excel"
            className="inline-flex items-center gap-1 h-8 px-2.5 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs font-semibold disabled:opacity-40"
          >
            <span className={`material-symbols-outlined text-[16px] ${downloading ? 'animate-spin' : ''}`}>{downloading ? 'progress_activity' : 'download'}</span>
            XLSX
          </button>
          {onClose && (
            <button type="button" onClick={onClose} title="סגירת ההשוואה" className="w-8 h-8 grid place-items-center rounded-md hover:bg-slate-100 dark:hover:bg-slate-700">
              <span className="material-symbols-outlined text-[18px]">close</span>
            </button>
          )}
        </div>
      </div>
      <div className="flex-1 min-h-0">
        {error && (
          <div className="h-full grid place-items-center text-center text-slate-500">
            <div>
              <span className="material-symbols-outlined text-3xl">description</span>
              <p className="mt-1 text-sm">{error}</p>
            </div>
          </div>
        )}
        {!error && !report && <div className="h-full grid place-items-center"><LoadingIndicator title="טוען דוח…" subtitle="" /></div>}
        {report && (
          <ReportSheetView
            model={report.model}
            sheetKey={`${siteId}|${month}|${reportType}|${report.release.version}`}
            onEmployeeSelect={onEmployeeSelect}
          />
        )}
      </div>
    </div>
  );
}

// --- side panel: cards ---------------------------------------------------------

function CardsList({ groups, focusEmployeeId }: { groups: HubCardGroup[]; focusEmployeeId: string | null }) {
  const [lightbox, setLightbox] = useState<{ group: HubCardGroup; index: number } | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const ordered = useMemo(() => {
    if (!focusEmployeeId) return groups;
    const focus = groups.filter((g) => g.employee_id === focusEmployeeId);
    return [...focus, ...groups.filter((g) => g.employee_id !== focusEmployeeId)];
  }, [groups, focusEmployeeId]);

  useEffect(() => {
    if (focusEmployeeId && groups.some((g) => g.employee_id === focusEmployeeId)) setOpen(focusEmployeeId);
  }, [focusEmployeeId, groups]);

  if (groups.length === 0) {
    return <p className="text-center text-sm text-slate-400 py-8">אין כרטיסי עבודה לאתר בחודש זה</p>;
  }
  return (
    <div className="space-y-1.5">
      {ordered.map((group) => {
        const key = group.employee_id ?? 'unassigned';
        const isOpen = open === key;
        return (
          <div key={key} className={`rounded-lg border ${group.employee_id === focusEmployeeId ? 'border-sky-300 dark:border-sky-700' : 'border-slate-200 dark:border-slate-700'} bg-white dark:bg-slate-800`}>
            <button type="button" onClick={() => setOpen(isOpen ? null : key)} className="w-full flex items-center gap-2 px-2.5 py-2 text-sm text-start">
              <span className="material-symbols-outlined text-[18px] text-sky-500">folder_shared</span>
              <span className="flex-1 min-w-0 truncate font-semibold">{group.full_name ?? 'לא משויכים'}</span>
              <span className="text-xs text-slate-500">{group.cards.length}</span>
              <span className={`material-symbols-outlined text-[16px] text-slate-400 transition-transform ${isOpen ? '' : '-rotate-90'}`}>expand_more</span>
            </button>
            {isOpen && (
              <div className="grid grid-cols-2 gap-2 px-2.5 pb-2.5">
                {group.cards.map((card, index) => (
                  <CardThumb key={card.id} card={card} onOpen={() => setLightbox({ group, index })} />
                ))}
              </div>
            )}
          </div>
        );
      })}
      {lightbox && (
        <CardLightbox
          cards={lightbox.group.cards}
          index={lightbox.index}
          title={lightbox.group.full_name ?? 'כרטיס עבודה'}
          onIndex={(index) => setLightbox({ ...lightbox, index })}
          onClose={() => setLightbox(null)}
        />
      )}
    </div>
  );
}

// --- page ----------------------------------------------------------------------

export default function PayrollHubPage() {
  const { businessCode = '' } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const { business, selectedBusiness } = useAuth();
  const hub = usePayrollHub();
  const isAdmin = hub.can_release;
  const { showToast, ToastContainer } = useToast();

  const monthParam = searchParams.get('month');
  const month = monthParam && /^\d{4}-\d{2}$/.test(monthParam) ? monthParam : getDefaultMonth();
  const tab = searchParams.get('tab') === 'drive' ? 'drive' : 'reports';
  const siteId = searchParams.get('site') ?? '';
  const reportType: ReportType = searchParams.get('type') === 'salary' ? 'salary' : 'summary';
  const compareId = searchParams.get('compare') ?? '';
  const compareType: ReportType = searchParams.get('ctype') === 'salary' ? 'salary' : 'summary';
  const versionParam = Number(searchParams.get('version')) || undefined;
  const drivePath: DrivePath = {
    root: searchParams.get('droot') === '1',
    siteId: searchParams.get('dsite') ?? undefined,
    folder: searchParams.get('dfolder') === 'cards' ? 'cards' : undefined,
    employee: searchParams.get('demp') ?? undefined,
  };

  const updateParams = useCallback((changes: Record<string, string | null>, replace = false) => {
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev);
      Object.entries(changes).forEach(([key, value]) => {
        if (value === null || value === '') next.delete(key);
        else next.set(key, value);
      });
      return next;
    }, { replace });
  }, [setSearchParams]);

  const [overview, setOverview] = useState<HubOverview | null>(null);
  const [overviewError, setOverviewError] = useState<string | null>(null);
  const [overviewTick, setOverviewTick] = useState(0);
  const [detail, setDetail] = useState<HubSiteDetail | null>(null);
  const [detailTick, setDetailTick] = useState(0);
  const [panel, setPanel] = useState<PanelTab>('notes');
  const [focusEmployee, setFocusEmployee] = useState<string | null>(null);
  const [filter, setFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState<'all' | 'released' | 'pending'>('all');
  const [panelOpen, setPanelOpen] = useState(true);
  const [sendOpen, setSendOpen] = useState(false);
  const [zipBusy, setZipBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setOverviewError(null);
    getHubOverview(month)
      .then((value) => { if (!cancelled) setOverview(value); })
      .catch((err) => { if (!cancelled) setOverviewError(hubErrorMessage(err, 'טעינת מרכז השכר נכשלה')); });
    return () => { cancelled = true; };
  }, [month, overviewTick]);

  // Pick a site when none is chosen (first released one).
  useEffect(() => {
    if (!overview || tab !== 'reports') return;
    if (siteId && overview.sites.some((s) => s.id === siteId)) return;
    const first = overview.sites.find((s) => s.release) ?? overview.sites[0];
    if (first) updateParams({ site: first.id, version: null }, true);
  }, [overview, siteId, tab, updateParams]);

  useEffect(() => {
    if (!siteId) {
      setDetail(null);
      return;
    }
    let cancelled = false;
    getHubSite(siteId, month)
      .then((value) => { if (!cancelled) setDetail(value); })
      .catch(() => { if (!cancelled) setDetail(null); });
    return () => { cancelled = true; };
  }, [siteId, month, detailTick]);

  useEffect(() => { setFocusEmployee(null); }, [siteId, month]);

  const sites = overview?.sites ?? [];
  const selected = sites.find((s) => s.id === siteId);
  const releasedSites = sites.filter((s) => s.release);
  const visibleSites = useMemo(() => {
    const term = filter.trim().toLowerCase();
    return sites
      .filter((s) => !term || `${s.name} ${s.contractor_name ?? ''}`.toLowerCase().includes(term))
      .filter((s) => statusFilter === 'all' || (statusFilter === 'released') === Boolean(s.release))
      // Released sites first: they are what payroll works on.
      .sort((a, b) => Number(Boolean(b.release)) - Number(Boolean(a.release)));
  }, [sites, filter, statusFilter]);
  const comparing = Boolean(selected?.release && compareId && releasedSites.some((s) => s.id === compareId));
  const detailReady = detail && detail.site.id === siteId && detail.processing_month.slice(0, 7) === month;
  const businessName = selectedBusiness?.name || business?.name || '';

  const refreshAll = () => {
    setOverviewTick((t) => t + 1);
    setDetailTick((t) => t + 1);
  };

  const downloadMonth = async () => {
    setZipBusy(true);
    try {
      downloadBlobFile(await downloadHubZip(month), `payroll_${month}.zip`);
    } catch (err) {
      showToast(hubErrorMessage(err, 'ההורדה נכשלה'), 'error');
    } finally {
      setZipBusy(false);
    }
  };

  const panelTabs: { key: PanelTab; label: string; icon: string; count?: number }[] = [
    { key: 'notes', label: 'הערות', icon: 'forum', count: detailReady ? detail.notes.length : undefined },
    { key: 'cards', label: 'קבצים', icon: 'photo_library', count: detailReady ? detail.cards.reduce((n, g) => n + g.cards.length, 0) + detail.files.length : undefined },
    { key: 'messages', label: 'הודעות', icon: 'outgoing_mail', count: detailReady ? detail.messages.length : undefined },
    ...(isAdmin ? [{ key: 'release' as PanelTab, label: 'שחרור', icon: 'send_and_archive' }] : []),
  ];

  const compareSelector = (
    <select
      aria-label="אתר להשוואה"
      value={compareId}
      onChange={(e) => updateParams({ compare: e.target.value })}
      className="h-9 max-w-[14rem] rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-2 text-sm font-semibold"
    >
      {releasedSites.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
    </select>
  );

  return (
    <div className="h-full min-h-0 flex flex-col bg-background-light dark:bg-background-dark" dir="rtl" data-testid="payroll-hub">
      <ToastContainer />
      {/* Header */}
      <div className="shrink-0 border-b border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-4 py-2.5 flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className="flex items-center gap-2">
          <span className="w-9 h-9 grid place-items-center rounded-lg bg-violet-100 text-violet-700 dark:bg-violet-900/40 dark:text-violet-300">
            <span className="material-symbols-outlined">account_balance</span>
          </span>
          <div>
            <div className="text-base font-bold leading-5 text-slate-900 dark:text-white">מרכז שכר</div>
            <div className="text-[11px] text-slate-500">
              {overview ? `${overview.released_count} אתרים שוחררו לשכר${isAdmin ? ` מתוך ${overview.site_count}` : ''}` : '…'}
            </div>
          </div>
        </div>
        <MonthPicker value={month} onChange={(value) => updateParams({ month: value, version: null, droot: null, dsite: null, dfolder: null, demp: null })} />
        <div role="tablist" className="inline-flex h-11 items-center rounded-xl border border-slate-200 dark:border-slate-700 p-1 bg-slate-50 dark:bg-slate-900">
          {([['reports', 'דוחות', 'table_view'], ['drive', 'תיקיות', 'folder_open']] as const).map(([key, label, icon]) => (
            <button
              key={key}
              role="tab"
              aria-selected={tab === key}
              data-testid={`hub-tab-${key}`}
              onClick={() => updateParams({ tab: key === 'reports' ? null : key })}
              className={`h-9 px-4 text-sm font-semibold rounded-lg inline-flex items-center gap-1.5 ${
                tab === key ? 'bg-white dark:bg-slate-700 text-primary shadow-sm' : 'text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
              }`}
            >
              <span className="material-symbols-outlined text-[18px]">{icon}</span>
              {label}
            </button>
          ))}
        </div>
        <div className="ms-auto flex items-center gap-2">
          <button
            type="button"
            onClick={() => { void downloadMonth(); }}
            disabled={zipBusy || releasedSites.length === 0}
            data-testid="hub-download-month"
            title="כל הדוחות וכרטיסי העבודה של האתרים ששוחררו בחודש, בתיקיות"
            className="inline-flex items-center gap-1.5 h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 text-sm font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700 disabled:opacity-40"
          >
            <span className={`material-symbols-outlined text-[18px] ${zipBusy ? 'animate-spin' : ''}`}>{zipBusy ? 'progress_activity' : 'folder_zip'}</span>
            הורדת החודש
          </button>
        </div>
      </div>

      {overviewError && (
        <div className="m-4 rounded-lg border border-red-200 bg-red-50 text-red-800 px-3 py-2 text-sm">{overviewError}</div>
      )}

      {tab === 'drive' && (
        <div className="flex-1 min-h-0 p-4">
          <HubDrive
            month={month}
            sites={sites}
            sitesLoading={!overview}
            path={drivePath}
            onNavigate={(path, nextMonth) => updateParams({
              droot: path.root ? '1' : null,
              dsite: path.siteId ?? null,
              dfolder: path.folder ?? null,
              demp: path.employee ?? null,
              ...(nextMonth ? { month: nextMonth } : {}),
            })}
            onOpenReport={(id, type) => updateParams({ tab: null, site: id, type, version: null })}
            onNotice={showToast}
          />
        </div>
      )}

      {tab === 'reports' && (
        <div className="flex-1 min-h-0 flex gap-3 p-3">
          {/* Sites */}
          <aside className={`w-64 shrink-0 min-h-0 flex-col rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 ${comparing ? 'hidden' : 'flex'}`} data-testid="hub-sites">
            <div className="shrink-0 p-2 border-b border-slate-100 dark:border-slate-700">
              <input
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
                placeholder="חיפוש אתר או קבלן…"
                className="w-full h-8 rounded-md border border-slate-200 dark:border-slate-600 bg-slate-50 dark:bg-slate-900 px-2 text-sm"
              />
              {isAdmin && (
                <div className="mt-2 flex gap-1 text-[11px] font-semibold">
                  {([['all', 'הכול', sites.length], ['released', 'שוחררו', releasedSites.length], ['pending', 'ממתינים', sites.length - releasedSites.length]] as const).map(([key, label, count]) => (
                    <button
                      key={key}
                      type="button"
                      onClick={() => setStatusFilter(key)}
                      className={`flex-1 h-6 rounded-md ${statusFilter === key ? 'bg-primary/10 text-primary' : 'text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-700'}`}
                    >
                      {label} {count}
                    </button>
                  ))}
                </div>
              )}
            </div>
            <div className="flex-1 min-h-0 overflow-y-auto p-1.5 space-y-0.5">
              {!overview && <p className="text-center text-sm text-slate-400 py-6">טוען…</p>}
              {overview && sites.length === 0 && (
                <div className="text-center text-slate-400 py-10 px-3">
                  <span className="material-symbols-outlined text-3xl">inbox</span>
                  <p className="text-sm mt-1">{isAdmin ? 'אין אתרים פעילים' : `לא שוחררו עדיין דוחות לחודש ${monthTitle(month)}`}</p>
                </div>
              )}
              {visibleSites.map((s) => {
                const active = s.id === siteId;
                return (
                  <button
                    key={s.id}
                    type="button"
                    data-testid="hub-site-row"
                    onClick={() => updateParams({ site: s.id, version: null })}
                    className={`w-full text-start rounded-lg px-2.5 py-2 ${active ? 'bg-primary/10' : 'hover:bg-slate-50 dark:hover:bg-slate-700/50'}`}
                  >
                    <div className="flex items-center gap-1.5">
                      <span
                        className={`w-2 h-2 rounded-full shrink-0 ${s.release ? 'bg-emerald-500' : 'bg-slate-300 dark:bg-slate-600'}`}
                        title={s.release ? `שוחרר · גרסה ${s.release.version}` : 'טרם שוחרר'}
                      />
                      <span className={`flex-1 min-w-0 truncate text-sm ${active ? 'font-bold text-primary' : 'font-semibold text-slate-800 dark:text-slate-100'}`}>{s.name}</span>
                      {s.release && s.release.version > 1 && <span className="text-[10px] text-slate-400">v{s.release.version}</span>}
                    </div>
                    <div className="mt-0.5 ms-3.5 flex items-center gap-2 text-[11px] text-slate-500">
                      {s.contractor_name && <span className="truncate max-w-[7rem]">{s.contractor_name}</span>}
                      {s.note_count > 0 && <span className="inline-flex items-center gap-0.5"><span className="material-symbols-outlined text-[12px]">forum</span>{s.note_count}</span>}
                      {s.card_count > 0 && <span className="inline-flex items-center gap-0.5"><span className="material-symbols-outlined text-[12px]">image</span>{s.card_count}</span>}
                      {s.message_count - s.reply_count > 0 && <span className="inline-flex items-center gap-0.5"><span className="material-symbols-outlined text-[12px]">send</span>{s.message_count - s.reply_count}</span>}
                      {s.reply_count > 0 && <span className="inline-flex items-center gap-0.5 rounded-full bg-emerald-50 dark:bg-emerald-900/30 text-emerald-700 dark:text-emerald-300 px-1.5 font-semibold" title="תשובות מהקבלן"><span className="material-symbols-outlined text-[12px]">reply</span>{s.reply_count}</span>}
                      {s.file_count > 0 && <span className="inline-flex items-center gap-0.5"><span className="material-symbols-outlined text-[12px]">attach_file</span>{s.file_count}</span>}
                    </div>
                  </button>
                );
              })}
            </div>
          </aside>

          {/* Reports */}
          <div className="flex-1 min-w-0 min-h-0 flex flex-col">
            {selected && (
              <div className="shrink-0 flex flex-wrap items-center gap-2 mb-2">
                <h2 className="text-lg font-bold text-slate-900 dark:text-white">{selected.name}</h2>
                {selected.release ? (
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300 px-2 py-0.5 text-xs font-semibold">
                    <span className="material-symbols-outlined text-[14px]">verified</span>
                    שוחרר לשכר
                  </span>
                ) : (
                  <span className="rounded-full bg-slate-100 dark:bg-slate-700 text-slate-600 dark:text-slate-300 px-2 py-0.5 text-xs font-semibold">טרם שוחרר</span>
                )}
                {detailReady && detail.history.length > 1 && selected.release && (
                  <select
                    aria-label="גרסה"
                    value={versionParam ?? ''}
                    onChange={(e) => updateParams({ version: e.target.value || null })}
                    className="h-8 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-2 text-xs"
                  >
                    <option value="">גרסה אחרונה</option>
                    {detail.history.filter((h) => !h.withdrawn_at || isAdmin).map((h) => (
                      <option key={h.id} value={h.version}>
                        גרסה {h.version} · {formatDateTime(h.released_at)}{h.withdrawn_at ? ' (בוטלה)' : ''}
                      </option>
                    ))}
                  </select>
                )}
                <div className="ms-auto flex items-center gap-2">
                  {isAdmin && (
                    <Link
                      to={`/${businessCode}/sites/${selected.id}/reports?month=${month}&type=${reportType}`}
                      className="inline-flex items-center gap-1 h-9 px-3 rounded-lg text-sm font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700"
                    >
                      <span className="material-symbols-outlined text-[18px]">edit_square</span>
                      לעורך הדוחות
                    </Link>
                  )}
                  {selected.release && releasedSites.length > 1 && (
                    <button
                      type="button"
                      data-testid="hub-compare-toggle"
                      aria-pressed={Boolean(compareId)}
                      onClick={() => updateParams({ compare: compareId ? null : (releasedSites.find((s) => s.id !== siteId)?.id ?? null) })}
                      className={`inline-flex items-center gap-1.5 h-9 px-3 rounded-lg border text-sm font-semibold ${
                        compareId ? 'border-primary bg-primary/10 text-primary' : 'border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700'
                      }`}
                    >
                      <span className="material-symbols-outlined text-[18px]">splitscreen_right</span>
                      השוואה
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => setPanelOpen((open) => !open)}
                    aria-pressed={panelOpen}
                    title={panelOpen ? 'הסתרת חלונית ההערות' : 'הצגת הערות, כרטיסים והודעות'}
                    className={`w-9 h-9 grid place-items-center rounded-lg border ${panelOpen ? 'border-primary/40 text-primary bg-primary/5' : 'border-slate-200 dark:border-slate-700 text-slate-500'}`}
                  >
                    <span className="material-symbols-outlined text-[20px]">{panelOpen ? 'right_panel_close' : 'right_panel_open'}</span>
                  </button>
                  {selected.release && detailReady && detail.release && (
                    <button
                      type="button"
                      data-testid="hub-send"
                      onClick={() => setSendOpen(true)}
                      className="inline-flex items-center gap-1.5 h-9 px-3 rounded-lg bg-primary text-white text-sm font-semibold hover:bg-primary/90"
                    >
                      <span className="material-symbols-outlined text-[18px]">send</span>
                      שליחה לקבלן
                    </button>
                  )}
                </div>
              </div>
            )}

            <div className="flex-1 min-h-0 flex gap-3">
              {selected?.release && (
                <ReportPane
                  siteId={selected.id}
                  month={month}
                  reportType={reportType}
                  version={versionParam}
                  onReportType={(type) => updateParams({ type: type === 'summary' ? null : type })}
                  onEmployeeSelect={setFocusEmployee}
                  onNotice={showToast}
                  leading={comparing ? (
                    <select
                      aria-label="אתר"
                      value={siteId}
                      onChange={(e) => updateParams({ site: e.target.value, version: null })}
                      className="h-9 max-w-[14rem] rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-2 text-sm font-semibold"
                    >
                      {releasedSites.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                    </select>
                  ) : undefined}
                />
              )}
              {comparing && (
                <ReportPane
                  siteId={compareId}
                  month={month}
                  reportType={compareType}
                  onReportType={(type) => updateParams({ ctype: type === 'summary' ? null : type })}
                  leading={compareSelector}
                  onClose={() => updateParams({ compare: null, ctype: null })}
                  onNotice={showToast}
                />
              )}
              {selected && !selected.release && (
                <div className="flex-1 grid place-items-center rounded-xl border border-dashed border-slate-300 dark:border-slate-600">
                  <div className="max-w-sm text-center space-y-3 p-6">
                    <span className="material-symbols-outlined text-4xl text-slate-400">lock_open</span>
                    <p className="font-semibold text-slate-700 dark:text-slate-200">הדוחות של {selected.name} לחודש זה טרם שוחררו לשכר</p>
                    <p className="text-sm text-slate-500">בדקו את הדוח בעורך הדוחות ושחררו אותו כשהוא סופי. חשב/ת השכר יראו את הדוחות בדיוק כפי שהיו ברגע השחרור.</p>
                    {isAdmin && (
                      <div className="text-start pt-2">
                        <ReleasePanel siteId={selected.id} month={month} onChanged={refreshAll} />
                      </div>
                    )}
                  </div>
                </div>
              )}
              {!selected && overview && sites.length > 0 && (
                <div className="flex-1 grid place-items-center text-slate-400 text-sm">בחרו אתר מהרשימה</div>
              )}
            </div>
          </div>

          {/* Side panel */}
          {selected && panelOpen && (
            <aside className="w-80 shrink-0 min-h-0 flex flex-col rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800" data-testid="hub-panel">
              <div className="shrink-0 flex border-b border-slate-100 dark:border-slate-700 px-1">
                {panelTabs.map((t) => (
                  <button
                    key={t.key}
                    type="button"
                    data-testid={`hub-panel-${t.key}`}
                    onClick={() => setPanel(t.key)}
                    className={`flex-1 inline-flex items-center justify-center gap-1 h-10 text-xs font-semibold border-b-2 ${
                      panel === t.key ? 'border-primary text-primary' : 'border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
                    }`}
                  >
                    <span className="material-symbols-outlined text-[16px]">{t.icon}</span>
                    {t.label}
                    {t.count ? <span className="text-[10px] rounded-full bg-slate-100 dark:bg-slate-700 px-1.5">{t.count}</span> : null}
                  </button>
                ))}
              </div>
              <div className="flex-1 min-h-0 overflow-y-auto p-3">
                {!detailReady && <p className="text-center text-sm text-slate-400 py-6">טוען…</p>}
                {detailReady && panel === 'notes' && (
                  <NotesThread
                    siteId={detail.site.id}
                    month={month}
                    employees={detail.employees}
                    initialNotes={detail.notes}
                    focusEmployeeId={focusEmployee}
                    onChange={(notes) => {
                      setDetail({ ...detail, notes });
                      setOverview((prev) => prev && {
                        ...prev,
                        sites: prev.sites.map((s) => (s.id === detail.site.id ? { ...s, note_count: notes.length } : s)),
                      });
                    }}
                    emptyText={isAdmin ? 'אין עדיין הערות. כתבו לחשב/ת השכר מה חשוב לדעת על האתר או על עובד.' : 'אין הערות על האתר בחודש זה'}
                  />
                )}
                {detailReady && panel === 'cards' && (
                  <div className="space-y-3">
                    <CardsList groups={detail.cards} focusEmployeeId={focusEmployee} />
                    <FolderFiles
                      month={month}
                      siteId={detail.site.id}
                      initialFiles={detail.files}
                      title="קבצים נוספים לאתר"
                      onNotice={showToast}
                      onChange={(files) => setDetail({ ...detail, files })}
                    />
                  </div>
                )}
                {detailReady && panel === 'messages' && (
                  <MessagesThread
                    siteId={detail.site.id}
                    month={month}
                    messages={detail.messages}
                    contacts={detail.contacts}
                    onMessages={(messages) => {
                      setDetail({ ...detail, messages });
                      setOverviewTick((t) => t + 1);
                    }}
                    onNotice={showToast}
                    onSend={detail.release ? () => setSendOpen(true) : undefined}
                  />
                )}
                {detailReady && panel === 'release' && isAdmin && (
                  <div className="space-y-4">
                    <ReleasePanel siteId={detail.site.id} month={month} onChanged={refreshAll} />
                    {detail.history.length > 0 && (
                      <div>
                        <div className="text-xs font-semibold text-slate-500 mb-1.5">היסטוריית שחרורים</div>
                        <ol className="space-y-1.5">
                          {detail.history.map((h) => (
                            <li key={h.id} className="text-xs rounded-md border border-slate-200 dark:border-slate-700 px-2 py-1.5">
                              <div className="flex items-center gap-1">
                                <span className="font-semibold">גרסה {h.version}</span>
                                {h.withdrawn_at && <span className="text-red-600">· בוטלה</span>}
                                <span className="ms-auto text-slate-500">{formatDateTime(h.released_at)}</span>
                              </div>
                              <div className="text-slate-500">{h.released_by ?? ''} · {h.employee_count} עובדים</div>
                              {h.note && <div className="mt-0.5 whitespace-pre-wrap">{h.note}</div>}
                            </li>
                          ))}
                        </ol>
                      </div>
                    )}
                  </div>
                )}
              </div>
            </aside>
          )}
        </div>
      )}

      {sendOpen && detailReady && detail.release && (
        <SendReportsDialog
          isOpen={sendOpen}
          onClose={() => setSendOpen(false)}
          siteId={detail.site.id}
          siteName={detail.site.name}
          month={month}
          release={detail.release}
          contacts={detail.contacts}
          businessName={businessName}
          onSent={(messages, ok, message) => {
            showToast(message, ok ? 'success' : 'error');
            if (ok) {
              setDetail({ ...detail, messages });
              setPanel('messages');
            } else {
              setDetailTick((t) => t + 1);
            }
            setOverviewTick((t) => t + 1);
          }}
        />
      )}
    </div>
  );
}
