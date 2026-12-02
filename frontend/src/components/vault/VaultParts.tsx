import { useEffect, useState, type ReactNode } from 'react';
import ImageZoomViewer from '../ImageZoomViewer';
import { getCardFile, type VaultCard } from '../../api/vault';
import { downloadBlobFile } from '../../utils/fileDownload';

export const monthTitle = (month: string) => {
  const [year, monthNumber] = month.split('-').map(Number);
  return new Date(year, (monthNumber || 1) - 1, 1).toLocaleDateString('he-IL', { year: 'numeric', month: 'long' });
};

export const formatSize = (bytes: number) =>
  bytes > 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;

export function formatDateTime(iso: string | null | undefined) {
  if (!iso) return '';
  return new Date(iso).toLocaleString('he-IL', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
}

export function FolderTile({ icon = 'folder', title, subtitle, badge, onOpen, accent, muted, testId }: {
  icon?: string;
  title: string;
  subtitle?: ReactNode;
  badge?: ReactNode;
  onOpen: () => void;
  accent?: string;
  muted?: boolean;
  testId?: string;
}) {
  return (
    <button
      type="button"
      data-testid={testId}
      onClick={onOpen}
      className={`group text-start rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 p-3 hover:border-primary/50 hover:shadow-sm transition ${muted ? 'opacity-60' : ''}`}
    >
      <div className="flex items-start justify-between gap-2">
        <span className={`material-symbols-outlined ${accent ?? 'text-amber-400'}`} style={{ fontSize: 44, fontVariationSettings: "'FILL' 1" }}>{icon}</span>
        {badge}
      </div>
      <div className="mt-1 font-semibold text-sm text-slate-900 dark:text-white truncate" title={title}>{title}</div>
      {subtitle && <div className="text-xs text-slate-500 dark:text-slate-400 truncate">{subtitle}</div>}
    </button>
  );
}

export function Grid({ children, wide }: { children: ReactNode; wide?: boolean }) {
  return (
    <div className={`grid gap-3 ${wide ? 'grid-cols-2 sm:grid-cols-3 lg:grid-cols-5' : 'grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6'}`}>
      {children}
    </div>
  );
}

export function EmptyState({ icon, text }: { icon: string; text: string }) {
  return (
    <div className="py-16 text-center text-slate-400" data-testid="vault-empty">
      <span className="material-symbols-outlined text-4xl">{icon}</span>
      <p className="mt-2 text-sm">{text}</p>
    </div>
  );
}

export function SectionTitle({ icon, children, trailing }: { icon: string; children: ReactNode; trailing?: ReactNode }) {
  return (
    <div className="flex items-center gap-2 mb-2">
      <span className="material-symbols-outlined text-[18px] text-slate-400">{icon}</span>
      <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200">{children}</h3>
      {trailing && <div className="ms-auto">{trailing}</div>}
    </div>
  );
}

export function CardThumb({ card, onOpen, showSite }: { card: VaultCard; onOpen: () => void; showSite?: boolean }) {
  const [src, setSrc] = useState<string | null>(null);
  const isImage = card.content_type.startsWith('image/');
  useEffect(() => {
    if (!isImage) return;
    let url: string | null = null;
    let cancelled = false;
    getCardFile(card.id)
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
        {showSite && card.site_name && (
          <div className="text-[11px] font-semibold text-primary truncate" title={card.site_name}>{card.site_name}</div>
        )}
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
  cards: VaultCard[]; index: number; title: string; onIndex: (index: number) => void; onClose: () => void;
}) {
  const card = cards[index];
  const [src, setSrc] = useState<string | null>(null);
  const [blob, setBlob] = useState<Blob | null>(null);

  useEffect(() => {
    let url: string | null = null;
    let cancelled = false;
    setSrc(null);
    setBlob(null);
    getCardFile(card.id).then((value) => {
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
        {card.site_name && <span className="text-sm text-white/70">· {card.site_name}</span>}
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
        <button type="button" disabled={index === 0} onClick={() => onIndex(index - 1)} className="w-10 h-10 grid place-items-center rounded-full bg-white/10 text-white disabled:opacity-20" aria-label="הקודם">
          <span className="material-symbols-outlined">chevron_right</span>
        </button>
        <div className="flex-1 h-full min-w-0 rounded-xl overflow-hidden bg-white">
          {isImage
            ? <ImageZoomViewer src={src} className="h-full" />
            : src
              ? <iframe title={card.file_name ?? 'pdf'} src={src} className="w-full h-full" />
              : <div className="h-full grid place-items-center text-slate-400">טוען…</div>}
        </div>
        <button type="button" disabled={index === cards.length - 1} onClick={() => onIndex(index + 1)} className="w-10 h-10 grid place-items-center rounded-full bg-white/10 text-white disabled:opacity-20" aria-label="הבא">
          <span className="material-symbols-outlined">chevron_left</span>
        </button>
      </div>
    </div>
  );
}
