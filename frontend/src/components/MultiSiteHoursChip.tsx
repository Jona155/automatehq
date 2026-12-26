import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import type { MultiSiteHours } from '../types';

export const formatHours = (hours: number) => (Number.isInteger(hours) ? String(hours) : hours.toFixed(1));

interface Props {
  info: MultiSiteHours;
  /** The site the screen is about, marked "(אתר זה)" in the breakdown. */
  currentSiteId?: string;
  className?: string;
}

/**
 * The employee's hours across every site this month, for an employee who worked
 * at more than one. Shown next to a site's own figure, never instead of it;
 * a click opens the hours per site.
 */
export default function MultiSiteHoursChip({ info, currentSiteId, className = '' }: Props) {
  const [open, setOpen] = useState(false);
  const [position, setPosition] = useState<{ top: number; left: number } | null>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const popoverRef = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    if (!open || !buttonRef.current) return;
    const rect = buttonRef.current.getBoundingClientRect();
    const width = 240;
    const height = popoverRef.current?.offsetHeight ?? 160;
    const below = rect.bottom + 6 + height <= window.innerHeight;
    setPosition({
      top: below ? rect.bottom + 6 : Math.max(8, rect.top - 6 - height),
      left: Math.min(Math.max(8, rect.right - width), window.innerWidth - width - 8),
    });
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const close = (event: Event) => {
      const target = event.target as Node;
      if (buttonRef.current?.contains(target) || popoverRef.current?.contains(target)) return;
      setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') setOpen(false); };
    const onScroll = () => setOpen(false);
    document.addEventListener('mousedown', close);
    document.addEventListener('keydown', onKey);
    window.addEventListener('scroll', onScroll, true);
    window.addEventListener('resize', onScroll);
    return () => {
      document.removeEventListener('mousedown', close);
      document.removeEventListener('keydown', onKey);
      window.removeEventListener('scroll', onScroll, true);
      window.removeEventListener('resize', onScroll);
    };
  }, [open]);

  return (
    <>
      <button
        ref={buttonRef}
        type="button"
        data-testid="multi-site-hours"
        onClick={(event) => { event.stopPropagation(); setOpen((v) => !v); }}
        // Inside a clickable row (analytics), Enter or Space here must not open the row too.
        onKeyDown={(event) => { if (event.key === 'Enter' || event.key === ' ') event.stopPropagation(); }}
        aria-expanded={open}
        title="העובד עבד החודש ביותר מאתר אחד"
        className={`inline-flex items-center gap-0.5 whitespace-nowrap rounded-full bg-[#DDEBF7] px-2 py-0.5 text-xs font-semibold text-[#1e4e79] hover:bg-[#cfe2f3] dark:bg-sky-900/40 dark:text-sky-200 ${className}`}
      >
        בכל האתרים {formatHours(info.total)}
        <span className="material-symbols-outlined text-sm leading-none">{open ? 'expand_less' : 'expand_more'}</span>
      </button>
      {open && createPortal(
        <div
          ref={popoverRef}
          dir="rtl"
          role="dialog"
          aria-label="שעות לפי אתר"
          // React events bubble through the portal to the chip's parents.
          onClick={(event) => event.stopPropagation()}
          style={{ position: 'fixed', top: position?.top ?? -9999, left: position?.left ?? -9999, width: 240 }}
          className="z-[1000] rounded-lg border border-slate-200 bg-white p-3 text-xs text-slate-700 shadow-lg dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
        >
          <div className="mb-1.5 font-semibold text-slate-500 dark:text-slate-400">שעות לפי אתר החודש</div>
          {info.sites.map((site) => (
            <div key={site.site_id ?? 'none'} className="flex justify-between gap-3 py-0.5">
              <span className="truncate">
                {site.site_name ?? 'ללא אתר'}
                {currentSiteId && site.site_id === currentSiteId && <span className="text-slate-400"> (אתר זה)</span>}
              </span>
              <span className="font-semibold tabular-nums">{formatHours(site.hours)}</span>
            </div>
          ))}
          <div className="mt-1.5 flex justify-between border-t border-slate-200 pt-1.5 font-bold dark:border-slate-700">
            <span>סה״כ בחודש</span>
            <span className="tabular-nums">{formatHours(info.total)}</span>
          </div>
        </div>,
        document.body,
      )}
    </>
  );
}
