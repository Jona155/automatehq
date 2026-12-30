import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
import { useSearchParams } from 'react-router-dom';
import MonthPicker from '../components/MonthPicker';
import FolderFiles, { SELECT_CLASS } from '../components/drive/FolderFiles';
import {
  CardLightbox,
  CardThumb,
  EmptyState,
  FolderTile,
  Grid,
  SectionTitle,
  monthTitle,
} from '../components/drive/DriveParts';
import type { ReportType } from '../api/siteReports';
import {
  downloadEmployeeMonthZip,
  downloadSiteMonthZip,
  downloadSiteReport,
  getEmployeeMonth,
  getEmployeeMonths,
  getSiteMonth,
  getSiteMonths,
  getDriveEmployees,
  getDriveSites,
  driveErrorMessage,
  uploadEmployeeFile,
  uploadSiteFile,
  type DriveCard,
  type DriveEmployee,
  type DriveEmployeeGroup,
  type DriveEmployeeMonth,
  type DriveEmployeeMonths,
  type DriveSite,
  type DriveSiteMonth,
  type DriveSiteMonths,
} from '../api/drive';
import { useDrive } from '../hooks/useDrive';
import { useToast } from '../hooks/useToast';
import { downloadBlobFile } from '../utils/fileDownload';

type Mode = 'sites' | 'employees';
type Notice = (message: string, type: 'success' | 'error' | 'info') => void;

const plural = (count: number, one: string, many: string) => (count === 1 ? one : `${count} ${many}`);

/** "3 כרטיסים · קובץ אחד", leaving out what there is none of. */
const materialText = (cards: number, files: number) => [
  cards ? plural(cards, 'כרטיס אחד', 'כרטיסים') : null,
  files ? plural(files, 'קובץ אחד', 'קבצים') : null,
].filter(Boolean).join(' · ');

/** Loads ``load()`` whenever ``key`` changes; ``data`` is null while loading. */
function useLoad<T>(key: string | null, load: () => Promise<T>) {
  const [state, setState] = useState<{ key: string | null; data: T | null; error: string | null }>({ key: null, data: null, error: null });
  useEffect(() => {
    if (key === null) return;
    let cancelled = false;
    setState({ key, data: null, error: null });
    load()
      .then((data) => { if (!cancelled) setState({ key, data, error: null }); })
      .catch(async (err) => {
        const message = await driveErrorMessage(err, 'הטעינה נכשלה');
        if (!cancelled) setState({ key, data: null, error: message });
      });
    return () => { cancelled = true; };
    // `load` is recreated each render; `key` captures what it depends on.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  const fresh = state.key === key;
  return {
    data: fresh ? state.data : null,
    error: fresh ? state.error : null,
    /** Loads again without clearing the screen; ignored if the user moved on meanwhile. */
    refresh: () => {
      load()
        .then((data) => setState((prev) => (prev.key === key ? { key, data, error: null } : prev)))
        .catch(() => {});
    },
  };
}

function Loading() {
  return <p className="text-sm text-slate-400 py-6">טוען…</p>;
}

function DownloadButton({ label, onClick, busy, testId }: { label: string; onClick: () => void; busy: boolean; testId?: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={busy}
      data-testid={testId}
      className="inline-flex items-center gap-1.5 h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-sm font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700 disabled:opacity-40 whitespace-nowrap"
    >
      <span className={`material-symbols-outlined text-[18px] ${busy ? 'animate-spin' : ''}`}>{busy ? 'progress_activity' : 'download'}</span>
      {label}
    </button>
  );
}

/** Runs a download, showing errors as toasts; returns [busyKey, run]. */
function useDownload(onNotice: Notice) {
  const [busy, setBusy] = useState<string | null>(null);
  const run = async (key: string, fetchBlob: () => Promise<Blob>, fileName: string) => {
    setBusy(key);
    try {
      downloadBlobFile(await fetchBlob(), fileName);
    } catch (err) {
      onNotice(await driveErrorMessage(err, 'ההורדה נכשלה'), 'error');
    } finally {
      setBusy(null);
    }
  };
  return [busy, run] as const;
}

// --- top level ---------------------------------------------------------------------------

function SitesRoot({ search, onOpen }: { search: string; onOpen: (site: DriveSite) => void }) {
  const { data, error } = useLoad('sites', getDriveSites);
  const shown = useMemo(() => {
    const term = search.trim().toLowerCase();
    return (data ?? []).filter((s) => !term || `${s.name} ${s.code ?? ''} ${s.contractor_name ?? ''}`.toLowerCase().includes(term));
  }, [data, search]);
  if (error) return <EmptyState icon="error" text={error} />;
  if (!data) return <Loading />;
  if (shown.length === 0) return <EmptyState icon="search_off" text={search ? 'לא נמצאו אתרים' : 'אין אתרים'} />;
  return (
    <Grid>
      {shown.map((site) => (
        <FolderTile
          key={site.id}
          testId="drive-site"
          title={site.name}
          muted={site.month_count === 0}
          subtitle={site.month_count === 0
            ? 'אין עדיין חומרים'
            : `${plural(site.month_count, 'חודש אחד', 'חודשים')} · ${materialText(site.card_count, site.file_count)}`}
          badge={!site.is_active ? <span className="text-[10px] rounded bg-slate-100 dark:bg-slate-700 px-1.5 py-0.5 text-slate-500">לא פעיל</span> : undefined}
          onOpen={() => onOpen(site)}
        />
      ))}
    </Grid>
  );
}

function EmployeesRoot({ search, onOpen }: { search: string; onOpen: (employee: DriveEmployee) => void }) {
  const [query, setQuery] = useState(search);
  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(search.trim()), 300);
    return () => window.clearTimeout(timer);
  }, [search]);
  const { data, error } = useLoad(`employees:${query}`, () => getDriveEmployees(query));
  if (error) return <EmptyState icon="error" text={error} />;
  if (!data) return <Loading />;
  if (data.employees.length === 0) {
    return <EmptyState icon="search_off" text={query ? 'לא נמצאו עובדים' : 'אין עובדים'} />;
  }
  return (
    <>
      {data.total > data.employees.length && (
        <p className="mb-3 text-xs text-slate-500">מוצגים {data.employees.length} מתוך {data.total} עובדים. חפשו לפי שם או מספר דרכון כדי לצמצם.</p>
      )}
      <Grid>
        {data.employees.map((employee) => (
          <FolderTile
            key={employee.id}
            testId="drive-employee"
            icon="folder_shared"
            accent="text-sky-400"
            title={employee.full_name}
            muted={employee.month_count === 0}
            subtitle={
              <>
                {employee.passport_id && <span dir="ltr">{employee.passport_id}</span>}
                {employee.passport_id && ' · '}
                {employee.month_count ? plural(employee.month_count, 'חודש אחד', 'חודשים') : 'אין עדיין חומרים'}
                {employee.site_name && <span className="block truncate">{employee.site_name}</span>}
              </>
            }
            onOpen={() => onOpen(employee)}
          />
        ))}
      </Grid>
    </>
  );
}

// --- by site ----------------------------------------------------------------------------

const currentMonth = () => {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`;
};

/** Opens any month's folder, including one that holds nothing yet; it is kept once a file is added to it. */
function AddMonth({ onOpen }: { onOpen: (month: string) => void }) {
  const [choosing, setChoosing] = useState(false);
  const [month, setMonth] = useState(currentMonth);
  if (!choosing) {
    return (
      <button
        type="button"
        data-testid="drive-add-month"
        onClick={() => setChoosing(true)}
        className="inline-flex items-center gap-1.5 h-9 px-3 rounded-lg bg-primary text-white text-sm font-semibold whitespace-nowrap"
      >
        <span className="material-symbols-outlined text-[18px]">create_new_folder</span>
        הוספת חודש
      </button>
    );
  }
  return (
    <div className="flex flex-wrap items-center gap-2">
      <MonthPicker value={month} onChange={setMonth} />
      <button
        type="button"
        data-testid="drive-open-month"
        onClick={() => onOpen(month)}
        className="h-9 px-3 rounded-lg bg-primary text-white text-sm font-semibold whitespace-nowrap"
      >
        פתיחת התיקייה
      </button>
      <button
        type="button"
        onClick={() => setChoosing(false)}
        className="h-9 px-3 rounded-lg text-sm font-semibold text-slate-500 hover:text-slate-800 dark:hover:text-slate-200"
      >
        ביטול
      </button>
    </div>
  );
}

function SiteMonths({ data, onOpen, readOnly }: { data: DriveSiteMonths; onOpen: (month: string) => void; readOnly: boolean }) {
  if (data.months.length === 0) {
    return (
      <EmptyState
        icon="folder_off"
        text={readOnly ? 'עדיין לא הועלו חומרים לאתר' : 'עדיין לא הועלו חומרים לאתר. לחצו על "הוספת חודש" כדי לפתוח תיקייה ולהוסיף קבצים.'}
      />
    );
  }
  return (
    <Grid>
      {data.months.map((m) => (
        <FolderTile
          key={m.month}
          testId="drive-month"
          title={monthTitle(m.month)}
          subtitle={[
            m.cards ? `${m.cards} כרטיסים` : null,
            m.employees ? `${m.employees} עובדים` : null,
            m.files ? plural(m.files, 'קובץ אחד', 'קבצים') : null,
          ].filter(Boolean).join(' · ')}
          onOpen={() => onOpen(m.month)}
        />
      ))}
    </Grid>
  );
}

function SiteMonthFolder({ data, onChanged, onOpenEmployee, onNotice, readOnly }: {
  data: DriveSiteMonth;
  readOnly: boolean;
  onChanged: () => void;
  onOpenEmployee: (employeeKey: string) => void;
  onNotice: Notice;
}) {
  const [busy, run] = useDownload(onNotice);
  const download = (type: ReportType, title: string) =>
    run(type, () => downloadSiteReport(data.site.id, data.month, type), `${title} - ${data.site.name} - ${data.month}.xlsx`);
  return (
    <div className="space-y-6">
      {data.reports.length > 0 && (
      <section>
        <SectionTitle icon="table_view">דוחות</SectionTitle>
        <Grid>
          {data.reports.map((report) => (
            <div key={report.type} className="rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 p-3">
              <span className="material-symbols-outlined text-emerald-600" style={{ fontSize: 44, fontVariationSettings: "'FILL' 1" }}>table_view</span>
              <div className="mt-1 font-semibold text-sm truncate">{report.title}.xlsx</div>
              <div className="text-xs text-slate-500">מעודכן לרגע ההורדה</div>
              <button
                type="button"
                data-testid={`drive-report-${report.type}`}
                onClick={() => { void download(report.type, report.title); }}
                disabled={busy !== null}
                className="mt-2 w-full h-7 rounded-md bg-primary/10 text-primary text-xs font-semibold inline-flex items-center justify-center gap-1 disabled:opacity-50"
              >
                <span className={`material-symbols-outlined text-[16px] ${busy === report.type ? 'animate-spin' : ''}`}>{busy === report.type ? 'progress_activity' : 'download'}</span>
                הורדה
              </button>
            </div>
          ))}
        </Grid>
      </section>
      )}

      <section>
        <SectionTitle icon="group">עובדים</SectionTitle>
        {data.employees.length === 0
          ? <p className="text-sm text-slate-400">אין חומרים של עובדים באתר בחודש זה.</p>
          : (
            <Grid>
              {data.employees.map((group) => (
                <FolderTile
                  key={group.employee_id ?? 'unassigned'}
                  testId="drive-site-employee"
                  icon="folder_shared"
                  accent="text-sky-400"
                  title={group.full_name ?? 'לא משויכים'}
                  subtitle={`${group.passport_id ? `${group.passport_id} · ` : ''}${materialText(group.cards.length, group.files.length)}`}
                  onOpen={() => onOpenEmployee(group.employee_id ?? 'unassigned')}
                />
              ))}
            </Grid>
          )}
      </section>

      <FolderFiles
        files={data.files}
        upload={(file, kind) => uploadSiteFile(data.site.id, data.month, file, kind)}
        onChanged={onChanged}
        emptyText={readOnly ? 'אין קבצים לאתר בחודש זה.' : 'אין קבצים. אפשר להוסיף כאן קבצי Excel, PDF ומסמכים נוספים לאתר בחודש זה.'}
        onNotice={onNotice}
        readOnly={readOnly}
      />
    </div>
  );
}

function CardsGrid({ cards, title, showSite }: { cards: DriveCard[]; title: string; showSite?: boolean }) {
  const [open, setOpen] = useState<number | null>(null);
  if (cards.length === 0) return <EmptyState icon="image_not_supported" text="התיקייה ריקה" />;
  return (
    <>
      <Grid wide>
        {cards.map((card, index) => <CardThumb key={card.id} card={card} showSite={showSite} onOpen={() => setOpen(index)} />)}
      </Grid>
      {open !== null && (
        <CardLightbox cards={cards} index={open} title={title} onIndex={setOpen} onClose={() => setOpen(null)} />
      )}
    </>
  );
}

const EMPLOYEE_FILES_EMPTY = 'אין קבצים. אפשר להוסיף כאן מסמכים וכרטיסי עבודה של העובד לחודש זה.';

/** One employee's cards and files in a site's month. */
function SiteEmployeeFolder({ data, employeeId, group, onChanged, onNotice, readOnly }: {
  data: DriveSiteMonth;
  employeeId: string | null;
  group: DriveEmployeeGroup | undefined;
  onChanged: () => void;
  onNotice: Notice;
  readOnly: boolean;
}) {
  const cards = group?.cards ?? [];
  return (
    <div className="space-y-6">
      {(cards.length > 0 || !employeeId) && <CardsGrid cards={cards} title={group?.full_name ?? 'כרטיס עבודה'} />}
      {employeeId && (
        <FolderFiles
          files={group?.files ?? []}
          upload={(file, kind) => uploadEmployeeFile(employeeId, data.month, data.site.id, file, kind)}
          onChanged={onChanged}
          emptyText={readOnly ? 'אין קבצים לעובד בחודש זה.' : EMPLOYEE_FILES_EMPTY}
          onNotice={onNotice}
          readOnly={readOnly}
        />
      )}
    </div>
  );
}

// --- by employee ------------------------------------------------------------------------

/** An employee's month: their cards and files from every site. A new file is filed under their current site unless another is chosen. */
function EmployeeMonthFolder({ data, onChanged, onNotice, readOnly }: {
  data: DriveEmployeeMonth;
  onChanged: () => void;
  onNotice: Notice;
  readOnly: boolean;
}) {
  const { data: sites } = useLoad(readOnly ? null : 'sites', getDriveSites);
  const [siteId, setSiteId] = useState(data.employee.site_id ?? '');
  return (
    <div className="space-y-6">
      {data.cards.length > 0 && <CardsGrid cards={data.cards} title={data.employee.full_name} showSite />}
      <FolderFiles
        files={data.files}
        upload={siteId ? (file, kind) => uploadEmployeeFile(data.employee.id, data.month, siteId, file, kind) : null}
        onChanged={onChanged}
        emptyText={readOnly ? 'אין קבצים לעובד בחודש זה.' : EMPLOYEE_FILES_EMPTY}
        showSite
        options={(
          <select
            value={siteId}
            onChange={(e) => setSiteId(e.target.value)}
            aria-label="אתר"
            data-testid="folder-file-site"
            className={SELECT_CLASS}
          >
            <option value="" disabled>{sites ? 'בחירת אתר' : 'טוען…'}</option>
            {/* The current site may be missing from the list: still loading, or closed and empty. */}
            {data.employee.site_id && !sites?.some((site) => site.id === data.employee.site_id) && (
              <option value={data.employee.site_id}>האתר הנוכחי</option>
            )}
            {(sites ?? []).map((site) => <option key={site.id} value={site.id}>{site.name}</option>)}
          </select>
        )}
        onNotice={onNotice}
        readOnly={readOnly}
      />
    </div>
  );
}

function EmployeeMonths({ data, onOpen, readOnly }: { data: DriveEmployeeMonths; onOpen: (month: string) => void; readOnly: boolean }) {
  if (data.months.length === 0) {
    return (
      <EmptyState
        icon="folder_off"
        text={readOnly ? 'עדיין אין חומרים לעובד' : 'עדיין אין חומרים לעובד. לחצו על "הוספת חודש" כדי לפתוח תיקייה ולהוסיף קבצים.'}
      />
    );
  }
  return (
    <Grid>
      {data.months.map((m) => (
        <FolderTile
          key={m.month}
          testId="drive-month"
          title={monthTitle(m.month)}
          subtitle={<>{materialText(m.cards, m.files)}<span className="block truncate">{m.sites.join(', ')}</span></>}
          onOpen={() => onOpen(m.month)}
        />
      ))}
    </Grid>
  );
}

// --- page ----------------------------------------------------------------------------------

/**
 * Drive — the organization's drive: every work card, the live site reports and
 * the files people add, browsed by site or by employee, then by month.
 */
export default function DrivePage() {
  const [params, setParams] = useSearchParams();
  const { showToast, ToastContainer } = useToast();
  const { can_see_reports: canSeeReports, can_edit: canEdit } = useDrive();

  const mode: Mode = params.get('by') === 'employees' ? 'employees' : 'sites';
  const search = params.get('q') ?? '';
  const siteId = mode === 'sites' ? params.get('site') : null;
  const employeeId = mode === 'employees' ? params.get('employee') : null;
  const monthParam = params.get('month');
  const month = monthParam && /^\d{4}-\d{2}$/.test(monthParam) ? monthParam : null;
  const folderEmployee = siteId && month ? params.get('emp') : null;

  const go = useCallback((next: Record<string, string | null>, replace = false) => {
    const merged = new URLSearchParams();
    const values = {
      by: mode === 'employees' ? 'employees' : null, q: search || null, site: siteId, employee: employeeId,
      month, emp: folderEmployee, ...next,
    };
    Object.entries(values).forEach(([key, value]) => { if (value) merged.set(key, value); });
    setParams(merged, { replace });
  }, [mode, search, siteId, employeeId, month, folderEmployee, setParams]);

  const siteMonths = useLoad(siteId ? `sm:${siteId}` : null, () => getSiteMonths(siteId!));
  const siteMonth = useLoad(siteId && month ? `smm:${siteId}:${month}` : null, () => getSiteMonth(siteId!, month!));
  const employeeMonths = useLoad(employeeId ? `em:${employeeId}` : null, () => getEmployeeMonths(employeeId!));
  const employeeMonth = useLoad(employeeId && month ? `emm:${employeeId}:${month}` : null, () => getEmployeeMonth(employeeId!, month!));
  const [busy, run] = useDownload(showToast);

  const siteChanged = () => { siteMonth.refresh(); siteMonths.refresh(); };
  const employeeChanged = () => { employeeMonth.refresh(); employeeMonths.refresh(); };

  const atRoot = !siteId && !employeeId;

  // --- breadcrumb ---
  const crumbs: { label: string; to: Record<string, string | null> | null }[] = [
    { label: mode === 'sites' ? 'אתרים' : 'עובדים', to: { site: null, employee: null, month: null, emp: null } },
  ];
  if (siteId) {
    crumbs.push({ label: siteMonths.data?.site.name ?? '…', to: { month: null, emp: null } });
  }
  if (employeeId) {
    crumbs.push({ label: employeeMonths.data?.employee.full_name ?? '…', to: { month: null } });
  }
  if (month) crumbs.push({ label: monthTitle(month), to: { emp: null } });
  const folderGroup = folderEmployee
    ? siteMonth.data?.employees.find((g) => (g.employee_id ?? 'unassigned') === folderEmployee)
    : undefined;
  if (folderEmployee) crumbs.push({ label: folderGroup?.full_name ?? (folderEmployee === 'unassigned' ? 'לא משויכים' : siteMonth.data ? 'עובד' : '…'), to: null });

  // --- folder actions ---
  let actions: ReactNode = null;
  if (canEdit && !month && (siteMonths.data || employeeMonths.data)) {
    actions = <AddMonth key={siteId ?? employeeId} onOpen={(m) => go({ month: m })} />;
  } else if (siteId && month && !folderEmployee && siteMonth.data) {
    const name = siteMonth.data.site.name;
    actions = (
      <DownloadButton
        label="הורדת התיקייה (ZIP)"
        testId="drive-zip"
        busy={busy === 'zip'}
        onClick={() => { void run('zip', () => downloadSiteMonthZip(siteId, month), `${name}_${month}.zip`); }}
      />
    );
  } else if (folderEmployee && folderEmployee !== 'unassigned') {
    actions = (
      <button
        type="button"
        onClick={() => setParams(new URLSearchParams({ by: 'employees', employee: folderEmployee }))}
        className="inline-flex items-center gap-1 h-9 px-3 rounded-lg text-sm font-semibold text-primary hover:bg-primary/5"
      >
        <span className="material-symbols-outlined text-[18px]">folder_shared</span>
        כל החודשים של העובד
      </button>
    );
  } else if (employeeId && month && employeeMonth.data) {
    const name = employeeMonth.data.employee.full_name;
    actions = (
      <DownloadButton
        label="הורדת התיקייה (ZIP)"
        testId="drive-zip"
        busy={busy === 'zip'}
        onClick={() => { void run('zip', () => downloadEmployeeMonthZip(employeeId, month), `${name}_${month}.zip`); }}
      />
    );
  }

  // --- body ---
  let body: ReactNode;
  const failed = (error: string | null) => (error ? <EmptyState icon="error" text={error} /> : <Loading />);
  if (atRoot) {
    body = mode === 'sites'
      ? <SitesRoot search={search} onOpen={(site) => go({ site: site.id, q: null })} />
      : <EmployeesRoot search={search} onOpen={(employee) => go({ employee: employee.id, q: null })} />;
  } else if (siteId && !month) {
    body = siteMonths.data ? <SiteMonths data={siteMonths.data} onOpen={(m) => go({ month: m })} readOnly={!canEdit} /> : failed(siteMonths.error);
  } else if (siteId && month && !folderEmployee) {
    body = siteMonth.data
      ? (
        <SiteMonthFolder
          data={siteMonth.data}
          onChanged={siteChanged}
          onOpenEmployee={(key) => go({ emp: key })}
          onNotice={showToast}
          readOnly={!canEdit}
        />
      )
      : failed(siteMonth.error);
  } else if (folderEmployee) {
    body = siteMonth.data
      ? (
        <SiteEmployeeFolder
          data={siteMonth.data}
          employeeId={folderEmployee === 'unassigned' ? null : folderEmployee}
          group={folderGroup}
          onChanged={siteChanged}
          onNotice={showToast}
          readOnly={!canEdit}
        />
      )
      : failed(siteMonth.error);
  } else if (employeeId && !month) {
    body = employeeMonths.data ? <EmployeeMonths data={employeeMonths.data} onOpen={(m) => go({ month: m })} readOnly={!canEdit} /> : failed(employeeMonths.error);
  } else {
    body = employeeMonth.data
      ? <EmployeeMonthFolder data={employeeMonth.data} onChanged={employeeChanged} onNotice={showToast} readOnly={!canEdit} />
      : failed(employeeMonth.error);
  }

  return (
    <div className="h-full min-h-0 flex flex-col bg-background-light dark:bg-background-dark" dir="rtl" data-testid="drive">
      <ToastContainer />
      <div className="shrink-0 border-b border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-4 py-3 flex flex-wrap items-center gap-3">
        <span className="w-10 h-10 grid place-items-center rounded-xl bg-violet-100 text-violet-700 dark:bg-violet-900/40 dark:text-violet-300">
          <span className="material-symbols-outlined" style={{ fontVariationSettings: "'FILL' 1" }}>cloud</span>
        </span>
        <div className="me-2">
          <h1 className="text-lg font-bold leading-6 text-slate-900 dark:text-white">Drive</h1>
          <p className="text-xs text-slate-500">
            {canSeeReports
              ? 'כל כרטיסי העבודה, הדוחות והקבצים של הארגון'
              : canEdit ? 'כרטיסי העבודה והקבצים של האתרים שלך' : 'כרטיסי העבודה והקבצים של הארגון · צפייה בלבד'}
          </p>
        </div>
        <div role="tablist" aria-label="תצוגה" className="inline-flex h-10 items-center rounded-xl border border-slate-200 dark:border-slate-700 p-1 bg-slate-50 dark:bg-slate-900">
          {([['sites', 'לפי אתרים', 'apartment'], ['employees', 'לפי עובדים', 'group']] as const).map(([key, label, icon]) => (
            <button
              key={key}
              role="tab"
              aria-selected={mode === key}
              data-testid={`drive-mode-${key}`}
              onClick={() => setParams(key === 'employees' ? new URLSearchParams({ by: 'employees' }) : new URLSearchParams())}
              className={`h-8 px-3 text-sm font-semibold rounded-lg inline-flex items-center gap-1.5 ${
                mode === key ? 'bg-white dark:bg-slate-700 text-primary shadow-sm' : 'text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
              }`}
            >
              <span className="material-symbols-outlined text-[18px]">{icon}</span>
              {label}
            </button>
          ))}
        </div>
        {atRoot && (
          <div className="relative flex-1 min-w-[14rem] max-w-md">
            <span className="material-symbols-outlined absolute start-2.5 top-1/2 -translate-y-1/2 text-[18px] text-slate-400">search</span>
            <input
              value={search}
              data-testid="drive-search"
              onChange={(event) => go({ q: event.target.value || null }, true)}
              placeholder={mode === 'sites' ? 'חיפוש אתר או קבלן…' : 'חיפוש עובד לפי שם או דרכון…'}
              className="w-full h-10 rounded-lg border border-slate-200 dark:border-slate-600 bg-slate-50 dark:bg-slate-900 ps-9 pe-3 text-sm"
            />
          </div>
        )}
      </div>

      <div className="flex-1 min-h-0 overflow-y-auto p-4">
        <div className="flex flex-wrap items-center gap-2 mb-4 min-h-9">
          <nav className="flex items-center gap-1 text-sm min-w-0 flex-wrap" aria-label="נתיב">
            <span className="material-symbols-outlined text-[18px] text-violet-500">cloud</span>
            {crumbs.map((crumb, index) => (
              <span key={index} className="inline-flex items-center gap-1">
                {index > 0 && <span className="material-symbols-outlined text-[16px] text-slate-300">chevron_left</span>}
                {crumb.to && index < crumbs.length - 1 ? (
                  <button type="button" onClick={() => go(crumb.to!)} className="text-slate-500 hover:text-primary hover:underline">
                    {crumb.label}
                  </button>
                ) : (
                  <span className="font-semibold text-slate-900 dark:text-white">{crumb.label}</span>
                )}
              </span>
            ))}
          </nav>
          <div className="ms-auto flex items-center gap-2">{actions}</div>
        </div>
        {body}
      </div>
    </div>
  );
}
