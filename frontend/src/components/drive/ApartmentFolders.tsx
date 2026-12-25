import { useMemo, useState } from 'react';
import {
  downloadDriveFile,
  downloadExpenses,
  getDriveApartments,
  uploadApartmentFile,
  type DriveApartmentFile,
  type DriveApartmentMonth,
  type DriveApartmentMonths,
  type DriveFile,
} from '../../api/drive';
import {
  CardLightbox,
  CardThumb,
  DownloadButton,
  EmptyState,
  FolderTile,
  Grid,
  Loading,
  SectionTitle,
  monthTitle,
  plural,
  useDownload,
  useLoad,
  type Notice,
} from './DriveParts';
import FolderFiles from './FolderFiles';
import { shekels } from '../apartments/shared';

const FOLDER_ICONS: Record<string, string> = { EXPENSE: 'receipt_long', ISSUE: 'build', DOCUMENT: 'description', UPDATE: 'chat' };

export function ApartmentsRoot({ search, onOpen, onNotice }: { search: string; onOpen: (id: string) => void; onNotice: Notice }) {
  const { data, error } = useLoad('apartments', getDriveApartments);
  const [busy, run] = useDownload(onNotice);
  const [month, setMonth] = useState(() => new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Jerusalem' }).slice(0, 7));
  const shown = useMemo(() => {
    const term = search.trim().toLowerCase();
    return (data ?? []).filter((a) => !term || `${a.name} ${a.address ?? ''}`.toLowerCase().includes(term));
  }, [data, search]);
  if (error) return <EmptyState icon="error" text={error} />;
  if (!data) return <Loading />;
  if (shown.length === 0) return <EmptyState icon="search_off" text={search ? 'לא נמצאו דירות' : 'אין דירות'} />;
  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-2 text-sm text-slate-600 dark:text-slate-300">
        <label className="flex items-center gap-2">
          הוצאות כל הדירות בחודש
          <input
            type="month"
            value={month}
            onChange={(event) => setMonth(event.target.value)}
            className="h-9 rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 px-2"
          />
        </label>
        <DownloadButton
          label="Excel"
          testId="drive-all-expenses"
          busy={busy !== null || !month}
          onClick={() => { void run('all', () => downloadExpenses(month), `הוצאות - כל הדירות - ${month}.xlsx`); }}
        />
      </div>
      <Grid>
        {shown.map((apartment) => (
          <FolderTile
            key={apartment.id}
            testId="drive-apartment"
            icon="home"
            accent="text-teal-500"
            title={apartment.name}
            muted={apartment.month_count === 0}
            subtitle={apartment.month_count === 0
              ? 'אין עדיין חומרים'
              : `${plural(apartment.month_count, 'חודש אחד', 'חודשים')} · ${plural(apartment.file_count, 'קובץ אחד', 'קבצים')}`}
            badge={!apartment.is_active ? <span className="text-[10px] rounded bg-slate-100 dark:bg-slate-700 px-1.5 py-0.5 text-slate-500">סגורה</span> : undefined}
            onOpen={() => onOpen(apartment.id)}
          />
        ))}
      </Grid>
    </>
  );
}

export function ApartmentMonths({ data, onOpen }: { data: DriveApartmentMonths; onOpen: (month: string) => void }) {
  if (data.months.length === 0) return <EmptyState icon="folder_off" text="עדיין אין חומרים לדירה" />;
  return (
    <Grid>
      {data.months.map((m) => (
        <FolderTile
          key={m.month}
          testId="drive-month"
          title={monthTitle(m.month)}
          subtitle={[
            m.files ? plural(m.files, 'קובץ אחד', 'קבצים') : null,
            m.expenses ? shekels(m.expenses) : null,
          ].filter(Boolean).join(' · ')}
          onOpen={() => onOpen(m.month)}
        />
      ))}
    </Grid>
  );
}

/** An apartment's month: the live expenses sheet, what came from WhatsApp by kind, and files added by hand. */
export function ApartmentMonthFolder({ data, onFiles, onNotice, readOnly }: {
  data: DriveApartmentMonth;
  onFiles: (files: DriveFile[]) => void;
  onNotice: Notice;
  readOnly: boolean;
}) {
  const [busy, run] = useDownload(onNotice);
  const [open, setOpen] = useState<{ files: DriveApartmentFile[]; index: number } | null>(null);
  return (
    <div className="space-y-6">
      {data.expense_count > 0 && (
        <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 p-3">
          <span className="material-symbols-outlined text-emerald-600" style={{ fontSize: 36, fontVariationSettings: "'FILL' 1" }}>table_view</span>
          <div className="me-auto">
            <div className="text-lg font-bold text-slate-900 dark:text-white" data-testid="drive-expense-total">{shekels(data.expense_total)}</div>
            <div className="text-xs text-slate-500">{plural(data.expense_count, 'הוצאה אחת', 'הוצאות')} בחודש זה</div>
          </div>
          <DownloadButton
            label="הוצאות (Excel)"
            testId="drive-expenses"
            busy={busy !== null}
            onClick={() => {
              void run('expenses', () => downloadExpenses(data.month, data.apartment.id), `הוצאות - ${data.apartment.name} - ${data.month}.xlsx`);
            }}
          />
        </div>
      )}
      {data.folders.map((folder) => (
        <section key={folder.category} data-testid={`drive-folder-${folder.category}`}>
          <SectionTitle icon={FOLDER_ICONS[folder.category] ?? 'folder'}>{folder.title}</SectionTitle>
          <Grid wide>
            {folder.files.map((file, index) => (
              <CardThumb
                key={file.id}
                card={file}
                loadFile={downloadDriveFile}
                caption={[file.amount !== null ? shekels(file.amount) : null, file.summary ?? file.file_name].filter(Boolean).join(' · ')}
                onOpen={() => setOpen({ files: folder.files, index })}
              />
            ))}
          </Grid>
        </section>
      ))}
      <FolderFiles
        upload={(file) => uploadApartmentFile(data.apartment.id, data.month, file)}
        files={data.files}
        onChange={onFiles}
        onNotice={onNotice}
        readOnly={readOnly}
      />
      {open && (
        <CardLightbox
          cards={open.files}
          index={open.index}
          title={open.files[open.index].summary ?? data.apartment.name}
          loadFile={downloadDriveFile}
          onIndex={(index) => setOpen({ ...open, index })}
          onClose={() => setOpen(null)}
        />
      )}
    </div>
  );
}
