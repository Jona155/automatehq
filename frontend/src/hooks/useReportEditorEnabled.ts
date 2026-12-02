import { useEffect, useState } from 'react';
import { getReportEditorEnabled } from '../api/siteReports';

/** True once the server confirms the report editor is switched on. */
export function useReportEditorEnabled(skip = false): boolean {
  const [enabled, setEnabled] = useState(false);
  useEffect(() => {
    if (skip) return;
    let cancelled = false;
    getReportEditorEnabled().then((value) => {
      if (!cancelled) setEnabled(value);
    });
    return () => {
      cancelled = true;
    };
  }, [skip]);
  return enabled;
}
