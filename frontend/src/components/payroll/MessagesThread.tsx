import { useEffect, useRef, useState } from 'react';
import { hubErrorMessage, syncHubMessages, type HubContacts, type HubMessage } from '../../api/payrollHub';
import { formatDateTime } from './NotesThread';

interface MessagesThreadProps {
  siteId: string;
  month: string;
  messages: HubMessage[];
  contacts: HubContacts;
  onMessages: (messages: HubMessage[]) => void;
  onNotice: (message: string, type: 'success' | 'error' | 'info') => void;
  onSend?: () => void;
}

/** What was sent to the contractor and what they answered (WhatsApp), as a conversation. */
export default function MessagesThread({ siteId, month, messages, contacts, onMessages, onNotice, onSend }: MessagesThreadProps) {
  const [syncing, setSyncing] = useState(false);
  const endRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: 'end' });
  }, [messages.length]);

  const refresh = async () => {
    setSyncing(true);
    try {
      const result = await syncHubMessages(siteId, month);
      onMessages(result.messages);
      if (!result.listener_configured) onNotice('שירות הוואטסאפ לא מוגדר — אי אפשר לקרוא תשובות', 'info');
      else onNotice(result.added ? `${result.added} תשובות חדשות` : 'אין תשובות חדשות', result.added ? 'success' : 'info');
    } catch (err) {
      onNotice(hubErrorMessage(err, 'בדיקת התשובות נכשלה'), 'error');
    } finally {
      setSyncing(false);
    }
  };

  const hasWhatsAppSend = messages.some((m) => m.direction === 'OUT' && m.channel === 'WHATSAPP' && m.status === 'SENT');

  return (
    <div className="flex flex-col h-full min-h-0" data-testid="messages-thread">
      <div className="shrink-0 rounded-lg bg-slate-50 dark:bg-slate-900 px-3 py-2 text-xs text-slate-600 dark:text-slate-300 flex items-start gap-2">
        <div className="flex-1 min-w-0 space-y-0.5">
          <div className="font-semibold text-slate-700 dark:text-slate-200">{contacts.contractor_name ?? 'קבלן האתר'}</div>
          <div dir="ltr" className="text-end">{contacts.phone ? `+${contacts.phone}` : 'אין טלפון'}</div>
          <div dir="ltr" className="text-end truncate">{contacts.emails.join(', ') || 'אין מייל'}</div>
        </div>
        <button
          type="button"
          onClick={() => { void refresh(); }}
          disabled={syncing || !hasWhatsAppSend}
          title={hasWhatsAppSend ? 'בדיקת תשובות חדשות בוואטסאפ' : 'תשובות נקראות אחרי שליחה בוואטסאפ'}
          data-testid="messages-refresh"
          className="shrink-0 w-8 h-8 grid place-items-center rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 disabled:opacity-40"
        >
          <span className={`material-symbols-outlined text-[18px] ${syncing ? 'animate-spin' : ''}`}>sync</span>
        </button>
      </div>

      <div className="flex-1 min-h-0 overflow-y-auto py-3 space-y-2">
        {messages.length === 0 && (
          <div className="text-center py-8 text-slate-400">
            <span className="material-symbols-outlined text-3xl">forum</span>
            <p className="text-sm mt-1">לא נשלחו עדיין דוחות לקבלן</p>
          </div>
        )}
        {messages.map((m) => {
          const incoming = m.direction === 'IN';
          return (
            <div key={m.id} className={`flex ${incoming ? 'justify-end' : 'justify-start'}`} data-testid={incoming ? 'message-reply' : 'message-item'}>
              <div
                className={`max-w-[88%] rounded-2xl px-3 py-2 text-sm shadow-sm ${
                  incoming
                    ? 'bg-emerald-50 dark:bg-emerald-900/30 border border-emerald-200 dark:border-emerald-800 rounded-tl-sm'
                    : m.status === 'FAILED'
                      ? 'bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-tr-sm'
                      : 'bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-tr-sm'
                }`}
              >
                <div className="flex items-center gap-1.5 text-[11px] text-slate-500">
                  <span className="material-symbols-outlined text-[14px]">{m.channel === 'WHATSAPP' ? 'chat' : 'mail'}</span>
                  <span className="font-semibold text-slate-700 dark:text-slate-200">
                    {incoming ? (m.sender_name || contacts.contractor_name || 'הקבלן') : (m.sent_by ?? '')}
                  </span>
                  <span className="ms-auto ps-2">{formatDateTime(m.created_at)}</span>
                </div>
                {m.attachments.length > 0 && (
                  <div className="mt-1 flex flex-wrap gap-1">
                    {m.attachments.map((a) => (
                      <span key={a} className="inline-flex items-center gap-0.5 rounded bg-slate-100 dark:bg-slate-700 text-slate-700 dark:text-slate-200 px-1.5 py-px text-[11px]">
                        <span className="material-symbols-outlined text-[13px]">{incoming ? 'image' : 'attach_file'}</span>
                        {incoming ? 'קובץ מצורף בוואטסאפ' : a}
                      </span>
                    ))}
                  </div>
                )}
                {m.body && <p className="mt-1 whitespace-pre-wrap break-words text-slate-800 dark:text-slate-100">{m.body}</p>}
                {!incoming && (
                  <div className={`mt-1 text-[11px] font-semibold ${m.status === 'FAILED' ? 'text-red-600' : 'text-emerald-600'}`}>
                    {m.status === 'FAILED'
                      ? `נכשל: ${m.error ?? ''}`
                      : <>נשלח אל <bdi dir="ltr">{m.channel === 'WHATSAPP' ? `+${m.counterpart}` : m.counterpart}</bdi></>}
                  </div>
                )}
              </div>
            </div>
          );
        })}
        <div ref={endRef} />
      </div>

      <div className="shrink-0 border-t border-slate-200 dark:border-slate-700 pt-2 space-y-1.5">
        {onSend && (
          <button
            type="button"
            onClick={onSend}
            className="w-full h-8 rounded-md bg-primary text-white text-sm font-semibold inline-flex items-center justify-center gap-1.5"
          >
            <span className="material-symbols-outlined text-[16px]">send</span>
            שליחת דוחות לקבלן
          </button>
        )}
        <p className="text-[11px] text-slate-400 text-center">
          תשובות בוואטסאפ מופיעות כאן אוטומטית. תשובות למייל לא נקלטות.
        </p>
      </div>
    </div>
  );
}
