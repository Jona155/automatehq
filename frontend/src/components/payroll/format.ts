export function formatDateTime(iso: string | null | undefined) {
  if (!iso) return '';
  const date = new Date(iso);
  return date.toLocaleString('he-IL', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
}
