import { useMemo, useState } from 'react';
import type { ReportModel } from '../../api/siteReports';
import ReportGrid, { type GridCellView, type GridSelection } from '../reports/ReportGrid';
import { formatCellValue } from '../../utils/reportCells';

const posKey = (row: number, col: number) => `${row}:${col}`;
const noop = () => {};

interface ReportSheetViewProps {
  model: ReportModel;
  /** Distinguishes sheets so the grid refits its columns (and remembers widths per sheet). */
  sheetKey: string;
  /** Employee whose cell is selected, so the page can follow them (notes, cards). */
  onEmployeeSelect?: (employeeId: string | null) => void;
}

/** A released report, read only: the same grid as the report editor, no editing. */
export default function ReportSheetView({ model, sheetKey, onEmployeeSelect }: ReportSheetViewProps) {
  const [selection, setSelection] = useState<GridSelection | null>(null);

  const { cells, byPos } = useMemo(() => {
    const map = new Map<string, GridCellView>();
    const index = new Map<string, ReportModel['cells'][number]>();
    model.cells.forEach((cell) => {
      const key = posKey(cell.row, cell.col);
      index.set(key, cell);
      map.set(key, {
        row: cell.row,
        col: cell.col,
        text: formatCellValue(cell.value, cell.number_format),
        kind: cell.kind,
        editable: false,
        fill: cell.fill,
        bold: cell.bold,
        hasNote: Boolean(cell.note),
      });
    });
    return { cells: map, byPos: index };
  }, [model]);

  const employeeAt = useMemo(() => {
    const byCol = new Map<number, ReportModel['employees'][number]>();
    const byRow = new Map<number, ReportModel['employees'][number]>();
    model.employees.forEach((employee) => {
      if (employee.col) byCol.set(employee.col, employee);
      if (employee.row) byRow.set(employee.row, employee);
    });
    return (row: number, col: number) =>
      model.orientation === 'employees_as_columns' ? byCol.get(col) ?? null : byRow.get(row) ?? null;
  }, [model]);

  const focus = selection?.focus ?? null;
  const focused = focus ? byPos.get(posKey(focus.row, focus.col)) : undefined;
  const focusedView = focus ? cells.get(posKey(focus.row, focus.col)) : undefined;
  const focusedEmployee = focus ? employeeAt(focus.row, focus.col) : null;

  const handleSelection = (next: GridSelection) => {
    setSelection(next);
    const employee = employeeAt(next.focus.row, next.focus.col);
    onEmployeeSelect?.(employee?.id ?? null);
  };

  return (
    <div className="flex flex-col h-full min-h-0">
      <div
        data-testid="hub-value-bar"
        className="shrink-0 mb-2 flex items-start gap-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 py-1.5 text-sm min-h-[2.25rem]"
      >
        {!focus && <span className="text-slate-400">בחרו תא כדי לראות את הערך וההערה שלו</span>}
        {focus && (
          <>
            <span className="shrink-0 text-xs text-slate-500 dark:text-slate-400 pt-0.5 max-w-[45%] truncate">
              {focusedEmployee
                ? `${focusedEmployee.full_name}${focusedEmployee.passport_id ? ` · ${focusedEmployee.passport_id}` : ''}${focused?.day ? ` · יום ${focused.day}` : ''}`
                : focused?.kind === 'calculated' ? 'תא מחושב' : 'תא'}
            </span>
            <span className="w-px self-stretch bg-slate-200 dark:bg-slate-700" />
            <span className="flex-1 min-w-0 font-semibold text-slate-900 dark:text-white whitespace-pre-wrap break-words">
              {focusedView?.text || <span className="font-normal text-slate-400">ריק</span>}
            </span>
            {focused?.note && (
              <span className="shrink-0 max-w-[40%] rounded-md bg-rose-50 dark:bg-rose-900/30 text-rose-800 dark:text-rose-200 px-2 py-0.5 text-xs whitespace-pre-wrap">
                {focused.note}
              </span>
            )}
          </>
        )}
      </div>
      <div className="flex-1 min-h-0">
        <ReportGrid
          rowCount={model.row_count}
          colCount={model.col_count}
          cells={cells}
          colWidths={model.col_widths}
          stickyRows={model.report_type === 'summary' ? 2 : 1}
          fullWidthFromRow={model.instruction_row}
          selection={selection}
          onSelectionChange={handleSelection}
          onEdit={noop}
          onUndo={noop}
          onRedo={noop}
          onNotice={noop}
          storageKey={`payroll-hub-widths:${model.report_type}`}
          autoFitKey={sheetKey}
        />
      </div>
    </div>
  );
}
