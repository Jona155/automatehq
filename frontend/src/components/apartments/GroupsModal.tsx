import { useEffect, useState } from 'react';
import { getAvailableGroups, linkGroup, unlinkGroup, type ApartmentGroup } from '../../api/apartments';
import Modal from '../Modal';
import SearchableSelect from '../SearchableSelect';
import { errorMessage, inputClass, primaryButton } from './shared';

interface Props {
  groups: ApartmentGroup[];
  onChange: (groups: ApartmentGroup[]) => void;
  onClose: () => void;
}

/** Which WhatsApp groups are read for the apartments. */
export default function GroupsModal({ groups, onChange, onClose }: Props) {
  const [available, setAvailable] = useState<{ chat_id: string; name: string }[] | null>(null);
  const [chosen, setChosen] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    getAvailableGroups()
      .then((found) => { if (!cancelled) setAvailable(found); })
      .catch((caught) => { if (!cancelled) setError(errorMessage(caught, 'לא ניתן לטעון את הקבוצות')); });
    return () => { cancelled = true; };
  }, [groups]);

  const run = async (action: () => Promise<ApartmentGroup[]>) => {
    setBusy(true);
    setError(null);
    try {
      onChange(await action());
      setChosen('');
    } catch (caught) {
      setError(errorMessage(caught, 'הפעולה נכשלה'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal isOpen onClose={onClose} title="קבוצות WhatsApp של הדירות" maxWidth="lg">
      <div className="space-y-4 text-sm">
        <p className="text-slate-600 dark:text-slate-300">
          קבלות, תקלות ועדכונים שנשלחים לקבוצה נקלטים מכאן והלאה, משויכים לדירה ונשמרים ב-Drive. המערכת רק קוראת ולא כותבת בקבוצה.
        </p>
        {groups.length > 0 && (
          <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200 dark:divide-slate-800 dark:border-slate-700">
            {groups.map((group) => (
              <li key={group.id} className="flex items-center gap-2 px-3 py-2">
                <span className="size-2 rounded-full bg-emerald-500" />
                <span className="flex-1 truncate font-medium text-slate-900 dark:text-white">{group.name}</span>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => { if (window.confirm(`להפסיק לקרוא את ${group.name}? מה שכבר נקלט יישאר.`)) void run(() => unlinkGroup(group.id)); }}
                  className="text-xs text-slate-500 hover:text-red-600"
                >
                  ניתוק
                </button>
              </li>
            ))}
          </ul>
        )}
        {!available && !error && <p className="text-slate-400">טוען קבוצות…</p>}
        {available && (
          <div className="flex items-center gap-2">
            <SearchableSelect
              options={available.map((group) => ({ value: group.chat_id, label: group.name }))}
              value={chosen}
              onChange={setChosen}
              placeholder={available.length ? 'בחירת קבוצה…' : 'אין קבוצות פנויות'}
              ariaLabel="קבוצה"
              className={inputClass}
            />
            <button type="button" disabled={busy || !chosen} onClick={() => run(() => linkGroup(chosen))} className={primaryButton}>חיבור</button>
          </div>
        )}
        {error && <div role="alert" className="rounded-lg bg-red-50 p-3 text-red-600 dark:bg-red-500/10 dark:text-red-300">{error}</div>}
      </div>
    </Modal>
  );
}
