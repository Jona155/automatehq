import { useMemo, useState } from 'react';
import type { AxiosError } from 'axios';
import { addResidents, type Apartment, type ApartmentDetails, type MoveConflict } from '../../api/apartments';
import type { Employee, Site } from '../../types';
import { errorMessage, inputClass, primaryButton, secondaryButton, todayInIsrael } from './shared';

const MAX_ROWS = 100;

interface Props {
  apartment: Apartment;
  /** Every apartment, to show where each worker lives now. */
  apartments: Apartment[];
  /** Active employees. */
  employees: Employee[];
  sites: Site[];
  onClose: () => void;
  onAdded: (updated: ApartmentDetails, count: number) => void;
}

export default function AddResidentsPanel({ apartment, apartments, employees, sites, onClose, onAdded }: Props) {
  const linkedSites = useMemo(() => new Set(apartment.sites.map((site) => site.id)), [apartment.sites]);
  const [linkedOnly, setLinkedOnly] = useState(linkedSites.size > 0);
  const [search, setSearch] = useState('');
  const [selected, setSelected] = useState<string[]>([]);
  const [moveIn, setMoveIn] = useState(todayInIsrael);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const siteNames = useMemo(() => new Map(sites.map((site) => [site.id, site.site_name])), [sites]);
  const livesIn = useMemo(
    () => new Map(apartments.flatMap((item) => item.residents.map((resident) => [resident.employee_id, item] as const))),
    [apartments],
  );

  const matches = useMemo(() => {
    const query = search.trim().toLowerCase();
    return employees
      .filter((employee) => livesIn.get(employee.id)?.id !== apartment.id)
      .filter((employee) => !linkedOnly || linkedSites.has(employee.site_id))
      .filter((employee) => !query
        || `${employee.full_name} ${employee.passport_id ?? ''} ${siteNames.get(employee.site_id) ?? ''}`.toLowerCase().includes(query))
      // Workers without an apartment first.
      .sort((a, b) => Number(livesIn.has(a.id)) - Number(livesIn.has(b.id)) || a.full_name.localeCompare(b.full_name, 'he'));
  }, [employees, livesIn, apartment.id, linkedOnly, linkedSites, search, siteNames]);

  const toggle = (id: string) =>
    setSelected((current) => (current.includes(id) ? current.filter((item) => item !== id) : [...current, id]));

  const save = async (confirmMove = false) => {
    setSaving(true);
    setError(null);
    try {
      const updated = await addResidents(apartment.id, { employee_ids: selected, move_in_date: moveIn, confirm_move: confirmMove });
      onAdded(updated, selected.length);
    } catch (caught) {
      const conflicts = (caught as AxiosError<{ data?: { conflicts?: MoveConflict[] } }>).response?.data?.data?.conflicts;
      if (conflicts?.length && !confirmMove) {
        const lines = conflicts.map((item) => `${item.full_name} (${item.apartment_name ?? 'דירה אחרת'})`).join('\n');
        if (window.confirm(`העובדים הבאים גרים כרגע בדירה אחרת:\n${lines}\n\nלהעביר אותם לדירה הזאת?`)) {
          await save(true);
          return;
        }
      } else {
        setError(errorMessage(caught, 'שגיאה בשיוך העובדים'));
      }
      setSaving(false);
    }
  };

  const total = apartment.residents.length + selected.length;
  const over = apartment.capacity !== null && total > apartment.capacity;

  return (
    <div className="space-y-3 rounded-xl border border-primary/30 bg-primary/5 p-4">
      <div className="flex flex-wrap items-center gap-3">
        <input
          autoFocus
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="חיפוש לפי שם, דרכון או אתר…"
          className={`${inputClass} min-w-48 flex-1`}
        />
        <label className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-300">
          תאריך כניסה
          <input type="date" value={moveIn} max={todayInIsrael()} onChange={(event) => setMoveIn(event.target.value)} className={`${inputClass} !w-auto`} />
        </label>
      </div>
      {linkedSites.size > 0 && (
        <label className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-300">
          <input type="checkbox" checked={linkedOnly} onChange={(event) => setLinkedOnly(event.target.checked)} className="size-4 accent-primary" />
          רק עובדים מהאתרים של הדירה
        </label>
      )}
      <div className="max-h-60 divide-y divide-slate-100 overflow-y-auto rounded-lg border border-slate-200 bg-white dark:divide-slate-800 dark:border-slate-700 dark:bg-slate-900">
        {matches.slice(0, MAX_ROWS).map((employee) => {
          const current = livesIn.get(employee.id);
          return (
            <label key={employee.id} className="flex cursor-pointer items-center gap-3 px-3 py-2 text-sm hover:bg-slate-50 dark:hover:bg-slate-800">
              <input type="checkbox" checked={selected.includes(employee.id)} onChange={() => toggle(employee.id)} className="size-4 shrink-0 accent-primary" />
              <span className="min-w-0 flex-1 truncate text-slate-900 dark:text-white">{employee.full_name}</span>
              <span className="max-w-[35%] truncate text-xs text-slate-500 dark:text-slate-400">{siteNames.get(employee.site_id) ?? ''}</span>
              {current && <span className="max-w-[35%] shrink-0 truncate rounded bg-amber-50 px-1.5 py-0.5 text-xs text-amber-700 dark:bg-amber-500/10 dark:text-amber-300">גר ב{current.name}</span>}
            </label>
          );
        })}
        {matches.length === 0 && <div className="p-6 text-center text-sm text-slate-400">לא נמצאו עובדים</div>}
        {matches.length > MAX_ROWS && (
          <div className="p-2 text-center text-xs text-slate-500">מוצגים {MAX_ROWS} מתוך {matches.length}. אפשר לצמצם בחיפוש.</div>
        )}
      </div>
      {over && <div className="text-sm text-amber-700 dark:text-amber-300">שימו לב: יהיו {total} דיירים על {apartment.capacity} מיטות.</div>}
      {error && <div role="alert" className="text-sm text-red-600 dark:text-red-300">{error}</div>}
      <div className="flex justify-end gap-2">
        <button type="button" onClick={onClose} disabled={saving} className={secondaryButton}>ביטול</button>
        <button type="button" onClick={() => save()} disabled={saving || !selected.length || !moveIn} className={primaryButton}>
          {saving ? 'שומר…' : selected.length ? `הכנסת ${selected.length} לדירה` : 'בחרו עובדים'}
        </button>
      </div>
    </div>
  );
}
