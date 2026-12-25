import { useCallback, useEffect, useMemo, useState } from 'react';
import { Navigate, useParams } from 'react-router-dom';
import { getApartments, type Apartment, type ApartmentStatus } from '../api/apartments';
import { getEmployees } from '../api/employees';
import { getSites } from '../api/sites';
import ApartmentDetailsModal from '../components/apartments/ApartmentDetailsModal';
import ApartmentFormModal from '../components/apartments/ApartmentFormModal';
import { Occupancy, STATUS_LABEL, StatusPill, errorMessage, inputClass, primaryButton } from '../components/apartments/shared';
import LoadingIndicator from '../components/LoadingIndicator';
import SearchableSelect from '../components/SearchableSelect';
import { useApartments } from '../hooks/useApartments';
import { useToast } from '../hooks/useToast';
import type { Employee, Site } from '../types';

type StatusFilter = 'OPEN' | ApartmentStatus;

const FILTERS: [StatusFilter, string][] = [
  ['OPEN', 'פתוחות'],
  ['MAINTENANCE', STATUS_LABEL.MAINTENANCE],
  ['CLOSED', 'סגורות'],
];

/** Everything about an apartment a person might type in the search box. */
const searchText = (apartment: Apartment) => [
  apartment.name,
  apartment.address,
  apartment.landlord_name,
  apartment.landlord_phone,
  ...apartment.sites.map((site) => site.site_name),
  ...apartment.residents.map((resident) => resident.full_name),
].filter(Boolean).join(' ').toLowerCase();

export default function ApartmentsPage() {
  const { businessCode } = useParams();
  const access = useApartments();
  const { showToast, ToastContainer } = useToast();
  const [apartments, setApartments] = useState<Apartment[]>([]);
  const [sites, setSites] = useState<Site[]>([]);
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('OPEN');
  const [siteFilter, setSiteFilter] = useState('');
  const [openId, setOpenId] = useState<string | null>(null);
  const [form, setForm] = useState<{ apartment: Apartment | null } | null>(null);

  const canView = access?.can_view ?? false;
  const canEdit = access?.can_edit ?? false;

  const load = useCallback(async () => {
    try {
      const [apartmentRows, siteRows, employeeRows] = await Promise.all([
        getApartments(), getSites({ active: false }), getEmployees({ active: true }),
      ]);
      setApartments(apartmentRows);
      setSites(siteRows);
      setEmployees(employeeRows);
      setLoadError(null);
    } catch (error) {
      setLoadError(errorMessage(error, 'שגיאה בטעינת הדירות'));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (canView) load();
  }, [canView, load]);

  const reload = (message: string) => {
    showToast(message, 'success');
    getApartments().then(setApartments).catch((error) => showToast(errorMessage(error, 'שגיאה בטעינת הדירות'), 'error'));
  };

  const visible = useMemo(() => {
    const query = search.trim().toLowerCase();
    return apartments.filter((apartment) =>
      (statusFilter === 'OPEN' ? apartment.status !== 'CLOSED' : apartment.status === statusFilter)
      && (!siteFilter || apartment.sites.some((site) => site.id === siteFilter))
      && (!query || searchText(apartment).includes(query)));
  }, [apartments, search, statusFilter, siteFilter]);

  const siteOptions = useMemo(() => {
    const used = new Map(apartments.flatMap((apartment) => apartment.sites.map((site) => [site.id, site.site_name] as const)));
    return [
      { value: '', label: 'כל האתרים' },
      ...[...used].map(([value, label]) => ({ value, label })).sort((a, b) => a.label.localeCompare(b.label, 'he')),
    ];
  }, [apartments]);

  const totals = useMemo(() => {
    const active = apartments.filter((apartment) => apartment.status === 'ACTIVE');
    return {
      active: active.length,
      residents: apartments.reduce((sum, apartment) => sum + apartment.residents.length, 0),
      // Beds that can take someone now; an overfull apartment does not cancel out free beds elsewhere.
      free: active.reduce((sum, apartment) => sum + Math.max(0, (apartment.capacity ?? 0) - apartment.residents.length), 0),
    };
  }, [apartments]);

  if (access && !access.can_view) return <Navigate to={`/${businessCode}/dashboard`} replace />;
  if (!access || loading) return <LoadingIndicator />;

  const opened = apartments.find((apartment) => apartment.id === openId);

  return (
    <div className="flex flex-col gap-5">
      <ToastContainer />
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="mb-1 text-2xl font-semibold text-slate-900 dark:text-white">דירות</h1>
          <p className="text-sm text-slate-500 dark:text-slate-400">הדירות של החברה, האתרים שהן משמשות ומי גר בכל אחת</p>
        </div>
        {canEdit && (
          <button type="button" onClick={() => setForm({ apartment: null })} className={primaryButton}>
            <span className="material-symbols-outlined text-base">add</span>
            הוספת דירה
          </button>
        )}
      </div>

      {loadError ? (
        <div role="alert" className="rounded-xl bg-red-50 p-6 text-center text-red-600 dark:bg-red-500/10">{loadError}</div>
      ) : (
        <>
          <div className="grid grid-cols-3 gap-3">
            {([
              ['דירות פעילות', totals.active, 'home'],
              ['דיירים', totals.residents, 'group'],
              ['מיטות פנויות', totals.free, 'bed'],
            ] as const).map(([label, value, icon]) => (
              <div key={label} className="flex items-center gap-3 rounded-xl border border-slate-200/70 bg-white p-4 dark:border-slate-700/60 dark:bg-[#1a2a35]">
                <span className="material-symbols-outlined hidden text-primary sm:block">{icon}</span>
                <div>
                  <div className="text-2xl font-semibold text-slate-900 dark:text-white">{value}</div>
                  <div className="text-xs text-slate-500 dark:text-slate-400">{label}</div>
                </div>
              </div>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200/70 bg-white p-3 dark:border-slate-700/60 dark:bg-[#1a2a35]">
            <div className="inline-flex rounded-lg bg-slate-100 p-0.5 dark:bg-slate-900/60">
              {FILTERS.map(([value, label]) => (
                <button key={value} type="button" onClick={() => setStatusFilter(value)} aria-pressed={statusFilter === value} className={`rounded-md px-3 py-1.5 text-xs font-medium ${statusFilter === value ? 'bg-white text-primary shadow-sm dark:bg-slate-700' : 'text-slate-500 dark:text-slate-400'}`}>
                  {label}
                </button>
              ))}
            </div>
            <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="חיפוש לפי דירה, כתובת, עובד או אתר…" className={`${inputClass} min-w-56 flex-1`} />
            {siteOptions.length > 1 && (
              <SearchableSelect options={siteOptions} value={siteFilter} onChange={setSiteFilter} ariaLabel="סינון לפי אתר" className={`${inputClass} !w-48`} />
            )}
          </div>

          {visible.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300 p-12 text-center text-slate-500 dark:border-slate-700 dark:text-slate-400">
              {apartments.length === 0 ? 'עדיין אין דירות. אפשר להתחיל בהוספת הדירה הראשונה.' : 'לא נמצאו דירות'}
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {visible.map((apartment) => (
                <button key={apartment.id} type="button" onClick={() => setOpenId(apartment.id)} className="flex flex-col gap-3 rounded-xl border border-slate-200/70 bg-white p-4 text-start transition-shadow hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50 dark:border-slate-700/60 dark:bg-[#1a2a35]">
                  <div className="flex w-full items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="truncate font-semibold text-slate-900 dark:text-white">{apartment.name}</div>
                      <div className="truncate text-xs text-slate-500 dark:text-slate-400">{apartment.address || 'ללא כתובת'}</div>
                    </div>
                    {apartment.status !== 'ACTIVE' && <StatusPill status={apartment.status} />}
                  </div>
                  <div className="w-full"><Occupancy apartment={apartment} /></div>
                  <div className="flex w-full items-center gap-1.5 text-xs text-slate-500 dark:text-slate-400">
                    <span className="material-symbols-outlined text-base">apartment</span>
                    <span className="truncate">{apartment.sites.map((site) => site.site_name).join(', ') || 'ללא אתרים'}</span>
                  </div>
                </button>
              ))}
            </div>
          )}
        </>
      )}

      {opened && !form && (
        <ApartmentDetailsModal
          key={opened.id}
          apartment={opened}
          apartments={apartments}
          employees={employees}
          sites={sites}
          canEdit={canEdit}
          onClose={() => setOpenId(null)}
          onEdit={() => setForm({ apartment: opened })}
          onChanged={reload}
        />
      )}
      {form && (
        <ApartmentFormModal
          apartment={form.apartment}
          sites={sites}
          onClose={() => setForm(null)}
          onSaved={(saved) => {
            // Show the saved apartment at once, without waiting for the list.
            setApartments((current) => [...current.filter((item) => item.id !== saved.id), saved]);
            setOpenId(saved.id);
            setForm(null);
            reload(form.apartment ? 'הדירה עודכנה' : 'הדירה נוספה');
          }}
        />
      )}
    </div>
  );
}
