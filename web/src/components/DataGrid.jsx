import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowDown, ArrowUp, Columns3, Download, Search } from "lucide-react";
import { Button } from "./ui";

const ROW_H = 34;
const OVERSCAN = 8;
const WIDTH = { text: "11rem", number: "6rem", date: "10rem", datetime: "10.5rem", bool: "5.5rem", minutes: "8rem" };
const NUM = new Set(["number", "minutes"]);

export const movedText = (m) => {
  if (m === null || m === undefined) return "";
  if (m === 0) return "no change";
  const a = Math.abs(m), days = Math.floor(a / 1440), hours = Math.floor((a % 1440) / 60), mins = a % 60;
  const parts = [];
  if (days) parts.push(`${days} day${days === 1 ? "" : "s"}`);
  if (hours) parts.push(`${hours} h`);
  if (mins && !days) parts.push(`${mins} min`);
  return (m > 0 ? "+" : "-") + parts.join(" ");
};

/** Compact, sortable text for a cell (also what the global search looks at). */
export function cellText(col, value) {
  if (value === null || value === undefined || value === "") return "";
  if (col.type === "bool") return value ? "Yes" : "No";
  if (col.type === "datetime") return String(value).slice(0, 16).replace("T", " ");
  if (col.type === "date") return String(value).slice(0, 10);
  if (col.type === "minutes") return movedText(value);
  return String(value);
}

/** Date filter: "2026-12" (contains), ">2026-12-01" (on or after), "<2026-12-31" (on or before), "2026-12-01..2026-12-31". */
function dateMatches(value, text) {
  const d = value ? String(value).slice(0, 10) : "";
  const q = text.trim();
  if (!q) return true;
  if (!d) return false;
  if (q.includes("..")) { const [a, b] = q.split("..").map((x) => x.trim()); return (!a || d >= a) && (!b || d <= b); }
  if (q.startsWith(">=") || q.startsWith(">")) return d >= q.replace(/^>=?/, "").trim();
  if (q.startsWith("<=") || q.startsWith("<")) return d <= q.replace(/^<=?/, "").trim();
  return String(value).replace("T", " ").includes(q);
}

const csvEscape = (s) => (/[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s);

function download(name, text) {
  const url = URL.createObjectURL(new Blob(["\ufeff" + text], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/**
 * A read-only, Excel-style grid: row numbers, sticky header and first columns, click a header to sort, a filter row,
 * show/hide columns, search, Download CSV, and windowed rows so thousands of rows stay quick.
 */
export default function DataGrid({ sheet, columns, rows, total, truncated, cap, fileName }) {
  const [sort, setSort] = useState(null);                  // {key, dir}
  const [filters, setFilters] = useState({});              // key -> text | {from,to} | "yes"/"no"
  const [hidden, setHidden] = useState(() => new Set());
  const [search, setSearch] = useState("");
  const [menu, setMenu] = useState(false);
  const [scroll, setScroll] = useState({ top: 0, height: 520 });
  const box = useRef(null);

  useEffect(() => { setSort(null); setFilters({}); setHidden(new Set()); setSearch(""); if (box.current) box.current.scrollTop = 0; }, [sheet]);
  useEffect(() => {
    const el = box.current;
    if (!el) return undefined;
    const measure = () => setScroll((s) => ({ ...s, height: el.clientHeight }));
    measure();
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, [sheet]);

  const shown = columns.filter((c) => !hidden.has(c.key));
  const tableRem = 3.25 + 5 + shown.reduce((n, c) => n + parseFloat(WIDTH[c.type]), 0);   // a fixed-layout table needs its real width, or it shrinks to the screen
  // Dropdown filter for a text column with few distinct values.
  const choices = useMemo(() => {
    const out = {};
    for (const c of columns) {
      if (c.type !== "text") continue;
      const set = new Set();
      for (const r of rows) { const v = r[c.key]; if (v !== null && v !== undefined && v !== "") { set.add(String(v)); if (set.size > 12) break; } }
      if (set.size > 0 && set.size <= 12) out[c.key] = [...set].sort();
    }
    return out;
  }, [columns, rows]);

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase();
    let out = rows.filter((r) => {
      if (q && !columns.some((c) => cellText(c, r[c.key]).toLowerCase().includes(q))) return false;
      for (const c of columns) {
        const f = filters[c.key];
        if (f === undefined || f === "") continue;
        const v = r[c.key];
        if (c.type === "bool") { if (f === "yes" ? !v : !!v) return false; }
        else if (c.type === "date" || c.type === "datetime") { if (!dateMatches(v, String(f))) return false; }
        else if (choices[c.key]) { if (String(v ?? "") !== f) return false; }
        else if (!cellText(c, v).toLowerCase().includes(String(f).toLowerCase())) return false;
      }
      return true;
    });
    if (sort) {
      const col = columns.find((c) => c.key === sort.key);
      const dir = sort.dir === "asc" ? 1 : -1;
      out = [...out].sort((a, b) => {
        const x = a[sort.key], y = b[sort.key];
        const nx = x === null || x === undefined || x === "", ny = y === null || y === undefined || y === "";
        if (nx || ny) return nx === ny ? 0 : nx ? 1 : -1;               // empty cells last either way
        if (NUM.has(col.type)) return (x - y) * dir;
        if (col.type === "bool") return ((x ? 1 : 0) - (y ? 1 : 0)) * dir;
        return String(x).localeCompare(String(y), undefined, { numeric: true, sensitivity: "base" }) * dir;
      });
    }
    return out;
  }, [rows, columns, filters, search, sort, choices]);

  const nextSort = (key) => setSort((s) => (!s || s.key !== key ? { key, dir: "asc" } : s.dir === "asc" ? { key, dir: "desc" } : null));
  const setFilter = (key, value) => setFilters((f) => ({ ...f, [key]: value }));
  const anyFilter = search || Object.values(filters).some((f) => f);

  const first = Math.max(0, Math.floor(scroll.top / ROW_H) - OVERSCAN);
  const last = Math.min(visible.length, Math.ceil((scroll.top + scroll.height) / ROW_H) + OVERSCAN);
  const slice = visible.slice(first, last);

  const exportCsv = () => {
    const head = shown.map((c) => csvEscape(c.label)).join(",");
    const lines = visible.map((r) => shown.map((c) => {
      const v = r[c.key];
      if (c.type === "bool") return v ? "Yes" : "No";
      if (c.type === "minutes") return v === null || v === undefined ? "" : String(v);
      return csvEscape(v === null || v === undefined ? "" : String(v).replace("T", " "));
    }).join(","));
    download(`${fileName || sheet}.csv`, [head, ...lines].join("\r\n"));
  };

  const cell = (c, r) => {
    const text = cellText(c, r[c.key]);
    const style = c.key.startsWith("old_") ? "line-through text-gray-500" : c.key.startsWith("new_") ? "font-semibold" : "";
    const tone = c.type === "minutes" && r[c.key] ? (r[c.key] > 0 ? "text-amber-800" : "text-blue-800") : "";
    return <span className={`block truncate ${style} ${tone}`} title={text}>{c.type === "bool" ? (r[c.key] ? "✓" : "") : text}</span>;
  };

  return (
    <div className="space-y-2" data-grid={sheet}>
      <div className="flex flex-wrap items-center gap-2">
        <label className="relative">
          <Search size={14} className="pointer-events-none absolute left-2 top-2.5 text-gray-500" />
          <input aria-label="Search all columns" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search all columns"
            className="w-56 rounded-md border border-gray-300 bg-white py-2 pl-7 pr-2 text-sm" />
        </label>
        <div className="relative">
          <Button variant="outline" size="sm" aria-expanded={menu} onClick={() => setMenu(!menu)}><Columns3 size={14} /> Columns ({shown.length}/{columns.length})</Button>
          {menu && (
            <div role="menu" className="absolute z-30 mt-1 max-h-72 w-60 overflow-auto rounded-md border border-gray-300 bg-white p-2 shadow-lg">
              {columns.map((c) => (
                <label key={c.key} className="flex items-center gap-2 px-1 py-1 text-sm">
                  <input type="checkbox" checked={!hidden.has(c.key)} onChange={(e) => setHidden((h) => { const n = new Set(h); if (e.target.checked) n.delete(c.key); else n.add(c.key); return n; })} /> {c.label}
                </label>
              ))}
              <button type="button" className="mt-1 text-xs underline" onClick={() => setHidden(new Set())}>Show all</button>
            </div>
          )}
        </div>
        <Button variant="outline" size="sm" onClick={exportCsv} disabled={visible.length === 0}><Download size={14} /> Download CSV</Button>
        {anyFilter && <Button variant="ghost" size="sm" onClick={() => { setFilters({}); setSearch(""); }}>Clear filters</Button>}
        <span className="ml-auto text-sm text-gray-600" aria-live="polite">{visible.length === rows.length ? `${rows.length} rows` : `${visible.length} of ${rows.length} rows`}</span>
      </div>
      {truncated && <p className="rounded-md border border-amber-200 bg-amber-50 p-2 text-sm text-amber-900">Only the first {cap} rows are loaded. Use the page for this data to see the rest.</p>}

      <div ref={box} onScroll={(e) => setScroll({ top: e.currentTarget.scrollTop, height: e.currentTarget.clientHeight })}
        className="relative max-h-[68vh] min-h-[16rem] overflow-auto rounded-md border-2 border-gray-300 bg-white" tabIndex={0} aria-label={`${sheet} data`}>
        <table className="border-separate border-spacing-0 text-sm" style={{ tableLayout: "fixed", width: `${tableRem}rem` }}>
          <colgroup><col style={{ width: "3.25rem" }} />{shown.map((c) => <col key={c.key} style={{ width: WIDTH[c.type] }} />)}<col style={{ width: "5rem" }} /></colgroup>
          <thead>
            <tr>
              <th className="sticky left-0 top-0 z-20 border-b border-r border-gray-300 bg-gray-100 px-2 py-2 text-right text-xs font-medium text-gray-500">#</th>
              {shown.map((c, i) => (
                <th key={c.key} className={`sticky top-0 border-b border-r border-gray-300 bg-gray-100 px-0 py-0 text-left ${i === 0 ? "left-[3.25rem] z-20" : "z-10"}`}
                  aria-sort={sort?.key === c.key ? (sort.dir === "asc" ? "ascending" : "descending") : "none"}>
                  <button type="button" onClick={() => nextSort(c.key)} className="flex w-full items-center gap-1 px-2 py-2 text-left font-semibold hover:bg-gray-200">
                    <span className="truncate">{c.label}</span>
                    {sort?.key === c.key && (sort.dir === "asc" ? <ArrowUp size={12} /> : <ArrowDown size={12} />)}
                  </button>
                </th>
              ))}
              <th className="sticky top-0 z-10 border-b border-gray-300 bg-gray-100 px-2 py-2 text-left font-semibold">Open</th>
            </tr>
            <tr>
              <th className="sticky left-0 top-[2.4rem] z-20 border-b border-r border-gray-300 bg-gray-50" />
              {shown.map((c, i) => (
                <th key={c.key} className={`sticky top-[2.4rem] border-b border-r border-gray-300 bg-gray-50 p-1 font-normal ${i === 0 ? "left-[3.25rem] z-20" : "z-10"}`}>
                  {c.type === "bool" ? (
                    <select aria-label={`Filter ${c.label}`} className="w-full rounded border border-gray-300 bg-white px-1 py-1 text-xs" value={filters[c.key] || ""} onChange={(e) => setFilter(c.key, e.target.value)}>
                      <option value="">Any</option><option value="yes">Yes</option><option value="no">No</option>
                    </select>
                  ) : c.type === "date" || c.type === "datetime" ? (
                    <input aria-label={`Filter ${c.label}`} title="Type 2026-12 to match, >2026-12-01 for on or after, <2026-12-31 for on or before, or 2026-12-01..2026-12-31"
                      placeholder=">2026-12-01" className="w-full rounded border border-gray-300 bg-white px-1 py-1 text-xs" value={filters[c.key] || ""} onChange={(e) => setFilter(c.key, e.target.value)} />
                  ) : choices[c.key] ? (
                    <select aria-label={`Filter ${c.label}`} className="w-full rounded border border-gray-300 bg-white px-1 py-1 text-xs" value={filters[c.key] || ""} onChange={(e) => setFilter(c.key, e.target.value)}>
                      <option value="">Any</option>{choices[c.key].map((v) => <option key={v} value={v}>{v}</option>)}
                    </select>
                  ) : (
                    <input aria-label={`Filter ${c.label}`} placeholder="contains…" className="w-full rounded border border-gray-300 bg-white px-1 py-1 text-xs" value={filters[c.key] || ""} onChange={(e) => setFilter(c.key, e.target.value)} />
                  )}
                </th>
              ))}
              <th className="sticky top-[2.4rem] z-10 border-b border-gray-300 bg-gray-50" />
            </tr>
          </thead>
          <tbody>
            {first > 0 && <tr aria-hidden="true" style={{ height: first * ROW_H }}><td colSpan={shown.length + 2} /></tr>}
            {slice.map((r, k) => {
              const idx = first + k;
              const band = idx % 2 ? "bg-gray-50" : "bg-white";
              return (
                <tr key={idx} style={{ height: ROW_H }} className={band} data-row>
                  <td className={`sticky left-0 z-10 border-b border-r border-gray-200 px-2 text-right text-xs text-gray-500 ${band}`}>{idx + 1}</td>
                  {shown.map((c, i) => (
                    <td key={c.key} className={`overflow-hidden whitespace-nowrap border-b border-r border-gray-200 px-2 ${i === 0 ? `sticky left-[3.25rem] z-10 font-medium ${band}` : ""} ${NUM.has(c.type) ? "text-right tabular-nums" : ""}`}>{cell(c, r)}</td>
                  ))}
                  <td className="border-b border-gray-200 px-2">{r._link ? <Link className="text-blue-800 underline" to={r._link}>Open</Link> : null}</td>
                </tr>
              );
            })}
            {last < visible.length && <tr aria-hidden="true" style={{ height: (visible.length - last) * ROW_H }}><td colSpan={shown.length + 2} /></tr>}
          </tbody>
        </table>
        {visible.length === 0 && <p className="p-6 text-center text-sm text-gray-600">{rows.length === 0 ? "Nothing here yet." : "No rows match the filters."}</p>}
      </div>
    </div>
  );
}
