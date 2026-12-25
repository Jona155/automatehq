import { useEffect, useMemo, useState } from 'react';
import { Link, Navigate, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { getGroups, type Apartment, type ApartmentGroup } from '../api/apartments';
import ApartmentFormModal from '../components/apartments/ApartmentFormModal';
import GroupsModal from '../components/apartments/GroupsModal';
import ItemFeed from '../components/apartments/ItemFeed';
import { StatusPill, cardClass, inputClass, primaryButton, secondaryButton, shekels } from '../components/apartments/shared';
import LoadingIndicator from '../components/LoadingIndicator';
import { useApartmentData } from '../hooks/useApartmentData';
import { useApartments } from '../hooks/useApartments';

/** Everything about an apartment a person might type in the search box. */
const searchText = (apartment: Apartment) => [
  apartment.name,
  apartment.address,
  apartment.landlord_name,
  apartment.landlord_phone,
  ...apartment.sites.map((site) => site.site_name),
  ...apartment.residents.map((resident) => resident.full_name),
].filter(Boolean).join(' ').toLowerCase();

function ApartmentList({ apartments }: { apartments: Apartment[] }) {
  const [search, setSearch] = useState('');
  const [showClosed, setShowClosed] = useState(false);
  const visible = useMemo(() => {
    const query = search.trim().toLowerCase();
    return apartments.filter((apartment) =>
      (showClosed || apartment.status !== 'CLOSED') && (!query || searchText(apartment).includes(query)));
  }, [apartments, search, showClosed]);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-4">
        <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="חיפוש לפי דירה, כתובת, עובד או אתר…" className={`${inputClass} max-w-md`} />
        {apartments.some((apartment) => apartment.status === 'CLOSED') && (
          <label className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-300">
            <input type="checkbox" checked={showClosed} onChange={(event) => setShowClosed(event.target.checked)} className="size-4 accent-primary" />
            גם דירות סגורות
          </label>
        )}
      </div>
      {visible.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 p-10 text-center text-sm text-slate-500 dark:border-slate-700 dark:text-slate-400">
          {apartments.length === 0 ? 'עדיין אין דירות. אפשר להתחיל בהוספת הדירה הראשונה.' : 'לא נמצאו דירות'}
        </div>
      ) : (
        <ul className={`${cardClass} divide-y divide-slate-100 overflow-hidden dark:divide-slate-700/60`}>
          {visible.map((apartment) => {
            const count = apartment.residents.length;
            const over = apartment.capacity !== null && count > apartment.capacity;
            return (
              <li key={apartment.id}>
                <Link to={apartment.id} data-testid="apartment-row" className="flex items-center gap-4 px-4 py-3 hover:bg-slate-50 dark:hover:bg-slate-800/60">
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="truncate font-semibold text-slate-900 dark:text-white">{apartment.name}</span>
                      {apartment.status !== 'ACTIVE' && <StatusPill status={apartment.status} />}
                    </div>
                    <div className="truncate text-xs text-slate-500 dark:text-slate-400">
                      {[apartment.address, apartment.sites.map((site) => site.site_name).join(', ')].filter(Boolean).join(' · ') || 'ללא כתובת'}
                    </div>
                  </div>
                  {apartment.open_issues > 0 && (
                    <span className="shrink-0 rounded-full bg-rose-50 px-2 py-0.5 text-xs font-medium text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">
                      {apartment.open_issues === 1 ? 'תקלה פתוחה' : `${apartment.open_issues} תקלות`}
                    </span>
                  )}
                  <span className="hidden w-28 shrink-0 text-end text-sm text-slate-600 sm:block dark:text-slate-300" title="הוצאות החודש">
                    {apartment.month_expenses > 0 ? shekels(apartment.month_expenses) : ''}
                  </span>
                  <span className={`w-16 shrink-0 text-end text-sm ${over ? 'font-semibold text-red-600 dark:text-red-400' : 'text-slate-600 dark:text-slate-300'}`} title="דיירים מתוך מיטות">
                    <span dir="ltr">{apartment.capacity ? `${count} / ${apartment.capacity}` : count}</span>
                    <span className="material-symbols-outlined ms-1 align-middle text-base text-slate-400">bed</span>
                  </span>
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

export default function ApartmentsPage() {
  const { businessCode } = useParams();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const access = useApartments();
  const canEdit = access?.can_edit ?? false;
  const { apartments, sites, error, reload } = useApartmentData(access?.can_view ?? false);
  const [adding, setAdding] = useState(false);
  const [groups, setGroups] = useState<ApartmentGroup[] | null>(null);
  const [showGroups, setShowGroups] = useState(false);
  const inbox = params.get('view') !== 'list';

  useEffect(() => {
    if (canEdit) getGroups().then(setGroups).catch(() => {});
  }, [canEdit]);

  if (access && !access.can_view) return <Navigate to={`/${businessCode}/dashboard`} replace />;
  if (!access || (!apartments && !error)) return <LoadingIndicator />;

  return (
    <div className="mx-auto flex w-full max-w-5xl flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-semibold text-slate-900 dark:text-white">דירות</h1>
        <div role="tablist" className="inline-flex rounded-lg bg-slate-100 p-0.5 dark:bg-slate-900/60">
          {([[true, 'מה חדש'], [false, 'כל הדירות']] as const).map(([value, label]) => (
            <button key={label} type="button" role="tab" aria-selected={inbox === value} onClick={() => setParams(value ? {} : { view: 'list' })} className={`rounded-md px-4 py-1.5 text-sm font-medium ${inbox === value ? 'bg-white text-primary shadow-sm dark:bg-slate-700' : 'text-slate-500 dark:text-slate-400'}`}>
              {label}
            </button>
          ))}
        </div>
        {canEdit && (
          <div className="ms-auto flex items-center gap-2">
            {groups && (
              <button type="button" onClick={() => setShowGroups(true)} className={secondaryButton}>
                <span className={`size-2 rounded-full ${groups.length ? 'bg-emerald-500' : 'bg-slate-300'}`} />
                {groups.length === 0 ? 'חיבור קבוצת WhatsApp' : groups.length === 1 ? groups[0].name : `${groups.length} קבוצות WhatsApp`}
              </button>
            )}
            <button type="button" onClick={() => setAdding(true)} className={primaryButton}>
              <span className="material-symbols-outlined text-base">add</span>
              דירה
            </button>
          </div>
        )}
      </div>

      {error && <div role="alert" className="rounded-xl bg-red-50 p-4 text-center text-red-600 dark:bg-red-500/10">{error}</div>}
      {apartments && (inbox
        ? <ItemFeed apartments={apartments} canEdit={canEdit} onChanged={reload} />
        : <ApartmentList apartments={apartments} />)}

      {showGroups && groups && <GroupsModal groups={groups} onChange={setGroups} onClose={() => setShowGroups(false)} />}
      {adding && (
        <ApartmentFormModal apartment={null} sites={sites} onClose={() => setAdding(false)} onSaved={(saved) => navigate(saved.id)} />
      )}
    </div>
  );
}
