import { useRef, useState, type ReactNode } from 'react';
import {
  deleteDriveFile,
  downloadDriveFile,
  driveErrorMessage,
  type DriveFile,
  type DriveFileKind,
} from '../../api/drive';
import { downloadBlobFile } from '../../utils/fileDownload';
import { formatDateTime, formatSize } from './DriveParts';

const ACCEPT = '.xlsx,.xls,.xlsm,.csv,.pdf,.doc,.docx,.txt,.png,.jpg,.jpeg,.zip';

const ICONS: Record<string, { icon: string; className: string }> = {
  xlsx: { icon: 'table_view', className: 'text-emerald-600' },
  xls: { icon: 'table_view', className: 'text-emerald-600' },
  xlsm: { icon: 'table_view', className: 'text-emerald-600' },
  csv: { icon: 'table_view', className: 'text-emerald-600' },
  pdf: { icon: 'picture_as_pdf', className: 'text-rose-500' },
  doc: { icon: 'description', className: 'text-sky-600' },
  docx: { icon: 'description', className: 'text-sky-600' },
  png: { icon: 'image', className: 'text-violet-500' },
  jpg: { icon: 'image', className: 'text-violet-500' },
  jpeg: { icon: 'image', className: 'text-violet-500' },
  zip: { icon: 'folder_zip', className: 'text-amber-500' },
};

export const SELECT_CLASS = 'h-8 max-w-[12rem] rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 px-2 text-xs';

interface FolderFilesProps {
  files: DriveFile[];
  /** Saves one file to this folder; null while something is missing (e.g. no site chosen). */
  upload: ((file: File, kind: DriveFileKind) => Promise<void>) | null;
  /** The folder's files changed on the server. */
  onChanged: () => void;
  /** Shown while there are no files. */
  emptyText: string;
  /** Extra upload choices, beside the kind. */
  options?: ReactNode;
  /** Name each file's site (an employee's files may be from several). */
  showSite?: boolean;
  onNotice: (message: string, type: 'success' | 'error' | 'info') => void;
  /** View-only: list and download, no upload. */
  readOnly?: boolean;
}

/** The files added to a month folder, of a site or an employee (Excel, PDF…): upload, download, delete. */
export default function FolderFiles({
  files, upload: save, onChanged, emptyText, options, showSite = false, onNotice, readOnly = false,
}: FolderFilesProps) {
  const [kind, setKind] = useState<DriveFileKind>('DOCUMENT');
  const [uploading, setUploading] = useState(0);
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const upload = async (list: FileList | File[]) => {
    const items = Array.from(list);
    if (!items.length || uploading > 0) return;
    if (!save) {
      onNotice('יש לבחור אתר לפני העלאת קובץ', 'error');
      return;
    }
    setUploading(items.length);
    let added = 0;
    for (const file of items) {
      try {
        await save(file, kind);
        added += 1;
      } catch (err) {
        onNotice(`${file.name}: ${await driveErrorMessage(err, 'ההעלאה נכשלה')}`, 'error');
      }
      setUploading((n) => n - 1);
    }
    if (added) {
      onChanged();
      onNotice(added > 1 ? `${added} קבצים נוספו` : 'הקובץ נוסף לתיקייה', 'success');
    }
  };

  const download = async (file: DriveFile) => {
    try {
      downloadBlobFile(await downloadDriveFile(file.id), file.file_name);
    } catch (err) {
      onNotice(await driveErrorMessage(err, 'ההורדה נכשלה'), 'error');
    }
  };

  const remove = async (file: DriveFile) => {
    if (!window.confirm(`למחוק את ${file.file_name}?`)) return;
    try {
      await deleteDriveFile(file.id);
      onChanged();
    } catch (err) {
      onNotice(await driveErrorMessage(err, 'המחיקה נכשלה'), 'error');
    }
  };

  return (
    <section
      data-testid="folder-files"
      onDragOver={readOnly ? undefined : (e) => { e.preventDefault(); setDragging(true); }}
      onDragLeave={readOnly ? undefined : () => setDragging(false)}
      onDrop={readOnly ? undefined : (e) => { e.preventDefault(); setDragging(false); void upload(e.dataTransfer.files); }}
      className={`rounded-xl border bg-white dark:bg-slate-800 ${dragging ? 'border-primary border-dashed bg-primary/5' : 'border-slate-200 dark:border-slate-700'}`}
    >
      <div className="flex flex-wrap items-center gap-2 px-3 py-2 border-b border-slate-100 dark:border-slate-700">
        <span className="material-symbols-outlined text-[18px] text-slate-400">attach_file</span>
        <span className="text-sm font-semibold flex-1">קבצים</span>
        {!readOnly && (
          <>
            <span className="text-xs text-slate-400 hidden sm:inline">אפשר לגרור קבצים לכאן</span>
            {options}
            <select
              value={kind}
              onChange={(e) => setKind(e.target.value as DriveFileKind)}
              aria-label="סוג המסמך"
              data-testid="folder-file-kind"
              className={SELECT_CLASS}
            >
              <option value="DOCUMENT">מסמך</option>
              <option value="WORK_CARD">כרטיס עבודה</option>
            </select>
            <input
              ref={inputRef}
              type="file"
              multiple
              accept={ACCEPT}
              className="hidden"
              data-testid="folder-file-input"
              onChange={(e) => { if (e.target.files) void upload(e.target.files); e.target.value = ''; }}
            />
            <button
              type="button"
              onClick={() => inputRef.current?.click()}
              disabled={uploading > 0}
              className="inline-flex items-center gap-1 h-8 px-3 rounded-lg bg-primary text-white text-xs font-semibold disabled:opacity-60"
            >
              <span className={`material-symbols-outlined text-[16px] ${uploading ? 'animate-spin' : ''}`}>{uploading ? 'progress_activity' : 'upload'}</span>
              {uploading ? `מעלה (${uploading})…` : 'העלאת קובץ'}
            </button>
          </>
        )}
      </div>
      {!readOnly && kind === 'WORK_CARD' && (
        <p className="px-3 py-2 text-xs text-amber-800 bg-amber-50 dark:bg-amber-900/20 dark:text-amber-200" data-testid="stored-card-note">
          כרטיס עבודה שמועלה כאן נשמר כקובץ בלבד: השעות שבו לא נקלטות ולא נכנסות לדוחות.
        </p>
      )}
      {files.length === 0 && <p className="px-3 py-4 text-sm text-slate-400">{emptyText}</p>}
      {files.length > 0 && (
        <ul className="divide-y divide-slate-100 dark:divide-slate-700">
          {files.map((file) => {
            const ext = file.file_name.includes('.') ? file.file_name.split('.').pop()!.toLowerCase() : '';
            const icon = ICONS[ext] ?? { icon: 'draft', className: 'text-slate-400' };
            return (
              <li key={file.id} className="flex items-center gap-3 px-3 py-2" data-testid="folder-file">
                <span className={`material-symbols-outlined ${icon.className}`} style={{ fontSize: 26 }}>{icon.icon}</span>
                <div className="flex-1 min-w-0">
                  <button type="button" onClick={() => { void download(file); }} className="block max-w-full truncate text-sm font-semibold text-slate-800 dark:text-slate-100 hover:text-primary hover:underline text-start">
                    {file.file_name}
                  </button>
                  <div className="text-[11px] text-slate-500">
                    {file.kind === 'WORK_CARD' && (
                      <span className="me-1 rounded bg-amber-100 dark:bg-amber-900/40 px-1.5 py-0.5 text-amber-800 dark:text-amber-200">כרטיס עבודה · לשמירה בלבד</span>
                    )}
                    {showSite && file.site_name && <span className="font-semibold text-primary">{file.site_name} · </span>}
                    {formatSize(file.size_bytes)} · {file.uploaded_by ?? ''} · {formatDateTime(file.created_at)}
                  </div>
                </div>
                <button type="button" onClick={() => { void download(file); }} title="הורדה" className="w-8 h-8 grid place-items-center rounded-md hover:bg-slate-100 dark:hover:bg-slate-700 text-slate-500">
                  <span className="material-symbols-outlined text-[18px]">download</span>
                </button>
                {file.can_delete && (
                  <button type="button" onClick={() => { void remove(file); }} title="מחיקה" className="w-8 h-8 grid place-items-center rounded-md hover:bg-red-50 dark:hover:bg-red-900/20 text-slate-400 hover:text-red-600">
                    <span className="material-symbols-outlined text-[18px]">delete</span>
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
