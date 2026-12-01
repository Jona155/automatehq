import { useEffect, useMemo, useState, type ReactNode } from 'react';
import ImageZoomViewer from '../ImageZoomViewer';
import type { ReportType } from '../../api/siteReports';
import {
  downloadHubReport,
  downloadHubZip,
  getHubCardFile,
  getHubMonths,
  getHubSite,
  hubErrorMessage,
  type HubCard,
  type HubCardGroup,
  type HubMonth,
  type HubSiteDetail,
  type HubSiteRow,
} from '../../api/payrollHub';
import { downloadBlobFile } from '../../utils/fileDownload';
import FolderFiles from './FolderFiles';

export interface DrivePath {
  /** Show every month (the drive root) instead of the current month's sites. */
  root?: boolean;
  siteId?: string;
  folder?: 'cards';
  /** Employee id, or 'unassigned'. */
  employee?: string;
}

interface HubDriveProps {
  month: string;
  sites: HubSiteRow[];
  sitesLoading: boolean;
  path: DrivePath;
  onNavigate: (path: DrivePath, month?: string) => void;
  onOpenReport: (siteId: string, type: ReportType) => void;
  onNotice: (message: string, type: 'success' | 'error' | 'info') => void;
}

const monthTitle = (month: string) => {
  const [year, monthNumber] = month.split('-').map(Number);
  return new Date(year, (monthNumber || 1) - 1, 1).toLocaleDateString('he-IL', { year: 'numeric', month: 'long' });
};

const formatSize = (bytes: number) =>
  bytes > 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;

function FolderTile({ icon = 'folder', title, subtitle, onOpen, accent, testId }: {
  icon?: string; title: string; subtitle?: ReactNode; onOpen: () => void; accent?: string; testId?: string;
}) {
  return (
    <button
      type="button"
      data-testid={testId}
      onDoubleClick={onOpen}
      onClick={onOpen}
      className="group text-start rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 p-3 hover:border-primary/50 hover:shadow-sm transition"
    >
      <span className={`material-symbols-outlined ${accent ?? 'text-amber-400'}`} style={{ fontSize: 48, fontVariationSettings: "'FILL' 1" }}>{icon}</span>
      <div className="mt-1 font-semibold text-sm text-slate-900 dark:text-white truncate">{title}</div>
      {subtitle && <div className="text-xs text-slate-500 dark:text-slate-400 truncate">{subtitle}</div>}
    </button>
  );
}

export function CardThumb({ card, onOpen }: { card: HubCard; onOpen: () => void }) {
  const [src, setSrc] = useState<string | null>(null);
  const isImage = card.content_type.startsWith('image/');
  useEffect(() => {
    if (!isImage) return;
    let url: string | null = null;
    let cancelled = false;
    getHubCardFile(card.id)
      .then((blob) => {
        if (cancelled) return;
        url = URL.createObjectURL(blob);
        setSrc(url);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [card.id, isImage]);

  return (
    <button
      type="button"
      onClick={onOpen}
      data-testid="card-thumb"
      className="text-start rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 overflow-hidden hover:border-primary/50 hover:shadow-sm transition"
    >
      <div className="aspect-[3/4] bg-slate-100 dark:bg-slate-900 grid place-items-center overflow-hidden">
        {isImage && src && <img src={src} alt="" className="w-full h-full object-contain" />}
        {isImage && !src && <span className="material-symbols-outlined text-slate-300 animate-pulse text-4xl">image</span>}
        {!isImage && <span className="material-symbols-outlined text-rose-400 text-5xl">picture_as_pdf</span>}
      </div>
      <div className="px-2 py-1.5">
        <div className="text-xs font-semibold truncate text-slate-800 dark:text-slate-100">{card.file_name || 'כרטיס עבודה'}</div>
        <div className="text-[11px] text-slate-500 flex items-center gap-1">
          {new Date(card.created_at).toLocaleDateString('he-IL')} · {formatSize(card.size_bytes)}
          {card.review_status === 'APPROVED' && <span className="material-symbols-outlined text-[13px] text-emerald-600" title="מאושר">verified</span>}
        </div>
      </div>
    </button>
  );
}

export function CardLightbox({ cards, index, title, onIndex, onClose }: {
  cards: HubCard[]; index: number; title: string; onIndex: (index: number) => void; onClose: () => void;
}) {
  const card = cards[index];
  const [src, setSrc] = useState<string | null>(null);
  const [blob, setBlob] = useState<Blob | null>(null);

  useEffect(() => {
    let url: string | null = null;
    let cancelled = false;
    setSrc(null);
    getHubCardFile(card.id).then((value) => {
      if (cancelled) return;
      setBlob(value);
      url = URL.createObjectURL(value);
      setSrc(url);
    }).catch(() => {});
    return () => {
      cancelled = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [card.id]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
      // RTL: the left arrow moves forward.
      if (event.key === 'ArrowLeft' && index < cards.length - 1) onIndex(index + 1);
      if (event.key === 'ArrowRight' && index > 0) onIndex(index - 1);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [index, cards.length, onIndex, onClose]);

  const isImage = card.content_type.startsWith('image/');
  return (
    <div className="fixed inset-0 z-50 bg-slate-950/80 flex flex-col" dir="rtl" data-testid="card-lightbox">
      <div className="shrink-0 flex items-center gap-3 px-4 py-2 text-white">
        <span className="font-semibold truncate">{title}</span>
        <span className="text-sm text-white/60">{index + 1} / {cards.length}</span>
        <div className="ms-auto flex items-center gap-1">
          <button
            type="button"
            disabled={!blob}
            onClick={() => blob && downloadBlobFile(blob, card.file_name || `${card.id}`)}
            className="h-9 px-3 rounded-lg bg-white/10 hover:bg-white/20 text-sm inline-flex items-center gap-1.5 disabled:opacity-40"
          >
            <span className="material-symbols-outlined text-[18px]">download</span>הורדה
          </button>
          <button type="button" onClick={onClose} className="w-9 h-9 grid place-items-center rounded-lg hover:bg-white/10" aria-label="סגירה">
            <span className="material-symbols-outlined">close</span>
          </button>
        </div>
      </div>
      <div className="flex-1 min-h-0 flex items-center gap-2 px-2 pb-4">
        <button type="button" disabled={index === 0} onClick={() => onIndex(index - 1)} className="w-10 h-10 grid place-items-center rounded-full bg-white/10 text-white disabled:opacity-20">
          <span className="material-symbols-outlined">chevron_right</span>
        </button>
        <div className="flex-1 h-full min-w-0 rounded-xl overflow-hidden bg-white">
          {isImage
            ? <ImageZoomViewer src={src} className="h-full" />
            : src
              ? <iframe title={card.file_name ?? 'pdf'} src={src} className="w-full h-full" />
              : <div className="h-full grid place-items-center text-slate-400">טוען…</div>}
        </div>
        <button type="button" disabled={index === cards.length - 1} onClick={() => onIndex(index + 1)} className="w-10 h-10 grid place-items-center rounded-full bg-white/10 text-white disabled:opacity-20">
          <span className="material-symbols-outlined">chevron_left</span>
        </button>
      </div>
    </div>
  );
}

/** Drive-style folders: months › sites › reports & work cards › employees › images. */
export default function HubDrive({ month, sites, sitesLoading, path, onNavigate, onOpenReport, onNotice }: HubDriveProps) {
  const [months, setMonths] = useState<HubMonth[] | null>(null);
  const [detail, setDetail] = useState<HubSiteDetail | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [downloading, setDownloading] = useState<string | null>(null);
  const [lightbox, setLightbox] = useState<{ group: HubCardGroup; index: number } | null>(null);

  const released = useMemo(() => sites.filter((s) => s.release), [sites]);
  const site = path.siteId ? sites.find((s) => s.id === path.siteId) : undefined;

  useEffect(() => {
    if (!path.root) return;
    getHubMonths().then(setMonths).catch(() => setMonths([]));
  }, [path.root]);

  useEffect(() => {
    if (!path.siteId) {
      setDetail(null);
      return;
    }
    let cancelled = false;
    setDetail(null);
    setDetailError(null);
    getHubSite(path.siteId, month)
      .then((value) => { if (!cancelled) setDetail(value); })
      .catch((err) => { if (!cancelled) setDetailError(hubErrorMessage(err, 'טעינת התיקייה נכשלה')); });
    return () => { cancelled = true; };
  }, [path.siteId, month]);

  const group = detail && path.employee
    ? detail.cards.find((g) => (g.employee_id ?? 'unassigned') === path.employee)
    : undefined;

  const zip = async (key: string, siteIds?: string[], includeCards = true) => {
    setDownloading(key);
    try {
      const blob = await downloadHubZip(month, siteIds, includeCards);
      const suffix = siteIds?.length === 1 ? `_${(site?.name ?? siteIds[0]).replace(/\s+/g, '_')}` : '';
      downloadBlobFile(blob, `payroll_${month}${suffix}.zip`);
    } catch (err) {
      onNotice(hubErrorMessage(err, 'ההורדה נכשלה'), 'error');
    } finally {
      setDownloading(null);
    }
  };

  const downloadReport = async (type: ReportType) => {
    if (!detail) return;
    setDownloading(type);
    try {
      const blob = await downloadHubReport(detail.site.id, month, type);
      downloadBlobFile(blob, `${type === 'summary' ? 'סיכום חודשי' : 'דוח שכר'} - ${detail.site.name} - ${month}.xlsx`);
    } catch (err) {
      onNotice(hubErrorMessage(err, 'ההורדה נכשלה'), 'error');
    } finally {
      setDownloading(null);
    }
  };

  // --- breadcrumb ---
  const crumbs: { label: string; path: DrivePath | null }[] = [{ label: 'כל החודשים', path: { root: true } }];
  if (!path.root) {
    crumbs.push({ label: monthTitle(month), path: {} });
    if (path.siteId) crumbs.push({ label: site?.name ?? detail?.site.name ?? '…', path: { siteId: path.siteId } });
    if (path.folder === 'cards') crumbs.push({ label: 'כרטיסי עבודה', path: { siteId: path.siteId, folder: 'cards' } });
    if (path.employee) crumbs.push({ label: group?.full_name ?? (path.employee === 'unassigned' ? 'לא משויכים' : '…'), path: null });
  }

  const downloadButton = (key: string, label: string, action: () => void) => (
    <button
      type="button"
      onClick={action}
      disabled={downloading !== null}
      data-testid={`drive-download-${key}`}
      className="inline-flex items-center gap-1.5 h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 text-sm font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700 disabled:opacity-40 whitespace-nowrap"
    >
      <span className={`material-symbols-outlined text-[18px] ${downloading === key ? 'animate-spin' : ''}`}>{downloading === key ? 'progress_activity' : 'download'}</span>
      {label}
    </button>
  );

  let body: ReactNode = null;
  let actions: ReactNode = null;

  if (path.root) {
    body = months === null
      ? <p className="text-slate-400 text-sm">טוען…</p>
      : months.length === 0
        ? <EmptyState icon="folder_off" text="עדיין לא שוחררו דוחות לשכר" />
        : (
          <Grid>
            {months.map((m) => (
              <FolderTile
                key={m.processing_month}
                testId="drive-month"
                title={monthTitle(m.processing_month.slice(0, 7))}
                subtitle={`${m.site_count} אתרים${m.file_count ? ` · ${m.file_count} קבצים` : ''}`}
                onOpen={() => onNavigate({}, m.processing_month.slice(0, 7))}
              />
            ))}
          </Grid>
        );
  } else if (!path.siteId) {
    actions = released.length > 0 && (
      <>
        {downloadButton('month-reports', 'כל הדוחות', () => { void zip('month-reports', undefined, false); })}
        {downloadButton('month', 'הכול כולל כרטיסים (ZIP)', () => { void zip('month'); })}
      </>
    );
    body = (
      <div className="space-y-5">
        {sitesLoading
          ? <p className="text-slate-400 text-sm">טוען…</p>
          : released.length === 0
            ? <EmptyState icon="folder_off" text="לא שוחררו דוחות לחודש זה" />
            : (
              <Grid>
                {released.map((s) => (
                  <FolderTile
                    key={s.id}
                    testId="drive-site"
                    title={s.name}
                    subtitle={`${s.release?.employee_count ?? 0} עובדים · ${s.card_count} כרטיסים${s.file_count ? ` · ${s.file_count} קבצים` : ''}`}
                    onOpen={() => onNavigate({ siteId: s.id })}
                  />
                ))}
              </Grid>
            )}
        <FolderFiles key={`month-${month}`} month={month} title={`קבצים לחודש ${monthTitle(month)}`} onNotice={onNotice} />
      </div>
    );
  } else if (detailError) {
    body = <EmptyState icon="error" text={detailError} />;
  } else if (!detail) {
    body = <p className="text-slate-400 text-sm">טוען…</p>;
  } else if (!path.folder) {
    const totalCards = detail.cards.reduce((sum, g) => sum + g.cards.length, 0);
    actions = downloadButton('site', 'הורדת התיקייה (ZIP)', () => { void zip('site', [detail.site.id]); });
    body = (
      <div className="space-y-5">
      <Grid>
        <FolderTile
          testId="drive-cards-folder"
          title="כרטיסי עבודה"
          subtitle={`${detail.cards.length} עובדים · ${totalCards} קבצים`}
          onOpen={() => onNavigate({ siteId: detail.site.id, folder: 'cards' })}
        />
        {(['summary', 'salary'] as ReportType[]).filter((t) => detail.release?.reports[t]).map((type) => (
          <div key={type} className="rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 p-3">
            <span className="material-symbols-outlined text-emerald-600" style={{ fontSize: 48, fontVariationSettings: "'FILL' 1" }}>table_view</span>
            <div className="mt-1 font-semibold text-sm truncate">{type === 'summary' ? 'סיכום חודשי' : 'דוח שכר'}.xlsx</div>
            <div className="text-xs text-slate-500">גרסה {detail.release?.version}</div>
            <div className="mt-2 flex gap-1">
              <button type="button" onClick={() => onOpenReport(detail.site.id, type)} className="flex-1 h-7 rounded-md bg-primary/10 text-primary text-xs font-semibold">פתיחה</button>
              <button type="button" onClick={() => { void downloadReport(type); }} disabled={downloading !== null} className="h-7 w-8 grid place-items-center rounded-md border border-slate-200 dark:border-slate-700" title="הורדה">
                <span className="material-symbols-outlined text-[16px]">download</span>
              </button>
            </div>
          </div>
        ))}
      </Grid>
      <FolderFiles
        key={`site-${detail.site.id}-${month}`}
        month={month}
        siteId={detail.site.id}
        initialFiles={detail.files}
        title="קבצים נוספים לאתר"
        onNotice={onNotice}
        onChange={(files) => setDetail({ ...detail, files })}
      />
      </div>
    );
  } else if (!path.employee) {
    actions = downloadButton('site', 'הורדת התיקייה (ZIP)', () => { void zip('site', [detail.site.id]); });
    body = detail.cards.length === 0
      ? <EmptyState icon="image_not_supported" text="אין כרטיסי עבודה לאתר בחודש זה" />
      : (
        <Grid>
          {detail.cards.map((g) => (
            <FolderTile
              key={g.employee_id ?? 'unassigned'}
              testId="drive-employee"
              icon="folder_shared"
              accent="text-sky-400"
              title={g.full_name ?? 'לא משויכים'}
              subtitle={`${g.passport_id ? `${g.passport_id} · ` : ''}${g.cards.length} קבצים`}
              onOpen={() => onNavigate({ siteId: detail.site.id, folder: 'cards', employee: g.employee_id ?? 'unassigned' })}
            />
          ))}
        </Grid>
      );
  } else if (!group) {
    body = <EmptyState icon="folder_off" text="התיקייה ריקה" />;
  } else {
    body = (
      <Grid wide>
        {group.cards.map((card, index) => (
          <CardThumb key={card.id} card={card} onOpen={() => setLightbox({ group, index })} />
        ))}
      </Grid>
    );
  }

  return (
    <div className="h-full min-h-0 flex flex-col" data-testid="hub-drive">
      <div className="shrink-0 flex flex-wrap items-center gap-2 mb-4">
        <nav className="flex items-center gap-1 text-sm min-w-0 flex-wrap" aria-label="נתיב">
          <span className="material-symbols-outlined text-[18px] text-slate-400">cloud</span>
          {crumbs.map((crumb, index) => (
            <span key={index} className="inline-flex items-center gap-1">
              {index > 0 && <span className="material-symbols-outlined text-[16px] text-slate-300">chevron_left</span>}
              {crumb.path && index < crumbs.length - 1 ? (
                <button type="button" onClick={() => onNavigate(crumb.path!)} className="text-slate-500 hover:text-primary hover:underline">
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
      <div className="flex-1 min-h-0 overflow-y-auto">{body}</div>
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

function Grid({ children, wide }: { children: ReactNode; wide?: boolean }) {
  return (
    <div className={`grid gap-3 ${wide ? 'grid-cols-2 sm:grid-cols-3 lg:grid-cols-5' : 'grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6'}`}>
      {children}
    </div>
  );
}

function EmptyState({ icon, text }: { icon: string; text: string }) {
  return (
    <div className="py-16 text-center text-slate-400">
      <span className="material-symbols-outlined text-4xl">{icon}</span>
      <p className="mt-2 text-sm">{text}</p>
    </div>
  );
}
