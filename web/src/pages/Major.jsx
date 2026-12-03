import { useRef, useState } from "react";
import { Pencil, Plus, Upload } from "lucide-react";
import api, { errorMessage } from "../services/api";
import { Badge, Button, Card, ErrorBox, Input, Modal, Pagination, Select, Spinner, Table, Td, Textarea, Th, useToast } from "../components/ui";
import { AssigneeSelect, changed, toInput } from "../components/Assignee";
import { fmt, useApi } from "../hooks";

const PHASE = { ongoing: "Ongoing", upcoming: "Upcoming", finished: "Finished" };
const PHASE_BADGE = { ongoing: "reviewed", upcoming: "default", finished: "completed" };

const blank = { title: "", scope: "", contractor: "", building: "", starts_at: "", ends_at: "", notes: "", assignee_id: null };
const fromItem = (p) => ({
  title: p.title, scope: p.scope || "", contractor: p.contractor || "", building: p.building || "",
  starts_at: toInput(p.starts_at), ends_at: toInput(p.ends_at), notes: p.notes || "", assignee_id: p.assignee?.id ?? null,
});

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
      const { data } = await api.post("/major/import", body, { headers: { "Content-Type": "multipart/form-data" } });
      setResult(data);
      if (!dry) { toast(`Imported: ${data.created} created, ${data.updated} updated`); onDone(); }
    } catch (e) { setError(errorMessage(e)); }
    finally { setBusy(false); }
  };

  return (
    <Modal title="Import major maintenance projects from CSV" onClose={onClose} wide>
      <div className="space-y-3">
        <p className="text-sm text-gray-600">
          Columns: <code>ref, title, scope, contractor, building, starts_at, ends_at, notes</code>. <b>title</b> and <b>starts_at</b> are required.
          Rows with an existing <code>ref</code> are updated; others are added with the next MAJ- reference.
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

/** Add (item = null) or edit one project; also assigns it and can delete it. */
function EditModal({ item, onClose, onDone }) {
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
        await api.patch(`/major/${item.id}`, body);
        toast(`Saved ${item.ref}`);
      } else {
        const body = Object.fromEntries(Object.entries(form).filter(([, v]) => v !== "" && v !== null));
        const { data } = await api.post("/major", body);
        toast(`Added ${data.ref}`);
      }
      onDone(); onClose();
    } catch (err) { setError(errorMessage(err)); }
    finally { setBusy(false); }
  };

  const remove = async () => {
    setBusy(true); setError("");
    try { await api.delete(`/major/${item.id}`); toast(`Deleted ${item.ref}`); onDone(); onClose(); }
    catch (err) { setError(errorMessage(err)); setConfirmDelete(false); }
    finally { setBusy(false); }
  };

  return (
    <Modal title={item ? `Edit ${item.ref}` : "New major maintenance project"} onClose={onClose} wide>
      <form onSubmit={save} className="space-y-3">
        <Input label="Project name" required value={form.title} onChange={set("title")} />
        <Textarea label="Scope of work" value={form.scope} onChange={set("scope")} />
        <div className="grid gap-3 sm:grid-cols-2">
          <Input label="Contractor" value={form.contractor} onChange={set("contractor")} />
          <label className="block text-sm text-gray-700">
            <span className="block mb-1 font-medium">Building</span>
            <input list="major-buildings" className="w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-600"
              value={form.building} onChange={set("building")} placeholder="e.g. Block 2" />
            <datalist id="major-buildings">{(buildings.data?.items || []).map((b) => <option key={b.id} value={b.name} />)}</datalist>
          </label>
          <Input label="Starts" type="datetime-local" required value={form.starts_at} onChange={set("starts_at")} />
          <Input label="Ends" type="datetime-local" value={form.ends_at} onChange={set("ends_at")} />
        </div>
        <AssigneeSelect value={form.assignee_id} onChange={(v) => setForm({ ...form, assignee_id: v })} />
        <Textarea label="Notes" value={form.notes} onChange={set("notes")} />
        {form.assignee_id && (!item || form.assignee_id !== original.assignee_id) && (
          <p className="text-xs text-gray-600">The person is sent a Telegram message when you save, and a reminder the day before it starts.</p>
        )}
        <ErrorBox>{error}</ErrorBox>
        <div className="flex items-center justify-between gap-2">
          <div>
            {item && !confirmDelete && <Button variant="danger_outline" disabled={busy} onClick={() => setConfirmDelete(true)}>Delete</Button>}
            {item && confirmDelete && (
              <span className="inline-flex items-center gap-2 text-sm">
                Delete {item.ref} for good?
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

export default function Major() {
  const [filters, setFilters] = useState({ phase: "", building: "", q: "" });
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState(undefined);      // undefined = closed, null = new, an item = edit
  const [importing, setImporting] = useState(false);
  const buildings = useApi("/buildings");
  const params = { ...Object.fromEntries(Object.entries(filters).filter(([, v]) => v)), page };
  const { data, error, loading, reload } = useApi("/major", params);
  const set = (k) => (e) => { setFilters({ ...filters, [k]: e.target.value }); setPage(1); };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">Major maintenance</h1>
          <p className="text-sm text-gray-600">Overhauls, replacements and refurbishments, kept apart from routine preventive maintenance. The dates decide the phase.</p>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" onClick={() => setEditing(null)}><Plus size={16} /> New project</Button>
          <Button onClick={() => setImporting(true)}><Upload size={16} /> Import CSV</Button>
        </div>
      </div>
      <Card>
        <div className="grid gap-3 sm:grid-cols-3">
          <Select label="Phase" value={filters.phase} onChange={set("phase")}>
            <option value="">All</option><option value="ongoing">Ongoing</option><option value="upcoming">Upcoming</option><option value="finished">Finished</option>
          </Select>
          <Select label="Building" value={filters.building} onChange={set("building")}>
            <option value="">All</option>
            {(buildings.data?.items || []).map((b) => <option key={b.id}>{b.name}</option>)}
          </Select>
          <Input label="Search" placeholder="project, scope, contractor, ref" value={filters.q} onChange={set("q")} />
        </div>
      </Card>
      <ErrorBox>{error}</ErrorBox>
      <Card>
        {loading && !data ? <Spinner /> : (
          <>
            <Table>
              <thead><tr><Th>Project</Th><Th>Contractor</Th><Th>Building</Th><Th>When</Th><Th>Phase</Th><Th>Assigned to</Th><Th></Th></tr></thead>
              <tbody>
                {data?.items.map((p) => (
                  <tr key={p.id} className={p.phase === "finished" ? "bg-gray-50 text-gray-500" : ""}>
                    <Td>{p.title}<span className="block text-xs text-gray-500"><span className="font-mono">{p.ref}</span>{p.scope ? ` · ${p.scope.slice(0, 80)}${p.scope.length > 80 ? "…" : ""}` : ""}</span></Td>
                    <Td>{p.contractor || <span className="text-gray-400">—</span>}</Td>
                    <Td>{p.building || <span className="text-gray-400">—</span>}</Td>
                    <Td className="whitespace-nowrap">{fmt.span(p)}</Td>
                    <Td><Badge variant={PHASE_BADGE[p.phase]}>{PHASE[p.phase]}</Badge></Td>
                    <Td>{p.assignee?.name || <span className="text-gray-400">—</span>}</Td>
                    <Td><Button size="xs" variant="outline" aria-label={`Edit ${p.ref}`} onClick={() => setEditing(p)}><Pencil size={12} /> Edit</Button></Td>
                  </tr>
                ))}
                {data?.items.length === 0 && <tr><Td className="text-gray-500" colSpan={7}>No projects match these filters.</Td></tr>}
              </tbody>
            </Table>
            {data && <Pagination page={data.page} pages={data.pages} total={data.total} onPage={setPage} />}
          </>
        )}
      </Card>
      {editing !== undefined && <EditModal item={editing} onClose={() => setEditing(undefined)} onDone={reload} />}
      {importing && <ImportModal onClose={() => setImporting(false)} onDone={reload} />}
    </div>
  );
}
