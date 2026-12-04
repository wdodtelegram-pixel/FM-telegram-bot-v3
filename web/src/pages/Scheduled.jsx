import { useRef, useState } from "react";
import { CalendarSearch, Pencil, Plus, TriangleAlert, Upload } from "lucide-react";
import api, { errorMessage } from "../services/api";
import { Badge, Button, Card, ErrorBox, Input, Modal, Pagination, Select, Spinner, Table, Td, Textarea, Th, useToast } from "../components/ui";
import { AssigneeSelect, changed, toInput } from "../components/Assignee";
import ClashModal from "../components/ClashModal";
import { fmt, useApi } from "../hooks";

function ImportModal({ onClose, onDone }) {
  const file = useRef(null);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const toast = useToast();

  const run = async (dry) => {
    const f = file.current?.files?.[0];
    if (!f) { setError("Choose a CSV file first."); return; }
    setBusy(true); setError("");
    const body = new FormData();
    body.append("file", f);
    if (dry) body.append("dry_run", "1");
    try {
      const { data } = await api.post("/scheduled/import", body, { headers: { "Content-Type": "multipart/form-data" } });
      setResult(data);
      if (!dry) { toast(`Imported: ${data.created} created, ${data.updated} updated`); onDone(); }
    } catch (e) { setError(errorMessage(e)); }
    finally { setBusy(false); }
  };

  return (
    <Modal title="Import scheduled items from CSV" onClose={onClose} wide>
      <div className="space-y-3">
        <p className="text-sm text-gray-600">
          Columns: <code>job_ref, category, description, location, building, frequency, zone, starts_at, ends_at, schedule_note, done</code>.
          <b> category</b>, <b>description</b> and <b>location</b> are required; Landscaping rows also need a <b>zone</b> (1-4). Frequency is Weekly, Fortnightly, Monthly, Quarterly, Half-yearly or Yearly. Rows with an existing <code>job_ref</code> are updated. Old <code>status</code>, <code>type</code> and <code>next job</code> columns are ignored.
        </p>
        <input ref={file} type="file" accept=".csv,text/csv" aria-label="CSV file" className="block text-sm" />
        <ErrorBox>{error}</ErrorBox>
        <div className="flex gap-2">
          <Button variant="outline" disabled={busy} onClick={() => run(true)}>Check first (saves nothing)</Button>
          <Button disabled={busy} onClick={() => run(false)}><Upload size={16} /> Import</Button>
        </div>
        {result && (
          <div className="rounded-md border border-gray-200 bg-gray-50 p-3 text-sm" aria-live="polite">
            <p className="font-medium">
              {result.dry_run ? "Check result (nothing saved): " : "Imported: "}
              {result.created} created, {result.updated} updated, {result.skipped.length} skipped
            </p>
            {result.skipped.length > 0 && (
              <ul className="mt-2 list-disc pl-5 text-red-800 max-h-48 overflow-y-auto">
                {result.skipped.map((s) => <li key={s.line}>Line {s.line}: {s.reason}</li>)}
              </ul>
            )}
          </div>
        )}
      </div>
    </Modal>
  );
}


const FREQUENCIES = ["Weekly", "Fortnightly", "Monthly", "Quarterly", "Half-yearly", "Yearly"];

const blank = { category: "", description: "", location: "", building: "", frequency: "", zone: "",
  starts_at: "", ends_at: "", estimated_completion: "", schedule_note: "", assignee_id: null, done: false };

const fromItem = (j) => ({
  category: j.type?.key || "", description: j.description, location: j.location, building: j.building || "",
  frequency: j.frequency || "", zone: j.zone ? String(j.zone) : "",
  starts_at: toInput(j.starts_at), ends_at: toInput(j.ends_at),
  estimated_completion: toInput(j.estimated_completion, true),
  schedule_note: j.schedule_note || "", assignee_id: j.assignee?.id ?? null, done: !!j.done,
});

/** Add (item = null) or edit one scheduled item or event; also assigns it and can delete it. */
function EditModal({ item, types, onClose, onDone }) {
  const original = item ? fromItem(item) : blank;
  const [form, setForm] = useState(original);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const toast = useToast();
  const buildings = useApi("/buildings");
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });

  const save = async (e) => {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      if (item) {
        const body = changed(original, form);
        if (Object.keys(body).length === 0) { onClose(); return; }
        await api.patch(`/scheduled/${item.id}`, body);
        toast(`Saved ${item.job_ref}`);
      } else {
        const body = Object.fromEntries(Object.entries(form).filter(([, v]) => v !== "" && v !== null && v !== false));
        const { data } = await api.post("/scheduled", body);
        toast(`Added ${data.job_ref}`);
      }
      onDone(); onClose();
    } catch (err) { setError(errorMessage(err)); }
    finally { setBusy(false); }
  };

  const remove = async () => {
    setBusy(true); setError("");
    try { await api.delete(`/scheduled/${item.id}`); toast(`Deleted ${item.job_ref}`); onDone(); onClose(); }
    catch (err) { setError(errorMessage(err)); setConfirmDelete(false); }
    finally { setBusy(false); }
  };

  return (
    <Modal title={item ? `Edit ${item.job_ref}` : "New scheduled item or event"} onClose={onClose} wide>
      <form onSubmit={save} className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-2">
          <Select label="Equipment type" required value={form.category} onChange={set("category")}>
            <option value="">Choose…</option>
            {types.filter((t) => t.active !== false).map((t) => <option key={t.key} value={t.key}>{t.emoji} {t.name}</option>)}
          </Select>
          <Select label="Frequency" value={form.frequency} onChange={set("frequency")}>
            <option value="">None</option>
            {FREQUENCIES.map((f) => <option key={f}>{f}</option>)}
          </Select>
          <AssigneeSelect value={form.assignee_id} onChange={(v) => setForm({ ...form, assignee_id: v })} />
          {form.category === "landscaping" && (
            <Select label="Zone" required value={form.zone} onChange={set("zone")}>
              <option value="">Choose…</option>
              {[1, 2, 3, 4].map((z) => <option key={z} value={z}>Zone {z}</option>)}
            </Select>
          )}
          <label className="block text-sm text-gray-700">
            <span className="block mb-1 font-medium">Building</span>
            <input list="buildings" className="w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-600"
              value={form.building} onChange={set("building")} placeholder="e.g. Block 2" />
            <datalist id="buildings">{(buildings.data?.items || []).map((b) => <option key={b.id} value={b.name} />)}</datalist>
          </label>
        </div>
        <Input label="Description" required value={form.description} onChange={set("description")} />
        <Input label="Location" required value={form.location} onChange={set("location")} />
        <div className="grid gap-3 sm:grid-cols-2">
          <Input label="Starts" type="datetime-local" value={form.starts_at} onChange={set("starts_at")} />
          <Input label="Ends" type="datetime-local" value={form.ends_at} onChange={set("ends_at")} />
          <Input label="Due date" type="date" value={form.estimated_completion} onChange={set("estimated_completion")} />
        </div>
        <label className="flex items-center gap-2 text-sm text-gray-800">
          <input type="checkbox" checked={form.done} onChange={(e) => setForm({ ...form, done: e.target.checked })} />
          <span>Done</span>
        </label>
        <Textarea label="Note" value={form.schedule_note} onChange={set("schedule_note")} />
        {form.assignee_id && (!item || form.assignee_id !== original.assignee_id) && (
          <p className="text-xs text-gray-600">The person is sent a Telegram message when you save, and a reminder the day before it is due.</p>
        )}
        <ErrorBox>{error}</ErrorBox>
        <div className="flex items-center justify-between gap-2">
          <div>
            {item && !confirmDelete && <Button variant="danger_outline" disabled={busy} onClick={() => setConfirmDelete(true)}>Delete</Button>}
            {item && confirmDelete && (
              <span className="inline-flex items-center gap-2 text-sm">
                Delete {item.job_ref} for good?
                <Button variant="danger" size="sm" disabled={busy} onClick={remove}>Yes, delete</Button>
                <Button variant="ghost" size="sm" onClick={() => setConfirmDelete(false)}>No</Button>
              </span>
            )}
          </div>
          <div className="flex gap-2">
            <Button variant="outline" onClick={onClose}>Cancel</Button>
            <Button type="submit" disabled={busy}>{busy ? "Saving…" : item ? "Save" : "Add"}</Button>
          </div>
        </div>
      </form>
    </Modal>
  );
}

export default function Scheduled() {
  const [filters, setFilters] = useState({ type: "", show: "", zone: "", q: "", from: "", to: "" });
  const [page, setPage] = useState(1);
  const [importing, setImporting] = useState(false);
  const [editing, setEditing] = useState(undefined);      // undefined = closed, null = new, an item = edit
  const [checking, setChecking] = useState(null);         // the item whose clashes are shown
  const types = useApi("/equipment-types");
  const params = { ...Object.fromEntries(Object.entries(filters).filter(([, v]) => v)), page };
  const { data, error, loading, reload } = useApi("/scheduled", params);
  const set = (k) => (e) => { setFilters({ ...filters, [k]: e.target.value }); setPage(1); };
  const toast = useToast();
  const [ticks, setTicks] = useState({});                 // shown straight away, until the list reloads
  const toggleDone = async (job, done) => {
    setTicks((t) => ({ ...t, [job.id]: done }));
    try {
      await api.patch(`/scheduled/${job.id}`, { done });
      toast(done ? `${job.job_ref} marked done` : `${job.job_ref} is open again`);
      await reload();
    } catch (e) { toast(errorMessage(e)); }
    finally { setTicks((t) => { const { [job.id]: _gone, ...rest } = t; return rest; }); }
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3">
        <h1 className="text-2xl font-bold">Scheduled items & events</h1>
        <div className="flex gap-2">
          <Button variant="outline" onClick={() => setEditing(null)}><Plus size={16} /> New item</Button>
          <Button onClick={() => setImporting(true)}><Upload size={16} /> Import CSV</Button>
        </div>
      </div>
      <Card>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-6">
          <Select label="Equipment type" value={filters.type} onChange={set("type")}>
            <option value="">All</option>
            {types.data?.items.map((t) => <option key={t.key} value={t.key}>{t.emoji} {t.name}{t.active ? "" : " (switched off)"}</option>)}
          </Select>
          <Select label="Show" value={filters.show} onChange={set("show")}>
            <option value="">Everything</option><option value="open">Not done</option><option value="overdue">Overdue</option><option value="done">Done</option>
          </Select>
          <Select label="Zone" value={filters.zone} onChange={set("zone")}>
            <option value="">All</option>{[1, 2, 3, 4].map((z) => <option key={z} value={z}>Zone {z}</option>)}
          </Select>
          <Input label="From" type="date" value={filters.from} onChange={set("from")} />
          <Input label="To" type="date" value={filters.to} onChange={set("to")} />
          <Input label="Search" placeholder="description, location, ref" value={filters.q} onChange={set("q")} />
        </div>
      </Card>
      <ErrorBox>{error}</ErrorBox>
      <Card>
        {loading && !data ? <Spinner /> : (
          <>
            <Table>
              <thead><tr><Th>Done</Th><Th>Item</Th><Th>Type</Th><Th>Location</Th><Th>When</Th><Th>Frequency</Th><Th>Assigned to</Th><Th></Th></tr></thead>
              <tbody>
                {data?.items.map((j) => (
                  <tr key={j.id} className={(ticks[j.id] ?? j.done) ? "bg-gray-50 text-gray-500" : ""}>
                    <Td>
                      <input type="checkbox" checked={ticks[j.id] ?? j.done} aria-label={`Mark ${j.job_ref} done`}
                        onChange={(e) => toggleDone(j, e.target.checked)} />
                    </Td>
                    <Td>{j.description}<span className="block text-xs text-gray-500"><span className="font-mono">{j.job_ref}</span>{j.zone ? ` · Zone ${j.zone}` : ""}</span></Td>
                    <Td>{j.type ? `${j.type.emoji || ""} ${j.type.name}` : j.category}{j.type && !j.type.active && <span className="block text-xs text-gray-500">switched off</span>}</Td>
                    <Td>{j.location}{j.building ? <span className="block text-xs text-gray-500">{j.building}</span> : null}</Td>
                    <Td className="whitespace-nowrap">{fmt.span(j)}{j.overdue && <Badge variant="high">Overdue</Badge>}
                      {j.clash_count > 0 && (
                        <button className="ml-1 inline-flex items-center gap-1 rounded-full border border-red-300 bg-red-50 px-2 py-0.5 text-xs text-red-800 hover:bg-red-100"
                          aria-label={`${j.job_ref} has ${j.clash_count} clash(es)`} onClick={() => setChecking(j)}>
                          <TriangleAlert size={12} /> {j.clash_count} clash{j.clash_count > 1 ? "es" : ""}
                        </button>
                      )}</Td>
                    <Td className="whitespace-nowrap">{j.frequency || <span className="text-gray-400">—</span>}</Td>
                    <Td>{j.assignee?.name || <span className="text-gray-400">—</span>}</Td>
                    <Td className="whitespace-nowrap">
                      <Button size="xs" variant="outline" aria-label={`Edit ${j.job_ref}`} onClick={() => setEditing(j)}><Pencil size={12} /> Edit</Button>{" "}
                      <Button size="xs" variant="ghost" aria-label={`Check dates for ${j.job_ref}`} disabled={j.done} onClick={() => setChecking(j)}><CalendarSearch size={12} /> Dates</Button>
                    </Td>
                  </tr>
                ))}
                {data?.items.length === 0 && <tr><Td className="text-gray-500" colSpan={8}>Nothing matches these filters.</Td></tr>}
              </tbody>
            </Table>
            {data && <Pagination page={data.page} pages={data.pages} total={data.total} onPage={setPage} />}
          </>
        )}
      </Card>
      {editing !== undefined && (
        <EditModal item={editing} types={types.data?.items || []} onClose={() => setEditing(undefined)} onDone={reload} />
      )}
      {checking && <ClashModal job={checking} onClose={() => setChecking(null)} onChanged={reload} />}
      {importing && <ImportModal onClose={() => setImporting(false)} onDone={reload} />}
    </div>
  );
}
