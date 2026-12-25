import { useMemo, useState, type FormEvent, type ReactNode } from 'react';
import {
  createApartment,
  updateApartment,
  type Apartment,
  type ApartmentDetails,
  type ApartmentStatus,
} from '../../api/apartments';
import type { Site } from '../../types';
import Modal from '../Modal';
import SearchableMultiSelect from '../SearchableMultiSelect';
import { STATUS_LABEL, errorMessage, inputClass, primaryButton, secondaryButton } from './shared';

interface Props {
  /** The apartment to edit; null to add one. */
  apartment: Apartment | null;
  sites: Site[];
  onClose: () => void;
  onSaved: (saved: ApartmentDetails) => void;
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-sm font-medium text-slate-700 dark:text-slate-300">{label}</span>
      {children}
    </label>
  );
}

/** Mount it only while open, so every opening starts from fresh values. */
export default function ApartmentFormModal({ apartment, sites, onClose, onSaved }: Props) {
  const [form, setForm] = useState({
    name: apartment?.name ?? '',
    address: apartment?.address ?? '',
    landlord_name: apartment?.landlord_name ?? '',
    landlord_phone: apartment?.landlord_phone ?? '',
    monthly_rent: apartment?.monthly_rent?.toString() ?? '',
    capacity: apartment?.capacity?.toString() ?? '',
    status: apartment?.status ?? ('ACTIVE' as ApartmentStatus),
    notes: apartment?.notes ?? '',
  });
  const [siteIds, setSiteIds] = useState(() => apartment?.sites.map((site) => site.id) ?? []);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const text = (key: Exclude<keyof typeof form, 'status'>) => ({
    value: form[key],
    onChange: (event: { target: { value: string } }) => setForm((current) => ({ ...current, [key]: event.target.value })),
    className: inputClass,
  });

  // Inactive sites are offered only when already linked, so they can be removed.
  const siteOptions = useMemo(() => {
    const linked = new Set(apartment?.sites.map((site) => site.id));
    return sites
      .filter((site) => site.is_active || linked.has(site.id))
      .sort((a, b) => a.site_name.localeCompare(b.site_name, 'he'))
      .map((site) => ({ value: site.id, label: site.is_active ? site.site_name : `${site.site_name} (לא פעיל)` }));
  }, [sites, apartment]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setSaving(true);
    setError(null);
    const payload = {
      ...form,
      monthly_rent: form.monthly_rent === '' ? null : Number(form.monthly_rent),
      capacity: form.capacity === '' ? null : Number(form.capacity),
      site_ids: siteIds,
    };
    try {
      onSaved(apartment ? await updateApartment(apartment.id, payload) : await createApartment(payload));
    } catch (caught) {
      setError(errorMessage(caught, 'שגיאה בשמירת הדירה'));
      setSaving(false);
    }
  };

  return (
    <Modal isOpen onClose={() => !saving && onClose()} title={apartment ? 'עריכת דירה' : 'הוספת דירה'} maxWidth="lg">
      <form onSubmit={submit} className="space-y-4">
        <Field label="שם הדירה *">
          <input {...text('name')} required maxLength={200} autoFocus placeholder="שם קצר שכולם מכירים, למשל הרצל 12" />
        </Field>
        <Field label="כתובת">
          <input {...text('address')} placeholder="רחוב, מספר, דירה, עיר" />
        </Field>
        <Field label="מספר מיטות">
          <input {...text('capacity')} type="number" min={1} max={500} step={1} />
        </Field>
        <details open={apartment !== null}>
          <summary className="cursor-pointer text-sm font-medium text-primary">פרטים נוספים</summary>
          <div className="mt-4 space-y-4">
            <div className="grid grid-cols-2 gap-4">
              <Field label="שכר דירה חודשי (₪)">
                <input {...text('monthly_rent')} type="number" min={0} step="0.01" />
              </Field>
              <Field label="שם בעל הדירה">
                <input {...text('landlord_name')} />
              </Field>
              <Field label="טלפון בעל הדירה">
                <input {...text('landlord_phone')} type="tel" dir="ltr" />
              </Field>
            </div>
            <div>
              <span className="mb-1.5 block text-sm font-medium text-slate-700 dark:text-slate-300">אתרים שהדירה משמשת</span>
              <SearchableMultiSelect
                options={siteOptions}
                selected={siteIds}
                onChange={setSiteIds}
                icon="apartment"
                searchPlaceholder="חיפוש אתרים…"
                allLabel="ללא אתרים"
              />
            </div>
            <Field label="סטטוס">
              <select
                value={form.status}
                onChange={(event) => setForm({ ...form, status: event.target.value as ApartmentStatus })}
                className={inputClass}
              >
                {Object.entries(STATUS_LABEL).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </Field>
            <Field label="הערות">
              <textarea {...text('notes')} rows={2} maxLength={2000} />
            </Field>
          </div>
        </details>
        {error && <div role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-600 dark:bg-red-500/10 dark:text-red-300">{error}</div>}
        <div className="flex justify-end gap-2 pt-2">
          <button type="button" onClick={onClose} disabled={saving} className={secondaryButton}>ביטול</button>
          <button type="submit" disabled={saving} className={primaryButton}>{saving ? 'שומר…' : 'שמירה'}</button>
        </div>
      </form>
    </Modal>
  );
}
