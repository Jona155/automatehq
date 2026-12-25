import { useCallback, useEffect, useRef, useState } from 'react';
import { getItemFile, getItems, type Apartment, type ApartmentItem, type ItemPage, type ItemView } from '../../api/apartments';
import { CardLightbox } from '../drive/DriveParts';
import ItemRow from './ItemRow';
import { cardClass, errorMessage, secondaryButton } from './shared';

const REFRESH_MS = 20000;

const EMPTY: Record<ItemView, string> = {
  review: 'אין הודעות שמחכות לבדיקה',
  issues: 'אין תקלות פתוחות',
  expenses: 'עדיין אין קבלות',
  all: 'עדיין לא הגיעו הודעות',
  ignored: 'אין הודעות שסוננו',
};

interface Props {
  /** Only this apartment's messages. */
  apartmentId?: string;
  apartments: Apartment[];
  canEdit: boolean;
  /** An item was saved: totals elsewhere on the page may have changed. */
  onChanged: () => void;
}

/** What came in from WhatsApp, newest first. Refreshes by itself. */
export default function ItemFeed({ apartmentId, apartments, canEdit, onChanged }: Props) {
  // Until someone picks a view: what needs a person, if anything does.
  const [picked, setPicked] = useState<ItemView | null>(null);
  const [view, setView] = useState<ItemView>('all');
  const [page, setPage] = useState<ItemPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<ApartmentItem | null>(null);
  const request = useRef(0);

  const load = useCallback(async () => {
    const id = ++request.current;
    try {
      let shown = picked ?? 'all';
      let result = await getItems(shown, apartmentId);
      if (!picked && !apartmentId && result.counts.review > 0) {
        shown = 'review';
        result = await getItems(shown);
      }
      if (id !== request.current) return;
      setView(shown);
      setPage(result);
      setError(null);
    } catch (caught) {
      if (id === request.current) setError(errorMessage(caught, 'שגיאה בטעינת ההודעות'));
    }
  }, [picked, apartmentId]);

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => { if (!document.hidden) void load(); }, REFRESH_MS);
    return () => {
      window.clearInterval(timer);
      request.current += 1;
    };
  }, [load]);

  const loadMore = async () => {
    if (!page) return;
    request.current += 1;
    try {
      const next = await getItems(view, apartmentId, page.items[page.items.length - 1].sent_at);
      setPage({ ...next, items: [...page.items, ...next.items] });
    } catch (caught) {
      setError(errorMessage(caught, 'שגיאה בטעינת ההודעות'));
    }
  };

  const tabs: [ItemView, string, number | null][] = [
    ...(apartmentId ? [] : [['review', 'לבדיקה', page?.counts.review ?? 0] as [ItemView, string, number]]),
    ['all', 'הכול', null],
    ['issues', 'תקלות פתוחות', apartmentId ? null : page?.counts.issues ?? 0],
    ['expenses', 'קבלות', null],
    ...(apartmentId ? [] : [['ignored', 'סוננו', null] as [ItemView, string, null]]),
  ];

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        {tabs.map(([key, label, count]) => (
          <button
            key={key}
            type="button"
            aria-pressed={view === key}
            onClick={() => { setPicked(key); setView(key); setPage((current) => current && { ...current, items: [], more: false }); }}
            className={`rounded-full border px-3 py-1.5 text-sm font-medium ${view === key ? 'border-primary bg-primary text-white' : 'border-slate-200 bg-white text-slate-600 hover:border-slate-300 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300'}`}
          >
            {label}{count ? ` (${count})` : ''}
          </button>
        ))}
      </div>
      {error && <div role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-600 dark:bg-red-500/10 dark:text-red-300">{error}</div>}
      {page && (page.items.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 p-10 text-center text-sm text-slate-500 dark:border-slate-700 dark:text-slate-400">{EMPTY[view]}</div>
      ) : (
        <ul className={`${cardClass} divide-y divide-slate-100 overflow-hidden dark:divide-slate-700/60`}>
          {page.items.map((item) => (
            <ItemRow
              key={item.id}
              item={item}
              hideApartment={apartmentId !== undefined}
              apartments={apartments}
              canEdit={canEdit}
              onOpenFile={() => setPreview(item)}
              onSaved={() => { void load(); onChanged(); }}
            />
          ))}
        </ul>
      ))}
      {page?.more && <div className="text-center"><button type="button" onClick={loadMore} className={secondaryButton}>הודעות קודמות</button></div>}
      {preview?.file && (
        <CardLightbox
          cards={[{ id: preview.id, file_name: preview.file.name, content_type: preview.file.content_type, size_bytes: 0, created_at: preview.sent_at }]}
          index={0}
          title={preview.summary ?? preview.file.name}
          loadFile={getItemFile}
          onIndex={() => {}}
          onClose={() => setPreview(null)}
        />
      )}
    </div>
  );
}
