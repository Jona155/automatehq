import { useEffect, useState } from 'react';
import Modal from '../Modal';
import type { ReportType } from '../../api/siteReports';
import {
  hubErrorMessage,
  sendHubReports,
  type HubContacts,
  type HubMessage,
  type HubRelease,
} from '../../api/payrollHub';

const REPORT_LABELS: Record<ReportType, string> = { summary: 'סיכום חודשי', salary: 'דוח שכר' };

interface SendReportsDialogProps {
  isOpen: boolean;
  onClose: () => void;
  siteId: string;
  siteName: string;
  month: string;
  release: HubRelease;
  contacts: HubContacts;
  businessName: string;
  onSent: (messages: HubMessage[], ok: boolean, message: string) => void;
}

function defaultBody(siteName: string, month: string, businessName: string) {
  const [year, monthNumber] = month.split('-');
  return `שלום,\nמצורפים הדוחות של אתר ${siteName} לחודש ${monthNumber}/${year}.\nבברכה,\n${businessName}`.trim();
}

/** Send the released reports of a site-month to its contractor. */
export default function SendReportsDialog({
  isOpen, onClose, siteId, siteName, month, release, contacts, businessName, onSent,
}: SendReportsDialogProps) {
  const canWhatsApp = Boolean(contacts.phone);
  const canEmail = contacts.emails.length > 0;
  const available = (['summary', 'salary'] as ReportType[]).filter((type) => release.reports[type]);
  const [channel, setChannel] = useState<'WHATSAPP' | 'EMAIL'>(canWhatsApp ? 'WHATSAPP' : 'EMAIL');
  const [types, setTypes] = useState<ReportType[]>(available.includes('summary') ? ['summary'] : available.slice(0, 1));
  const [body, setBody] = useState(defaultBody(siteName, month, businessName));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!isOpen) return;
    setChannel(canWhatsApp ? 'WHATSAPP' : 'EMAIL');
    setTypes(available.includes('summary') ? ['summary'] : available.slice(0, 1));
    setBody(defaultBody(siteName, month, businessName));
    setError(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen, siteId, month]);

  const toggleType = (type: ReportType) =>
    setTypes((prev) => (prev.includes(type) ? prev.filter((t) => t !== type) : [...prev, type]));

  const recipient = channel === 'WHATSAPP' ? (contacts.phone ? `+${contacts.phone}` : null) : contacts.emails.join(', ') || null;

  const send = async () => {
    setBusy(true);
    setError(null);
    try {
      const messages = await sendHubReports(siteId, month, { channel, report_types: types, body });
      onSent(messages, true, 'הדוחות נשלחו');
      onClose();
    } catch (err) {
      const message = hubErrorMessage(err, 'השליחה נכשלה');
      setError(message);
      onSent([], false, message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal isOpen={isOpen} onClose={onClose} title={`שליחת דוחות · ${siteName}`} maxWidth="lg">
      <div className="space-y-4" dir="rtl" data-testid="send-dialog">
        <div>
          <div className="text-xs font-semibold text-slate-500 mb-1.5">ערוץ</div>
          <div className="grid grid-cols-2 gap-2">
            {([
              ['WHATSAPP', 'chat', 'WhatsApp', canWhatsApp],
              ['EMAIL', 'mail', 'מייל', canEmail],
            ] as const).map(([value, icon, label, enabled]) => (
              <button
                key={value}
                type="button"
                disabled={!enabled}
                onClick={() => setChannel(value)}
                className={`flex items-center gap-2 rounded-lg border px-3 py-2 text-sm font-semibold ${
                  channel === value
                    ? 'border-primary bg-primary/5 text-primary'
                    : 'border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200'
                } disabled:opacity-40 disabled:cursor-not-allowed`}
                title={enabled ? undefined : 'לא הוגדרו פרטי קשר לקבלן בערוץ זה'}
              >
                <span className="material-symbols-outlined text-[18px]">{icon}</span>
                {label}
              </button>
            ))}
          </div>
          <div className="mt-2 text-xs text-slate-500">
            {contacts.contractor_name && <span className="font-semibold">{contacts.contractor_name} · </span>}
            {recipient ? <span dir="ltr">{recipient}</span> : 'לא הוגדרו פרטי קשר לקבלן של האתר'}
          </div>
        </div>

        <div>
          <div className="text-xs font-semibold text-slate-500 mb-1.5">קבצים מצורפים (גרסה {release.version})</div>
          <div className="flex flex-wrap gap-2">
            {available.map((type) => (
              <label key={type} className="inline-flex items-center gap-2 rounded-md border border-slate-200 dark:border-slate-700 px-2.5 py-1.5 text-sm cursor-pointer">
                <input type="checkbox" className="accent-sky-600" checked={types.includes(type)} onChange={() => toggleType(type)} />
                <span className="material-symbols-outlined text-[16px] text-emerald-600">table_view</span>
                {REPORT_LABELS[type]}
              </label>
            ))}
          </div>
        </div>

        <div>
          <div className="text-xs font-semibold text-slate-500 mb-1.5">הודעה</div>
          <textarea
            value={body}
            onChange={(e) => setBody(e.target.value)}
            rows={5}
            className="w-full rounded-md border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-800 text-sm px-2 py-1.5"
          />
        </div>

        {error && <p className="text-sm text-red-600">{error}</p>}

        <div className="flex justify-end gap-2 pt-1">
          <button type="button" onClick={onClose} className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 text-sm font-semibold">
            ביטול
          </button>
          <button
            type="button"
            data-testid="send-submit"
            onClick={() => { void send(); }}
            disabled={busy || !recipient || types.length === 0}
            className="h-9 px-4 rounded-lg bg-primary text-white text-sm font-semibold inline-flex items-center gap-1.5 disabled:bg-slate-100 disabled:text-slate-400 dark:disabled:bg-slate-700"
          >
            <span className={`material-symbols-outlined text-[18px] ${busy ? 'animate-spin' : ''}`}>{busy ? 'progress_activity' : 'send'}</span>
            שליחה
          </button>
        </div>
      </div>
    </Modal>
  );
}
