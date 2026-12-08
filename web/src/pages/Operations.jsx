import { useRef, useState } from "react";
import { Pencil, Plus, Upload } from "lucide-react";
import api, { errorMessage } from "../services/api";
import { Badge, Button, Card, ErrorBox, Input, Modal, Pagination, Select, Spinner, Table, Td, Textarea, Th, useToast } from "../components/ui";
import { changed, toInput } from "../components/Assignee";
import CsvImportModal from "../components/CsvImport";
import { fmt, useApi } from "../hooks";

const blank = { title: "", starts_at: "", ends_at: "", location: "", notes: "" };
const fromItem = (e) => ({ title: e.title, starts_at: toInput(e.starts_at), ends_at: toInput(e.ends_at), location: e.location || "", notes: e.notes || "" });

function ImportModal({ onClose, onDone }) {
  return (
    <CsvImportModal title="Import operations events from CSV" endpoint="/operations/import" onClose={onClose} onDone={onDone}
      help={<>Columns: <code>title, starts_at, ends_at, location, notes</code>. <b>title</b> and <b>starts_at</b> are required; a missing end is one hour after the start. The <b>location</b> is matched to a building by name or alias (see Buildings); no match means the event is site-wide. Re-importing the same file updates rather than duplicates.</>} />
  );
}

function EditModal({ item, onClose, onDone }) {
  const original = item ? fromItem(item) : blank;
  const [form, setForm] = useState(original);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const toast = useToast();
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const save = async (e) => {
    e.preventDefault(); setBusy(true); setError("");
    try {
      if (item) {
        const body = changed(original, form);
        if (Object.keys(body).length === 0) { onClose(); return; }
        await api.patch(`/operations/${item.id}`, body); toast("Saved");
      } else {
        await api.post("/operations", Object.fromEntries(Object.entries(form).filter(([, v]) => v !== ""))); toast("Event added");
      }
      onDone(); onClose();
    } catch (err) { setError(errorMessage(err)); } finally { setBusy(false); }
  };
  const remove = async () => {
    setBusy(true);
    try { await api.delete(`/operations/${item.id}`); toast("Event deleted"); onDone(); onClose(); }
    catch (err) { setError(errorMessage(err)); setConfirmDelete(false); } finally { setBusy(false); }
  };
  return (
    <Modal title={item ? "Edit operations event" : "New operations event"} onClose={onClose} wide>
      <form onSubmit={save} className="space-y-3">
        <Input label="Event" required value={form.title} onChange={set("title")} />
        <div className="grid gap-3 sm:grid-cols-2">
          <Input label="Starts" type="datetime-local" required value={form.starts_at} onChange={set("starts_at")} />
          <Input label="Ends" type="datetime-local" value={form.ends_at} onChange={set("ends_at")} />
        </div>
        <Input label="Location (matched to a building; blank = site-wide)" value={form.location} onChange={set("location")} placeholder="e.g. Block 2 lobby" />
        <Textarea label="Notes" value={form.notes} onChange={set("notes")} />
        <ErrorBox>{error}</ErrorBox>
        <div className="flex items-center justify-between gap-2">
          <div>
            {item && !confirmDelete && <Button variant="danger_outline" disabled={busy} onClick={() => setConfirmDelete(true)}>Delete</Button>}
            {item && confirmDelete && <span className="inline-flex items-center gap-2 text-sm">Delete this event?
              <Button variant="danger" size="sm" disabled={busy} onClick={remove}>Yes, delete</Button><Button variant="ghost" size="sm" onClick={() => setConfirmDelete(false)}>No</Button></span>}
          </div>
          <div className="flex gap-2"><Button variant="outline" onClick={onClose}>Cancel</Button><Button type="submit" disabled={busy}>{busy ? "Saving…" : item ? "Save" : "Add"}</Button></div>
        </div>
      </form>
    </Modal>
  );
}

export default function Operations() {
  const [filters, setFilters] = useState({ building: "", q: "", site_wide: "" });
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState(undefined);
  const [importing, setImporting] = useState(false);
  const buildings = useApi("/buildings");
  const params = { ...Object.fromEntries(Object.entries(filters).filter(([, v]) => v)), page };
  const { data, error, loading, reload } = useApi("/operations", params);
  const set = (k) => (e) => { setFilters({ ...filters, [k]: e.target.type === "checkbox" ? (e.target.checked ? "1" : "") : e.target.value }); setPage(1); };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">Operations calendar</h1>
          <p className="text-sm text-gray-600">What WDOD itself is doing. Maintenance is checked against these: a clash is an overlap in the same building (or any site-wide event).</p>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" onClick={() => setEditing(null)}><Plus size={16} /> New event</Button>
          <Button onClick={() => setImporting(true)}><Upload size={16} /> Import CSV</Button>
        </div>
      </div>
      <Card>
        <div className="grid gap-3 sm:grid-cols-3">
          <Select label="Building" value={filters.building} onChange={set("building")}>
            <option value="">All</option>{(buildings.data?.items || []).map((b) => <option key={b.id}>{b.name}</option>)}
          </Select>
          <Input label="Search" placeholder="event or location" value={filters.q} onChange={set("q")} />
          <label className="flex items-end gap-2 pb-2 text-sm"><input type="checkbox" checked={!!filters.site_wide} onChange={set("site_wide")} /> Site-wide only</label>
        </div>
      </Card>
      <ErrorBox>{error}</ErrorBox>
      <Card>
        {loading && !data ? <Spinner /> : (
          <>
            <Table>
              <thead><tr><Th>Event</Th><Th>When</Th><Th>Location</Th><Th>Building</Th><Th>Source</Th><Th></Th></tr></thead>
              <tbody>
                {data?.items.map((e) => (
                  <tr key={e.id}>
                    <Td>{e.title}</Td>
                    <Td className="whitespace-nowrap">{fmt.span(e)}</Td>
                    <Td>{e.location || <span className="text-gray-400">—</span>}</Td>
                    <Td>{e.site_wide ? <Badge variant="high">Site-wide</Badge> : e.building}</Td>
                    <Td><Badge>{e.source}</Badge></Td>
                    <Td><Button size="xs" variant="outline" aria-label={`Edit ${e.title}`} onClick={() => setEditing(e)}><Pencil size={12} /> Edit</Button></Td>
                  </tr>
                ))}
                {data?.items.length === 0 && <tr><Td className="text-gray-500" colSpan={6}>No events yet. Import a CSV or add one.</Td></tr>}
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
