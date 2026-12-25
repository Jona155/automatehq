import type { AxiosError } from 'axios';
import type { Apartment, ApartmentStatus } from '../../api/apartments';

export const STATUS_LABEL: Record<ApartmentStatus, string> = {
  ACTIVE: 'פעילה',
  MAINTENANCE: 'בשיפוץ',
  CLOSED: 'סגורה',
};

const STATUS_CLASS: Record<ApartmentStatus, string> = {
  ACTIVE: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300',
  MAINTENANCE: 'bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300',
  CLOSED: 'bg-slate-100 text-slate-600 dark:bg-slate-700/60 dark:text-slate-300',
};

export function StatusPill({ status }: { status: ApartmentStatus }) {
  return (
    <span className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-medium ${STATUS_CLASS[status]}`}>
      {STATUS_LABEL[status]}
    </span>
  );
}

/** How full the apartment is; red once more people live there than it has beds. */
export function Occupancy({ apartment }: { apartment: Apartment }) {
  const count = apartment.residents.length;
  const { capacity } = apartment;
  if (!capacity) {
    return <div className="text-sm text-slate-600 dark:text-slate-300">{count} דיירים</div>;
  }
  const over = count > capacity;
  return (
    <div>
      <div className="flex items-baseline justify-between text-sm">
        <span className="text-slate-600 dark:text-slate-300">
          <b className="font-semibold text-slate-900 dark:text-white">{count}</b> מתוך {capacity} מיטות
        </span>
        <span className={`text-xs font-medium ${over ? 'text-red-600 dark:text-red-400' : 'text-slate-500 dark:text-slate-400'}`}>
          {over ? `חריגה של ${count - capacity}` : count === capacity ? 'מלאה' : `${capacity - count} פנויות`}
        </span>
      </div>
      <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-700">
        <div
          className={`h-full rounded-full ${over ? 'bg-red-500' : 'bg-primary'}`}
          style={{ width: `${Math.min(100, (count / capacity) * 100)}%` }}
        />
      </div>
    </div>
  );
}

export const inputClass =
  'w-full px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-sm text-slate-900 dark:text-white outline-none focus:ring-2 focus:ring-primary/40';

export const primaryButton =
  'inline-flex items-center justify-center gap-1.5 rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-white hover:bg-primary/90 disabled:opacity-60 disabled:cursor-not-allowed';

export const secondaryButton =
  'inline-flex items-center justify-center gap-1.5 rounded-lg border border-slate-200 dark:border-slate-700 px-4 py-2 text-sm text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-60';

export const errorMessage = (error: unknown, fallback: string) =>
  (error as AxiosError<{ message?: string }>).response?.data?.message || fallback;

/** 'YYYY-MM-DD' -> 'DD/MM/YYYY' */
export const formatDay = (day: string) => day.split('-').reverse().join('/');

/** Today in Israel as 'YYYY-MM-DD', the same day the server uses. */
export const todayInIsrael = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Jerusalem' }).format(new Date());

/** Whole sums without agorot, others with two digits. */
export const shekels = (amount: number) =>
  `₪${amount.toLocaleString('he-IL', { minimumFractionDigits: Number.isInteger(amount) ? 0 : 2, maximumFractionDigits: 2 })}`;

export const cardClass = 'rounded-xl border border-slate-200/70 bg-white dark:border-slate-700/60 dark:bg-[#1a2a35]';
