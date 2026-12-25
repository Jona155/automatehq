import { useEffect, useState, type ReactNode } from 'react';
import {
  deleteStay,
  getApartment,
  moveOutResident,
  type Apartment,
  type ApartmentDetails,
  type ApartmentResident,
} from '../../api/apartments';
import type { Employee, Site } from '../../types';
import Modal from '../Modal';
import AddResidentsPanel from './AddResidentsPanel';
import { Occupancy, StatusPill, errorMessage, formatDay, inputClass, primaryButton, secondaryButton, todayInIsrael } from './shared';

interface Props {
  apartment: Apartment;
  apartments: Apartment[];
  employees: Employee[];
  sites: Site[];
  canEdit: boolean;
  onClose: () => void;
  onEdit: () => void;
  /** Something changed on the server; the page reloads its list. */
  onChanged: (message: string) => void;
}

function Detail({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-slate-500 dark:text-slate-400">{label}</dt>
      <dd className="mt-0.5 text-sm text-slate-900 dark:text-white">{children || '—'}</dd>
    </div>
  );
}

export default function ApartmentDetailsModal({ apartment, apartments, employees, sites, canEdit, onClose, onEdit, onChanged }: Props) {
  const [past, setPast] = useState<ApartmentResident[] | null>(null);
  const [adding, setAdding] = useState(false);
  const [leaving, setLeaving] = useState<{ id: string; date: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // The list has everything but the history.
  useEffect(() => {
    let cancelled = false;
    getApartment(apartment.id)
      .then((details) => { if (!cancelled) setPast(details.past_residents); })
      .catch((caught) => { if (!cancelled) setError(errorMessage(caught, 'שגיאה בטעינת ההיסטוריה')); });
    return () => { cancelled = true; };
  }, [apartment.id]);

  const run = async (action: () => Promise<ApartmentDetails>, message: string) => {
    setBusy(true);
    setError(null);
    try {
      setPast((await action()).past_residents);
      setLeaving(null);
      onChanged(message);
    } catch (caught) {
      setError(errorMessage(caught, 'הפעולה נכשלה'));
    } finally {
      setBusy(false);
    }
  };

  const remove = (stay: ApartmentResident) => {
    if (!window.confirm(`למחוק את הרישום של ${stay.full_name}? מתאים רק לרישום בטעות, הוא לא יישמר בהיסטוריה.`)) return;
    run(() => deleteStay(apartment.id, stay.id), 'הרישום נמחק');
  };

  const deleteButton = (stay: ApartmentResident) => (
    <button type="button" disabled={busy} onClick={() => remove(stay)} title="מחיקת רישום שגוי" aria-label={`מחיקת הרישום של ${stay.full_name}`} className="rounded-md p-1.5 text-slate-400 hover:bg-red-50 hover:text-red-500 dark:hover:bg-red-500/10">
      <span className="material-symbols-outlined block text-lg">delete</span>
    </button>
  );

  return (
    <Modal isOpen onClose={() => !busy && onClose()} title={apartment.name} maxWidth="4xl">
      <div className="space-y-6">
        <section>
          <div className="mb-4 flex items-center justify-between gap-3">
            <StatusPill status={apartment.status} />
            {canEdit && (
              <button type="button" onClick={onEdit} className={secondaryButton}>
                <span className="material-symbols-outlined text-base">edit</span>
                עריכת פרטים
              </button>
            )}
          </div>
          <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
            <Detail label="כתובת">{apartment.address}</Detail>
            <Detail label="בעל הדירה">{apartment.landlord_name}</Detail>
            <Detail label="טלפון בעל הדירה">
              {apartment.landlord_phone && <a dir="ltr" href={`tel:${apartment.landlord_phone}`} className="text-primary hover:underline">{apartment.landlord_phone}</a>}
            </Detail>
            <Detail label="שכר דירה חודשי">{apartment.monthly_rent !== null && `₪${apartment.monthly_rent.toLocaleString('he-IL')}`}</Detail>
            <div className="col-span-2 sm:col-span-4">
              <Detail label="אתרים">{apartment.sites.map((site) => site.site_name).join(', ')}</Detail>
            </div>
            {apartment.notes && (
              <div className="col-span-2 sm:col-span-4">
                <Detail label="הערות"><span className="whitespace-pre-wrap">{apartment.notes}</span></Detail>
              </div>
            )}
          </dl>
        </section>

        <section className="space-y-3">
          <div className="flex items-center justify-between gap-3">
            <h3 className="font-semibold text-slate-900 dark:text-white">דיירים</h3>
            {canEdit && apartment.status === 'ACTIVE' && !adding && (
              <button type="button" onClick={() => setAdding(true)} className={primaryButton}>
                <span className="material-symbols-outlined text-base">person_add</span>
                הוספת דיירים
              </button>
            )}
          </div>
          <Occupancy apartment={apartment} />
          {error && <div role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-600 dark:bg-red-500/10 dark:text-red-300">{error}</div>}
          {adding && (
            <AddResidentsPanel
              apartment={apartment}
              apartments={apartments}
              employees={employees}
              sites={sites}
              onClose={() => setAdding(false)}
              onAdded={(updated, count) => {
                setAdding(false);
                setPast(updated.past_residents);
                onChanged(count === 1 ? 'הדייר נוסף לדירה' : `${count} דיירים נוספו לדירה`);
              }}
            />
          )}
          {apartment.residents.length === 0 ? (
            <div className="rounded-lg border border-dashed border-slate-200 p-6 text-center text-sm text-slate-400 dark:border-slate-700">אין דיירים בדירה</div>
          ) : (
            <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200 dark:divide-slate-800 dark:border-slate-700">
              {apartment.residents.map((resident) => (
                <li key={resident.id} className="px-3 py-2">
                  <div className="flex items-center gap-3">
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2 text-sm font-medium text-slate-900 dark:text-white">
                        <span className="truncate">{resident.full_name}</span>
                        {!resident.employee_is_active && (
                          <span className="shrink-0 rounded bg-red-50 px-1.5 py-0.5 text-xs font-normal text-red-600 dark:bg-red-500/10 dark:text-red-300">עובד לא פעיל</span>
                        )}
                      </div>
                      <div className="truncate text-xs text-slate-500 dark:text-slate-400">
                        {resident.site_name ? `${resident.site_name} · ` : ''}מאז {formatDay(resident.move_in_date)}
                      </div>
                    </div>
                    {canEdit && (
                      <>
                        <button type="button" disabled={busy} onClick={() => setLeaving({ id: resident.id, date: todayInIsrael() })} className="shrink-0 rounded-md px-2.5 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-700">
                          יציאה מהדירה
                        </button>
                        {deleteButton(resident)}
                      </>
                    )}
                  </div>
                  {leaving?.id === resident.id && (
                    <div className="mt-2 flex flex-wrap items-center gap-2 rounded-lg bg-slate-50 p-2 text-sm dark:bg-slate-900/50">
                      <label className="flex items-center gap-2 text-slate-600 dark:text-slate-300">
                        תאריך יציאה
                        <input type="date" value={leaving.date} min={resident.move_in_date} max={todayInIsrael()} onChange={(event) => setLeaving({ ...leaving, date: event.target.value })} className={`${inputClass} !w-auto`} />
                      </label>
                      <button type="button" disabled={busy || !leaving.date} onClick={() => run(() => moveOutResident(apartment.id, leaving.id, leaving.date), `${resident.full_name}: היציאה נרשמה`)} className={primaryButton}>אישור</button>
                      <button type="button" disabled={busy} onClick={() => setLeaving(null)} className={secondaryButton}>ביטול</button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>

        {past !== null && past.length > 0 && (
          <details>
            <summary className="cursor-pointer text-sm font-medium text-slate-600 dark:text-slate-300">דיירים קודמים ({past.length})</summary>
            <ul className="mt-2 divide-y divide-slate-100 dark:divide-slate-800">
              {past.map((stay) => (
                <li key={stay.id} className="flex items-center gap-3 py-1.5 text-sm">
                  <span className="min-w-0 flex-1 truncate text-slate-700 dark:text-slate-200">{stay.full_name}</span>
                  <span className="text-xs text-slate-500 dark:text-slate-400">
                    {formatDay(stay.move_in_date)} עד {stay.move_out_date && formatDay(stay.move_out_date)}
                  </span>
                  {canEdit && deleteButton(stay)}
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
    </Modal>
  );
}
