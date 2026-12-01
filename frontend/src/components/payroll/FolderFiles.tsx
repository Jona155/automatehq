import { useEffect, useRef, useState } from 'react';
import {
  deleteHubFile,
  downloadHubFile,
  getHubFiles,
  hubErrorMessage,
  uploadHubFile,
  type HubFile,
} from '../../api/payrollHub';
import { downloadBlobFile } from '../../utils/fileDownload';
import { formatDateTime } from './NotesThread';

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

const formatSize = (bytes: number) =>
  bytes > 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;

interface FolderFilesProps {
  month: string;
  /** The site's folder; omitted for the month's own folder. */
  siteId?: string | null;
  initialFiles?: HubFile[];
  title?: string;
  onNotice: (message: string, type: 'success' | 'error' | 'info') => void;
  onChange?: (files: HubFile[]) => void;
}

/** Files added to a folder of the hub (Excel, PDF…): upload, download, delete. */
export default function FolderFiles({ month, siteId, initialFiles, title, onNotice, onChange }: FolderFilesProps) {
  const [files, setFiles] = useState<HubFile[] | null>(initialFiles ?? null);
  const [uploading, setUploading] = useState(0);
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (initialFiles) {
      setFiles(initialFiles);
      return;
    }
    let cancelled = false;
    setFiles(null);
    getHubFiles(month, siteId)
      .then((value) => { if (!cancelled) setFiles(value); })
      .catch(() => { if (!cancelled) setFiles([]); });
    return () => { cancelled = true; };
  }, [month, siteId, initialFiles]);

  const update = (next: HubFile[]) => {
    setFiles(next);
    onChange?.(next);
  };

  const upload = async (list: FileList | File[]) => {
    const items = Array.from(list);
    if (!items.length) return;
    setUploading(items.length);
    let latest: HubFile[] | null = null;
    for (const file of items) {
      try {
        latest = await uploadHubFile(month, file, siteId);
      } catch (err) {
        onNotice(`${file.name}: ${hubErrorMessage(err, 'ההעלאה נכשלה')}`, 'error');
      }
      setUploading((n) => n - 1);
    }
    if (latest) {
      update(latest);
      onNotice(items.length > 1 ? `${items.length} קבצים נוספו` : 'הקובץ נוסף לתיקייה', 'success');
    }
  };

  const download = async (file: HubFile) => {
    try {
      downloadBlobFile(await downloadHubFile(file.id), file.file_name);
    } catch (err) {
      onNotice(hubErrorMessage(err, 'ההורדה נכשלה'), 'error');
    }
  };

  const remove = async (file: HubFile) => {
    if (!window.confirm(`למחוק את ${file.file_name}?`)) return;
    try {
      await deleteHubFile(file.id);
      update((files ?? []).filter((f) => f.id !== file.id));
    } catch (err) {
      onNotice(hubErrorMessage(err, 'המחיקה נכשלה'), 'error');
    }
  };

  return (
    <section
      data-testid="folder-files"
      onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
      onDragLeave={() => setDragging(false)}
      onDrop={(e) => { e.preventDefault(); setDragging(false); void upload(e.dataTransfer.files); }}
      className={`rounded-xl border bg-white dark:bg-slate-800 ${dragging ? 'border-primary border-dashed bg-primary/5' : 'border-slate-200 dark:border-slate-700'}`}
    >
      <div className="flex items-center gap-2 px-3 py-2 border-b border-slate-100 dark:border-slate-700">
        <span className="material-symbols-outlined text-[18px] text-slate-400">attach_file</span>
        <span className="text-sm font-semibold flex-1">{title ?? 'קבצים בתיקייה'}</span>
        <span className="text-xs text-slate-400 hidden sm:inline">אפשר לגרור קבצים לכאן</span>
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
      </div>
      {files === null && <p className="px-3 py-4 text-sm text-slate-400">טוען…</p>}
      {files && files.length === 0 && (
        <p className="px-3 py-4 text-sm text-slate-400">
          אין קבצים. אפשר להוסיף כאן קבצי Excel, PDF ומסמכים נוספים לחודש.
        </p>
      )}
      {files && files.length > 0 && (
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
