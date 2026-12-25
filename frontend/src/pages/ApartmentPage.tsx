import { useState } from 'react';
import { Link, Navigate, useParams } from 'react-router-dom';
import ApartmentFormModal from '../components/apartments/ApartmentFormModal';
import ApartmentInfo from '../components/apartments/ApartmentInfo';
import ItemFeed from '../components/apartments/ItemFeed';
import { StatusPill, cardClass, secondaryButton, shekels } from '../components/apartments/shared';
import LoadingIndicator from '../components/LoadingIndicator';
import { useApartmentData } from '../hooks/useApartmentData';
import { useApartments } from '../hooks/useApartments';
import { useDrive } from '../hooks/useDrive';
import { useToast } from '../hooks/useToast';

/** One apartment: what came in about it, and beside it who lives there. */
export default function ApartmentPage() {
  const { businessCode, apartmentId } = useParams();
  const access = useApartments();
  const { can_see_apartments: hasDrive } = useDrive();
  const { apartments, sites, employees, error, reload } = useApartmentData(access?.can_view ?? false);
  const { showToast, ToastContainer } = useToast();
  const [editing, setEditing] = useState(false);

  if (access && !access.can_view) return <Navigate to={`/${businessCode}/dashboard`} replace />;
  if (error && !apartments) return <div role="alert" className="rounded-xl bg-red-50 p-6 text-center text-red-600 dark:bg-red-500/10">{error}</div>;
  if (!access || !apartments) return <LoadingIndicator />;
  const apartment = apartments.find((item) => item.id === apartmentId);
  if (!apartment) return <Navigate to={`/${businessCode}/apartments?view=list`} replace />;

  const changed = (message: string) => {
    showToast(message, 'success');
    void reload();
  };

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-4">
      <ToastContainer />
      <div className="flex flex-wrap items-center gap-3">
        <Link to={`/${businessCode}/apartments?view=list`} aria-label="חזרה לכל הדירות" className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800">
          <span className="material-symbols-outlined block">arrow_forward</span>
        </Link>
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <h1 className="truncate text-2xl font-semibold text-slate-900 dark:text-white">{apartment.name}</h1>
            {apartment.status !== 'ACTIVE' && <StatusPill status={apartment.status} />}
          </div>
          <p className="text-sm text-slate-500 dark:text-slate-400">
            {[apartment.address, `הוצאות החודש ${shekels(apartment.month_expenses)}`].filter(Boolean).join(' · ')}
          </p>
        </div>
        <div className="ms-auto flex gap-2">
          {hasDrive && (
            <Link to={`/${businessCode}/drive?by=apartments&apartment=${apartment.id}`} className={secondaryButton}>
              <span className="material-symbols-outlined text-base">cloud</span>התיקייה ב-Drive
            </Link>
          )}
          {access.can_edit && (
            <button type="button" onClick={() => setEditing(true)} className={secondaryButton}>
              <span className="material-symbols-outlined text-base">edit</span>עריכה
            </button>
          )}
        </div>
      </div>

      <div className="grid items-start gap-4 lg:grid-cols-[1fr_22rem]">
        <ItemFeed key={apartment.id} apartmentId={apartment.id} apartments={apartments} canEdit={access.can_edit} onChanged={reload} />
        <aside className={`${cardClass} p-4`}>
          <ApartmentInfo key={apartment.id} apartment={apartment} apartments={apartments} employees={employees} sites={sites} canEdit={access.can_edit} onChanged={changed} />
        </aside>
      </div>

      {editing && (
        <ApartmentFormModal
          apartment={apartment}
          sites={sites}
          onClose={() => setEditing(false)}
          onSaved={() => { setEditing(false); changed('הדירה עודכנה'); }}
        />
      )}
    </div>
  );
}
