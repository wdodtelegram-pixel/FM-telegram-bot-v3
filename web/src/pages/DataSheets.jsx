import { useState } from "react";
import { ErrorBox, Spinner } from "../components/ui";
import DataGrid from "../components/DataGrid";
import { useApi } from "../hooks";

const SHEETS = [
  ["scheduled", "Scheduled & events"], ["operations", "Operations calendar"], ["defects", "Defect reports"],
  ["major", "Major maintenance"], ["landscaping", "Landscaping visits"], ["changes", "Date changes"],
];
const NOTE = {
  changes: "Every recommended date that was accepted on the Review dates page: the old dates (struck through), the new dates, how far the start moved, the clash it avoided, and who accepted it.",
  scheduled: "Every scheduled item and event. Read-only: use Open to edit an item, so its clash and assignment checks still apply.",
};

/** The Data tab of the Dashboard: every store as an Excel-style sheet, with sheet tabs along the bottom. */
export default function DataSheets() {
  const [sheet, setSheet] = useState(() => { const h = window.location.hash.split("/")[1]; return SHEETS.some(([k]) => k === h) ? h : "scheduled"; });
  const { data, error, loading } = useApi(`/data/${sheet}`);
  const pick = (k) => { setSheet(k); try { window.history.replaceState(null, "", `#data/${k}`); } catch { /* ignore */ } };
  return (
    <div className="space-y-3">
      {NOTE[sheet] && <p className="text-sm text-gray-600">{NOTE[sheet]}</p>}
      <ErrorBox>{error}</ErrorBox>
      {loading && !data ? <Spinner /> : data && data.sheet === sheet && (
        <DataGrid sheet={sheet} columns={data.columns} rows={data.rows} total={data.total} truncated={data.truncated} cap={data.cap} fileName={`fm-control-${sheet}`} />
      )}
      <div role="tablist" aria-label="Sheets" className="flex flex-wrap gap-1 border-t border-gray-300 pt-2">
        {SHEETS.map(([k, label]) => (
          <button key={k} type="button" role="tab" aria-selected={sheet === k} onClick={() => pick(k)}
            className={`rounded-t-md border px-3 py-1.5 text-sm ${sheet === k ? "border-gray-400 border-t-2 border-t-green-700 bg-white font-semibold" : "border-gray-200 bg-gray-100 text-gray-700 hover:bg-gray-200"}`}>{label}</button>
        ))}
      </div>
    </div>
  );
}
