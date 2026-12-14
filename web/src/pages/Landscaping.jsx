import { useState } from "react";
import { Link } from "react-router-dom";
import { MapPin, Pencil, Plus, Sprout, Upload } from "lucide-react";
import api, { errorMessage } from "../services/api";
import { Button, Card, ErrorBox, Input, Modal, Select, Spinner, useToast } from "../components/ui";
import CsvImportModal from "../components/CsvImport";
import LayoutImport from "../components/LayoutImport";
import ZoneMap, { PIN_COLOUR, pinState } from "../components/ZoneMap";
import useBlobUrl from "../lib/useBlobUrl";
import { fmt, useApi } from "../hooks";

const ZONE_NAME = { 1: "Zone 1", 2: "Zone 2", 3: "Zone 3", 4: "Zone 4" };
const thisMonth = () => new Date().toISOString().slice(0, 7);
const CELL = {
  planned: "border border-dashed border-gray-300 text-gray-500 bg-white",
  open: "bg-blue-100 text-blue-900 border border-blue-300",
  done: "bg-green-100 text-green-900 border border-green-300",
  overdue: "bg-red-100 text-red-900 border border-red-400 font-semibold",
};
const CELL_WORD = { planned: "Planned, no item yet", open: "Scheduled", done: "Done", overdue: "Overdue" };

function AreaModal({ area, onClose, onDone }) {
  const [form, setForm] = useState({ zone: String(area?.zone || 1), name: area?.name || "", tasks: area?.tasks || "", week: String(area?.week || 1) });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const toast = useToast();
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const run = async (fn, ok) => {
    setBusy(true); setError("");
    try { await fn(); toast(ok); onDone(); onClose(); } catch (e) { setError(errorMessage(e)); setConfirmDelete(false); } finally { setBusy(false); }
  };
  return (
    <Modal title={area ? `Edit ${area.name}` : "Add an area"} onClose={onClose}>
      <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); run(() => (area ? api.patch(`/landscaping/areas/${area.id}`, form) : api.post("/landscaping/areas", form)), area ? "Saved" : "Area added"); }}>
        <div className="grid grid-cols-2 gap-3">
          <Select label="Zone" value={form.zone} onChange={set("zone")}>{[1, 2, 3, 4].map((z) => <option key={z} value={z}>{ZONE_NAME[z]}</option>)}</Select>
          <Select label="Visited in week" value={form.week} onChange={set("week")}>{[1, 2, 3, 4, 5].map((w) => <option key={w} value={w}>Week {w} (the {["1st", "2nd", "3rd", "4th", "5th"][w - 1]} Monday)</option>)}</Select>
        </div>
        <Input label="Area name" value={form.name} onChange={set("name")} required />
        <Input label="Work done there" value={form.tasks} onChange={set("tasks")} placeholder="Trimming & pruning of shrubs, weeding" />
        <ErrorBox>{error}</ErrorBox>
        <div className="flex items-center justify-between gap-2">
          {area ? (confirmDelete
            ? <span className="inline-flex items-center gap-2 text-sm">Delete the area? Its visits stay as ordinary items.
                <Button variant="danger" size="sm" disabled={busy} onClick={() => run(() => api.delete(`/landscaping/areas/${area.id}`), "Area deleted")}>Yes, delete</Button>
                <Button variant="ghost" size="sm" onClick={() => setConfirmDelete(false)}>No</Button></span>
            : <Button variant="danger_outline" onClick={() => setConfirmDelete(true)}>Delete</Button>) : <span />}
          <div className="flex gap-2"><Button variant="ghost" onClick={onClose}>Cancel</Button><Button type="submit" disabled={busy}>Save</Button></div>
        </div>
      </form>
    </Modal>
  );
}

function GenerateModal({ start, months, onClose, onDone }) {
  const [form, setForm] = useState({ start, months: String(months), include_past: false });
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const go = async () => {
    setBusy(true); setError("");
    try {
      const { data } = await api.post("/landscaping/visits/generate", { ...form, months: Number(form.months) });
      setResult(data); toast(`${data.created} visit(s) created`); onDone();
    } catch (e) { setError(errorMessage(e)); } finally { setBusy(false); }
  };
  return (
    <Modal title="Generate the monthly visits" onClose={onClose}>
      <div className="space-y-3 text-sm">
        <p className="text-gray-600">Creates one scheduled Landscaping item for every area and month. They appear in Scheduled &amp; events, Telegram, clash checks and Google like any other item. Visits that already exist (even edited or ticked) are never changed, so this is safe to run again.</p>
        <div className="grid grid-cols-2 gap-3">
          <Input label="From month" type="month" value={form.start} onChange={(e) => setForm({ ...form, start: e.target.value })} />
          <Input label="Number of months" type="number" min="1" max="36" value={form.months} onChange={(e) => setForm({ ...form, months: e.target.value })} />
        </div>
        <label className="flex items-center gap-2"><input type="checkbox" checked={form.include_past} onChange={(e) => setForm({ ...form, include_past: e.target.checked })} /> Include visits before today (they will show as overdue)</label>
        <ErrorBox>{error}</ErrorBox>
        {result && <p className="rounded-md border border-gray-200 bg-gray-50 p-3" aria-live="polite">{result.created} created, {result.existing} already existed{result.skipped_past ? `, ${result.skipped_past} skipped because they are before today` : ""}.</p>}
        <div className="flex justify-end gap-2"><Button variant="ghost" onClick={onClose}>{result ? "Close" : "Cancel"}</Button><Button disabled={busy} onClick={go}>{busy ? "Working…" : "Generate visits"}</Button></div>
      </div>
    </Modal>
  );
}

function ScheduleTab() {
  const [start, setStart] = useState(thisMonth());
  const [months, setMonths] = useState(13);
  const { data, error, loading, reload } = useApi("/landscaping/areas", { start, months });
  const [editing, setEditing] = useState(undefined);       // undefined closed, null new, an area
  const [importing, setImporting] = useState(false);
  const [generating, setGenerating] = useState(false);

  const zones = [1, 2, 3, 4].map((z) => ({ z, rows: (data?.areas || []).filter((a) => a.zone === z) })).filter((g) => g.rows.length);
  const colSpan = (data?.months.length || 0) + 1;

  return (
    <div className="space-y-4">
      <Card>
        <div className="flex flex-wrap items-end gap-3">
          <div className="w-44"><Input label="From month" type="month" value={start} onChange={(e) => e.target.value && setStart(e.target.value)} /></div>
          <div className="w-36"><Select label="Months shown" value={months} onChange={(e) => setMonths(Number(e.target.value))}>{[6, 12, 13, 18, 24].map((m) => <option key={m} value={m}>{m}</option>)}</Select></div>
          <div className="ml-auto flex flex-wrap gap-2">
            <Button variant="outline" onClick={() => setImporting(true)}><Upload size={16} /> Import areas (CSV)</Button>
            <Button variant="outline" onClick={() => setEditing(null)}><Plus size={16} /> Add area</Button>
            <Button onClick={() => setGenerating(true)} disabled={!data?.areas.length}><Sprout size={16} /> Generate visits</Button>
          </div>
        </div>
      </Card>
      <ErrorBox>{error}</ErrorBox>
      {loading && !data ? <Spinner /> : data && data.areas.length === 0 ? (
        <Card><p className="text-sm text-gray-600">No areas yet. Import the landscaping schedule's areas from a CSV (columns <code>zone, area, tasks, week</code>) or add them one by one, then generate the monthly visits.</p></Card>
      ) : data && (
        <>
          <div className="flex flex-wrap gap-3 text-xs text-gray-700" aria-label="Legend">
            {Object.keys(CELL).map((k) => <span key={k} className="inline-flex items-center gap-1"><span className={`inline-block h-4 w-6 rounded ${CELL[k]}`} /> {CELL_WORD[k]}</span>)}
          </div>
          <div className="overflow-x-auto rounded-lg border-2 border-gray-300 bg-white">
            <table className="min-w-full text-sm">
              <thead>
                <tr className="bg-gray-50">
                  <th className="sticky left-0 z-10 bg-gray-50 px-3 py-2 text-left font-semibold min-w-[16rem]">Area</th>
                  {data.months.map((m) => <th key={m.key} className="px-1 py-2 text-center font-semibold whitespace-nowrap min-w-[3.25rem]">{m.label}</th>)}
                </tr>
              </thead>
              <tbody>
                {zones.map(({ z, rows }) => (
                  <ZoneRows key={z} z={z} rows={rows} months={data.months} colSpan={colSpan} onEdit={setEditing} />
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-xs text-gray-600">Each number is the day of the month of the visit (a Monday, in the area's week). Click it to open that item and move it, assign it or tick it Done. "Week 2" means the 2nd Monday of the month.</p>
        </>
      )}
      {editing !== undefined && <AreaModal area={editing} onClose={() => setEditing(undefined)} onDone={reload} />}
      {importing && <CsvImportModal title="Import landscaping areas from CSV" endpoint="/landscaping/areas/import" onClose={() => setImporting(false)} onDone={reload}
        help={<>Columns: <code>zone, area, tasks, week</code>. <b>zone</b> (1-4) and <b>area</b> are required; <b>week</b> is which Monday of the month the area is visited (1-4). Areas that already exist in that zone are updated.</>} />}
      {generating && <GenerateModal start={start} months={months} onClose={() => setGenerating(false)} onDone={reload} />}
    </div>
  );
}

function ZoneRows({ z, rows, months, colSpan, onEdit }) {
  return (
    <>
      <tr><th colSpan={colSpan} className="sticky left-0 bg-green-50 px-3 py-1.5 text-left text-green-900 border-y border-green-200">{ZONE_NAME[z]}</th></tr>
      {rows.map((a) => (
        <tr key={a.id} className="border-b border-gray-100">
          <td className="sticky left-0 z-10 bg-white px-3 py-2 align-top">
            <div className="flex items-start gap-2">
              <div className="min-w-0 flex-1"><div className="font-medium">{a.name}</div><div className="text-xs text-gray-600">{a.tasks || "No work described"} · week {a.week}</div></div>
              <button type="button" aria-label={`Edit ${a.name}`} className="rounded p-1 text-gray-600 hover:bg-gray-100" onClick={() => onEdit(a)}><Pencil size={14} /></button>
            </div>
          </td>
          {months.map((m) => {
            const c = a.cells[m.key];
            const label = `${a.name}, ${m.label}: ${CELL_WORD[c.state]}, ${fmt.date ? fmt.date(c.date) : c.date}`;
            const day = Number(c.date.slice(8, 10));
            return (
              <td key={m.key} className="px-1 py-1.5 text-center">
                {c.job_ref
                  ? <Link to={`/scheduled?q=${encodeURIComponent(c.job_ref)}`} title={label} aria-label={label} className={`inline-block min-w-[2.25rem] rounded px-1.5 py-1 ${CELL[c.state]}`}>{day}</Link>
                  : <span title={label} aria-label={label} className={`inline-block min-w-[2.25rem] rounded px-1.5 py-1 ${CELL[c.state]}`}>{day}</span>}
              </td>
            );
          })}
        </tr>
      ))}
    </>
  );
}

function ZoneCard({ meta, areaCount, onOpen, onImport }) {
  const image = useBlobUrl(meta.has_image ? `/landscaping/layouts/${meta.zone}/image` : null, meta.updated_at);
  const { data } = useApi("/landscaping/pins", { zone: meta.zone });
  return (
    <Card title={`Zone ${meta.zone}`} actions={<span className="text-sm text-gray-600">{areaCount} area(s) · {meta.pin_count} pin(s)</span>}>
      <div className="space-y-3">
        {meta.has_image ? (
          <button type="button" onClick={onOpen} aria-label={`Open the Zone ${meta.zone} map`} className="relative block w-full overflow-hidden rounded-md border border-gray-300 bg-gray-100 text-left">
            {image ? <img src={image} alt={`Zone ${meta.zone} layout`} className="block h-56 w-full object-contain bg-white" /> : <div className="h-56 p-10"><Spinner /></div>}
          </button>
        ) : (
          <button type="button" onClick={onImport} className="flex h-56 w-full flex-col items-center justify-center gap-1 rounded-md border-2 border-dashed border-gray-300 bg-gray-50 text-gray-600 hover:border-gray-400">
            <Upload size={26} /><span className="font-medium">No layout yet</span><span className="text-sm">Click to import the Zone {meta.zone} plan</span>
          </button>
        )}
        {data?.items?.length > 0 && (
          <div className="flex flex-wrap gap-1.5 text-xs text-gray-700" aria-label="Pins in this zone">
            {Object.entries(data.items.reduce((acc, p) => { const k = pinState(p); acc[k] = (acc[k] || 0) + 1; return acc; }, {})).map(([k, n]) => (
              <span key={k} className="inline-flex items-center gap-1 rounded-full border border-gray-200 px-2 py-0.5"><MapPin size={12} fill={PIN_COLOUR[k]} color="#fff" /> {n} {k === "marker" ? "marker" : k}</span>
            ))}
          </div>
        )}
        <div className="flex flex-wrap gap-2">
          {meta.has_image && <Button onClick={onOpen}><MapPin size={16} /> Open map</Button>}
          <Button variant="outline" onClick={onImport}><Upload size={16} /> {meta.has_image ? "Replace layout" : "Import layout"}</Button>
        </div>
      </div>
    </Card>
  );
}

function LayoutTab() {
  const layouts = useApi("/landscaping/layouts");
  const grid = useApi("/landscaping/areas", { start: thisMonth(), months: 1 });
  const [open, setOpen] = useState(null);                  // the zone whose map is open
  const [importing, setImporting] = useState(undefined);   // undefined closed, null all zones, a number one zone
  const status = layouts.data?.zones;
  const areas = grid.data?.areas || [];
  const reload = () => layouts.reload();

  if (open && status) {
    const meta = status.find((z) => z.zone === open);
    return (
      <>
        <ZoneMap zone={open} meta={meta} areas={areas.filter((a) => a.zone === open)} onBack={() => setOpen(null)} onImport={(z) => setImporting(z)} onChanged={reload} />
        {importing !== undefined && <LayoutImport zone={importing} status={status} onClose={() => setImporting(undefined)} onDone={reload} />}
      </>
    );
  }
  return (
    <div className="space-y-4">
      <Card>
        <div className="flex flex-wrap items-center gap-3">
          <p className="text-sm text-gray-600 flex-1 min-w-[16rem]">The four zones of the site. Import each zone's layout plan (a PDF or an image), open a zone's map and drop pins where an item or event is.</p>
          <Button onClick={() => setImporting(null)}><Upload size={16} /> Import layouts (PDF or images)</Button>
        </div>
      </Card>
      <ErrorBox>{layouts.error}</ErrorBox>
      {!status ? <Spinner /> : (
        <div className="grid gap-4 md:grid-cols-2" aria-label="Zones">
          {status.map((meta) => <ZoneCard key={meta.zone} meta={meta} areaCount={areas.filter((a) => a.zone === meta.zone).length} onOpen={() => setOpen(meta.zone)} onImport={() => setImporting(meta.zone)} />)}
        </div>
      )}
      {importing !== undefined && status && <LayoutImport zone={importing} status={status} onClose={() => setImporting(undefined)} onDone={reload} />}
    </div>
  );
}

export default function Landscaping() {
  const [tab, setTab] = useState(() => (window.location.hash === "#schedule" ? "schedule" : "layout"));
  const choose = (t) => { setTab(t); try { window.history.replaceState(null, "", `#${t}`); } catch { /* ignore */ } };
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-bold">Landscaping</h1>
        <p className="text-sm text-gray-600">The four zones, where items and events are on each layout, and when each area is visited.</p>
      </div>
      <div role="tablist" aria-label="Landscaping views" className="flex gap-1 border-b border-gray-300">
        {[["layout", "Zone layouts"], ["schedule", "Schedule"]].map(([k, label]) => (
          <button key={k} role="tab" type="button" aria-selected={tab === k} onClick={() => choose(k)}
            className={`px-4 py-2 text-sm font-medium border-b-2 -mb-px ${tab === k ? "border-gray-900 text-gray-900" : "border-transparent text-gray-600 hover:text-gray-900"}`}>{label}</button>
        ))}
      </div>
      {tab === "layout" ? <LayoutTab /> : <ScheduleTab />}
    </div>
  );
}
