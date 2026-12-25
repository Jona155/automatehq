import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  getItemFile,
  updateItem,
  type Apartment,
  type ApartmentItem,
  type ItemCategory,
  type ItemPayload,
} from '../../api/apartments';
import { useDrive } from '../../hooks/useDrive';
import SearchableSelect from '../SearchableSelect';
import { errorMessage, formatDay, inputClass, primaryButton, secondaryButton, shekels } from './shared';

export const CATEGORY: Record<ItemCategory, { label: string; icon: string; className: string }> = {
  EXPENSE: { label: 'קבלה', icon: 'receipt_long', className: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300' },
  ISSUE: { label: 'תקלה', icon: 'build', className: 'bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300' },
  DOCUMENT: { label: 'מסמך', icon: 'description', className: 'bg-sky-50 text-sky-700 dark:bg-sky-500/10 dark:text-sky-300' },
  UPDATE: { label: 'עדכון', icon: 'chat', className: 'bg-slate-100 text-slate-600 dark:bg-slate-700/60 dark:text-slate-300' },
  OTHER: { label: 'לא רלוונטי', icon: 'block', className: 'bg-slate-100 text-slate-500 dark:bg-slate-700/60 dark:text-slate-400' },
};

const when = (iso: string) =>
  new Date(iso).toLocaleString('he-IL', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Jerusalem' });

function Thumb({ item, onOpen }: { item: ApartmentItem; onOpen: () => void }) {
  const [src, setSrc] = useState<string | null>(null);
  const isImage = item.file?.content_type.startsWith('image/') ?? false;
  useEffect(() => {
    if (!isImage) return;
    let url: string | null = null;
    let cancelled = false;
    getItemFile(item.id).then((blob) => {
      if (cancelled) return;
      url = URL.createObjectURL(blob);
      setSrc(url);
    }).catch(() => {});
    return () => {
      cancelled = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [item.id, isImage]);

  const look = CATEGORY[item.category ?? 'UPDATE'];
  if (!item.file) {
    return (
      <span className={`grid size-14 shrink-0 place-items-center rounded-lg ${look.className}`}>
        <span className="material-symbols-outlined">{look.icon}</span>
      </span>
    );
  }
  const icon = item.file.content_type === 'application/pdf' ? 'picture_as_pdf' : item.file.content_type.startsWith('audio/') ? 'mic' : 'draft';
  return (
    <button type="button" onClick={onOpen} aria-label="הצגת הקובץ" className="grid size-14 shrink-0 place-items-center overflow-hidden rounded-lg border border-slate-200 bg-slate-50 hover:border-primary dark:border-slate-700 dark:bg-slate-900">
      {src
        ? <img src={src} alt="" className="size-full object-cover object-top" />
        : <span className="material-symbols-outlined text-slate-400">{isImage ? 'image' : icon}</span>}
    </button>
  );
}

interface Props {
  item: ApartmentItem;
  /** Inside one apartment's page its name is not repeated. */
  hideApartment?: boolean;
  /** Apartments to choose from. */
  apartments: Apartment[];
  canEdit: boolean;
  onOpenFile: () => void;
  onSaved: (item: ApartmentItem) => void;
}

/** One WhatsApp message: what it is, where it was filed, and (in review) the one thing left to settle. */
export default function ItemRow({ item, hideApartment, apartments, canEdit, onOpenFile, onSaved }: Props) {
  const { businessCode } = useParams();
  const { can_see_apartments: hasDrive } = useDrive();
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState<{ apartment_id: string; category: ItemCategory | ''; amount: string; vendor: string; date: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const values = form ?? {
    apartment_id: item.apartment_id ?? '',
    category: item.category ?? '',
    amount: item.amount?.toString() ?? '',
    vendor: item.vendor ?? '',
    date: item.document_date ?? '',
  };
  const set = (change: Partial<typeof values>) => setForm({ ...values, ...change });

  const save = async (payload: ItemPayload) => {
    setBusy(true);
    setError(null);
    try {
      const saved = await updateItem(item.id, payload);
      setEditing(false);
      setForm(null);
      onSaved(saved);
    } catch (caught) {
      setError(errorMessage(caught, 'השמירה נכשלה'));
    } finally {
      setBusy(false);
    }
  };

  const confirm = () => save({
    category: values.category || null,
    ...(values.category !== 'OTHER' && { apartment_id: values.apartment_id || null }),
    ...(values.category === 'EXPENSE' && {
      amount: values.amount === '' ? null : Number(values.amount),
      vendor: values.vendor || null,
    }),
    ...((values.category === 'EXPENSE' || values.category === 'DOCUMENT') && { document_date: values.date || null }),
  });

  const review = item.state === 'REVIEW';
  const showForm = canEdit && (review || editing);
  const options = apartments
    .filter((apartment) => apartment.status !== 'CLOSED' || apartment.id === item.apartment_id)
    .map((apartment) => ({ value: apartment.id, label: apartment.name }));
  const look = item.category ? CATEGORY[item.category] : null;
  const title = item.summary || item.text || item.file?.name || 'הודעה';

  return (
    <li className={`p-3 sm:p-4 ${review ? 'bg-amber-50/50 dark:bg-amber-500/5' : ''}`} data-testid="apartment-item" data-state={item.state}>
      <div className="flex items-start gap-3">
        <Thumb item={item} onOpen={onOpenFile} />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className={`truncate font-semibold text-slate-900 dark:text-white ${item.done ? 'line-through opacity-60' : ''}`}>{title}</span>
            {item.amount !== null && <span className="font-semibold text-emerald-700 dark:text-emerald-300">{shekels(item.amount)}</span>}
            {look && <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${look.className}`}>{look.label}</span>}
            {!hideApartment && item.apartment_id && !showForm && (
              <Link to={`/${businessCode}/apartments/${item.apartment_id}`} className="rounded-full bg-primary/10 px-2 py-0.5 text-xs font-medium text-primary hover:bg-primary/20">
                {item.apartment_name}
              </Link>
            )}
          </div>
          {item.text && item.text !== title && (
            <p className="mt-0.5 line-clamp-2 w-fit max-w-full text-sm text-slate-600 dark:text-slate-300" dir="auto">{item.text}</p>
          )}
          <div className="mt-1 flex flex-wrap items-center gap-x-2 text-xs text-slate-500 dark:text-slate-400">
            <span>{item.sender_name ?? 'לא ידוע'} · {when(item.sent_at)}</span>
            {item.vendor && <span>· {item.vendor}</span>}
            {item.document_date && <span>· מתאריך {formatDay(item.document_date)}</span>}
            {hasDrive && item.state === 'FILED' && item.file && (
              <Link to={`/${businessCode}/drive?by=apartments&apartment=${item.apartment_id}&month=${item.file.month}`} className="inline-flex items-center gap-1 text-primary hover:underline">
                <span className="material-symbols-outlined text-sm">cloud</span>ב-Drive
              </Link>
            )}
          </div>
        </div>
        {canEdit && !showForm && (
          <div className="flex shrink-0 items-center gap-1">
            {item.state === 'FILED' && item.category === 'ISSUE' && (
              <button type="button" disabled={busy} onClick={() => save({ done: !item.done })} className={`${secondaryButton} !px-3 !py-1.5`}>
                <span className="material-symbols-outlined text-base">{item.done ? 'undo' : 'check'}</span>
                {item.done ? 'פתיחה מחדש' : 'טופל'}
              </button>
            )}
            <button type="button" onClick={() => setEditing(true)} aria-label="תיקון" title="תיקון" className="rounded-md p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-700">
              <span className="material-symbols-outlined block text-lg">edit</span>
            </button>
          </div>
        )}
      </div>

      {review && (
        <p className="mt-2 flex items-center gap-1 text-sm text-amber-700 dark:text-amber-300">
          <span className="material-symbols-outlined text-base">help</span>{item.review_reason}
        </p>
      )}
      {showForm && (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <select value={values.category} onChange={(event) => set({ category: event.target.value as ItemCategory })} aria-label="סוג" className={`${inputClass} !w-32`}>
            <option value="" disabled>סוג…</option>
            {Object.entries(CATEGORY).map(([value, { label }]) => <option key={value} value={value}>{label}</option>)}
          </select>
          {values.category !== 'OTHER' && (
            <SearchableSelect options={options} value={values.apartment_id} onChange={(value) => set({ apartment_id: value })} placeholder="לאיזו דירה?" ariaLabel="דירה" className={`${inputClass} !w-48`} />
          )}
          {values.category === 'EXPENSE' && (
            <>
              <input type="number" min={0} step="0.01" value={values.amount} onChange={(event) => set({ amount: event.target.value })} placeholder="סכום ₪" aria-label="סכום" className={`${inputClass} !w-28`} />
              <input value={values.vendor} onChange={(event) => set({ vendor: event.target.value })} placeholder="ספק" aria-label="ספק" className={`${inputClass} !w-36`} />
            </>
          )}
          {(values.category === 'EXPENSE' || values.category === 'DOCUMENT') && (
            <input type="date" value={values.date} onChange={(event) => set({ date: event.target.value })} aria-label="תאריך המסמך" title="תאריך המסמך" className={`${inputClass} !w-36`} />
          )}
          <button type="button" disabled={busy || !values.category || (values.category !== 'OTHER' && !values.apartment_id)} onClick={confirm} className={primaryButton}>
            {busy ? 'שומר…' : 'אישור'}
          </button>
          {editing && <button type="button" disabled={busy} onClick={() => { setEditing(false); setForm(null); }} className={secondaryButton}>ביטול</button>}
        </div>
      )}
      {error && <p role="alert" className="mt-2 text-sm text-red-600 dark:text-red-300">{error}</p>}
    </li>
  );
}
