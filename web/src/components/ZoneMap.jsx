import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, MapPin, Minus, Plus, Trash2, Upload } from "lucide-react";
import api, { errorMessage } from "../services/api";
import { Badge, Button, Card, ErrorBox, Input, Modal, Select, Spinner, Textarea, useToast } from "./ui";
import useBlobUrl from "../lib/useBlobUrl";
import { fmt, useApi } from "../hooks";

export const pinState = (pin) => {
  const it = pin.item;
  if (!it) return "marker";
  if (it.done) return "done";
  if (it.overdue) return "overdue";
  return it.category === "Event" ? "event" : "open";
};
export const PIN_COLOUR = { marker: "#4b5563", open: "#1d4ed8", done: "#15803d", overdue: "#b91c1c", event: "#b45309" };
const PIN_WORD = { marker: "Marker", open: "Scheduled", done: "Done", overdue: "Overdue", event: "Event" };

/** One pin on the map: click to select, drag to move. Positions are fractions of the image. */
function Pin({ pin, selected, dimmed, onSelect, onMove }) {
  const [drag, setDrag] = useState(null);                  // {x, y} while being dragged
  const start = useRef(null);
  const x = drag?.x ?? pin.x, y = drag?.y ?? pin.y;
  const state = pinState(pin);

  const down = (e) => {
    e.stopPropagation();
    const box = e.currentTarget.parentElement.getBoundingClientRect();
    start.current = { sx: e.clientX, sy: e.clientY, box, moved: false };
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const move = (e) => {
    const s = start.current;
    if (!s) return;
    if (!s.moved && Math.hypot(e.clientX - s.sx, e.clientY - s.sy) < 5) return;
    s.moved = true;
    const nx = Math.min(1, Math.max(0, (e.clientX - s.box.left) / s.box.width));
    const ny = Math.min(1, Math.max(0, (e.clientY - s.box.top) / s.box.height));
    setDrag({ x: nx, y: ny });
  };
  const up = (e) => {
    const s = start.current; start.current = null;
    if (!s) return;
    if (s.moved && drag) { onMove(pin, drag.x, drag.y); setDrag(null); } else onSelect(pin);
  };
  const key = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSelect(pin); } };

  return (
    <button type="button" aria-label={`Pin: ${pin.label}`} data-pin={pin.id} data-state={state}
      onPointerDown={down} onPointerMove={move} onPointerUp={up} onKeyDown={key} onClick={(e) => e.stopPropagation()} title={pin.label}
      style={{ left: `${x * 100}%`, top: `${y * 100}%`, transform: "translate(-50%, -100%)", touchAction: "none" }}
      className={`absolute z-10 cursor-grab active:cursor-grabbing drop-shadow ${dimmed ? "opacity-30" : ""} ${selected ? "scale-125" : ""}`}>
      <MapPin size={30} fill={PIN_COLOUR[state]} color="#fff" strokeWidth={1.5} />
    </button>
  );
}

function PinForm({ zone, areas, at, pin, onClose, onDone }) {
  const editing = !!pin;
  const [mode, setMode] = useState("new");                  // new | link | marker
  const [form, setForm] = useState({ category: "landscaping", description: "", starts_at: "", ends_at: "", label: pin?.label || "", note: pin?.note || "", area_id: pin?.area?.id ? String(pin.area.id) : "", job_id: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const land = useApi("/scheduled", { type: "landscaping", zone, show: "open", per_page: 100 });
  const events = useApi("/scheduled", { type: "event", show: "open", per_page: 100 });
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const options = [...(land.data?.items || []), ...(events.data?.items || [])];

  const save = async (e) => {
    e.preventDefault(); setBusy(true); setError("");
    try {
      if (editing) {
        await api.patch(`/landscaping/pins/${pin.id}`, { label: form.label, note: form.note, area_id: form.area_id || null });
        toast("Pin saved");
      } else {
        const body = { zone, x: at.x, y: at.y, label: form.label, note: form.note, area_id: form.area_id || null };
        if (mode === "link") { if (!form.job_id) throw new Error("Choose the item to link."); body.job_id = Number(form.job_id); }
        if (mode === "new") {
          if (!form.description.trim()) throw new Error("Describe the item.");
          if (!form.starts_at || !form.ends_at) throw new Error("Give the item a start and an end time.");
          body.new_item = { category: form.category, description: form.description, starts_at: form.starts_at.replace("T", " "), ends_at: form.ends_at.replace("T", " ") };
        }
        if (mode === "marker" && !form.label.trim()) throw new Error("Give the marker a label.");
        await api.post("/landscaping/pins", body);
        toast("Pin added");
      }
      onDone(); onClose();
    } catch (err) { setError(err.response ? errorMessage(err) : err.message); } finally { setBusy(false); }
  };

  return (
    <Modal title={editing ? "Edit pin" : `New pin on Zone ${zone}`} onClose={onClose}>
      <form className="space-y-3 text-sm" onSubmit={save}>
        {!editing && (
          <fieldset className="flex flex-wrap gap-4">
            <legend className="sr-only">What the pin marks</legend>
            {[["new", "Create a new item or event"], ["link", "Link an existing item"], ["marker", "Marker only"]].map(([v, t]) => (
              <label key={v} className="flex items-center gap-1"><input type="radio" name="pin-mode" checked={mode === v} onChange={() => setMode(v)} /> {t}</label>
            ))}
          </fieldset>
        )}
        {!editing && mode === "new" && (
          <div className="space-y-3 rounded-md border border-gray-200 p-3">
            <div className="grid grid-cols-2 gap-3">
              <Select label="This is a" value={form.category} onChange={set("category")}><option value="landscaping">Landscaping item</option><option value="event">Event</option></Select>
              <Input label="Description" value={form.description} onChange={set("description")} placeholder="Replace dead shrub" />
              <Input label="Starts" type="datetime-local" value={form.starts_at} onChange={set("starts_at")} />
              <Input label="Ends" type="datetime-local" value={form.ends_at} onChange={set("ends_at")} />
            </div>
          </div>
        )}
        {!editing && mode === "link" && (
          <Select label="Item" value={form.job_id} onChange={set("job_id")}>
            <option value="">Choose an item…</option>
            {options.map((j) => <option key={j.id} value={j.id}>{j.job_ref} · {j.description}{j.starts_at ? ` · ${j.starts_at.slice(0, 10)}` : ""}</option>)}
          </Select>
        )}
        <Input label={mode === "marker" || editing ? "Label" : "Label (optional, defaults to the description)"} value={form.label} onChange={set("label")} />
        <Select label="Area" value={form.area_id} onChange={set("area_id")}>
          <option value="">No particular area</option>
          {areas.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </Select>
        <Textarea label="Note" value={form.note} onChange={set("note")} rows={2} />
        <ErrorBox>{error}</ErrorBox>
        <div className="flex justify-end gap-2"><Button variant="ghost" onClick={onClose}>Cancel</Button><Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save pin"}</Button></div>
      </form>
    </Modal>
  );
}

function Details({ pin, onEdit, onDeleted, onClose }) {
  const [confirm, setConfirm] = useState(false);
  const [error, setError] = useState("");
  const toast = useToast();
  const it = pin.item;
  const state = pinState(pin);
  const del = async () => {
    try { await api.delete(`/landscaping/pins/${pin.id}`); toast("Pin removed"); onDeleted(); } catch (e) { setError(errorMessage(e)); setConfirm(false); }
  };
  return (
    <Card title={pin.label} actions={<button type="button" className="text-sm text-gray-600 underline" onClick={onClose}>Close</button>}>
      <div className="space-y-2 text-sm" aria-label="Pin details">
        <div className="flex flex-wrap items-center gap-2"><Badge variant={state === "overdue" ? "high" : state === "done" ? "reviewed" : "default"}>{PIN_WORD[state]}</Badge>{pin.area && <span className="text-gray-700">{pin.area.name}</span>}</div>
        {pin.note && <p className="whitespace-pre-wrap">{pin.note}</p>}
        {it ? (
          <div className="rounded-md border border-gray-200 bg-gray-50 p-3 space-y-1">
            <div><span className="font-mono text-xs">{it.job_ref}</span> <b>{it.description}</b></div>
            <div className="text-gray-700">{it.category}{it.starts_at ? ` · ${fmt.when(it.starts_at)}${it.ends_at ? ` → ${fmt.when(it.ends_at)}` : ""}` : ""}</div>
            <div className="text-gray-700">{it.assignee ? `Assigned to ${it.assignee.name}` : "Not assigned"}</div>
            <Link className="inline-block underline text-blue-800" to={`/scheduled?q=${encodeURIComponent(it.job_ref)}`}>Open this item</Link>
          </div>
        ) : <p className="text-gray-600">A marker, not linked to a scheduled item.</p>}
        <ErrorBox>{error}</ErrorBox>
        <div className="flex items-center justify-between gap-2">
          {confirm
            ? <span className="inline-flex items-center gap-2">Remove this pin? The item stays.<Button variant="danger" size="sm" onClick={del}>Yes, remove</Button><Button variant="ghost" size="sm" onClick={() => setConfirm(false)}>No</Button></span>
            : <Button variant="danger_outline" size="sm" onClick={() => setConfirm(true)}><Trash2 size={14} /> Remove pin</Button>}
          <Button variant="outline" size="sm" onClick={onEdit}>Edit pin</Button>
        </div>
        <p className="text-xs text-gray-500">Drag the pin on the map to move it.</p>
      </div>
    </Card>
  );
}

/** The interactive map of one zone: the layout image with pins, zoom, and "Add pin" which drops a pin where you click. */
export default function ZoneMap({ zone, meta, areas, onBack, onImport, onChanged }) {
  const toast = useToast();
  const image = useBlobUrl(meta?.has_image ? `/landscaping/layouts/${zone}/image` : null, meta?.updated_at);
  const { data, error, reload } = useApi("/landscaping/pins", { zone });
  const [zoom, setZoom] = useState(1);
  const [adding, setAdding] = useState(false);
  const [draft, setDraft] = useState(null);                // {x, y} where the new pin goes
  const [selected, setSelected] = useState(null);
  const [editing, setEditing] = useState(false);
  const [areaFilter, setAreaFilter] = useState("");
  const [removing, setRemoving] = useState(false);
  const [err, setErr] = useState("");
  const mapRef = useRef(null);
  const pins = data?.items || [];
  const current = pins.find((p) => p.id === selected);

  useEffect(() => { const k = (e) => { if (e.key === "Escape") { setAdding(false); setSelected(null); } }; window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k); }, []);

  const place = (e) => {
    if (!adding) { setSelected(null); return; }
    const box = mapRef.current.getBoundingClientRect();
    setDraft({ x: Math.min(1, Math.max(0, (e.clientX - box.left) / box.width)), y: Math.min(1, Math.max(0, (e.clientY - box.top) / box.height)) });
  };
  const move = async (pin, x, y) => {
    try { await api.patch(`/landscaping/pins/${pin.id}`, { x, y }); reload(); } catch (e) { setErr(errorMessage(e)); }
  };
  const refresh = () => { reload(); onChanged(); };
  const removeLayout = async () => {
    try { await api.delete(`/landscaping/layouts/${zone}`); toast("Layout removed"); onChanged(); onBack(); } catch (e) { setErr(errorMessage(e)); setRemoving(false); }
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="ghost" onClick={onBack}><ArrowLeft size={16} /> All zones</Button>
        <h2 className="text-xl font-bold mr-auto">Zone {zone}</h2>
        <Button variant={adding ? "primary" : "outline"} onClick={() => { setAdding(!adding); setSelected(null); }} aria-pressed={adding}><MapPin size={16} /> {adding ? "Click the map to place the pin" : "Add pin"}</Button>
        <div className="inline-flex items-center gap-1" role="group" aria-label="Zoom">
          <Button variant="outline" size="sm" aria-label="Zoom out" onClick={() => setZoom((z) => Math.max(0.5, +(z - 0.25).toFixed(2)))}><Minus size={14} /></Button>
          <button type="button" className="w-14 text-sm tabular-nums underline" onClick={() => setZoom(1)} title="Fit to width">{Math.round(zoom * 100)}%</button>
          <Button variant="outline" size="sm" aria-label="Zoom in" onClick={() => setZoom((z) => Math.min(4, +(z + 0.25).toFixed(2)))}><Plus size={14} /></Button>
        </div>
        <Button variant="outline" onClick={() => onImport(zone)}><Upload size={16} /> Replace layout</Button>
        {removing
          ? <span className="inline-flex items-center gap-2 text-sm">Remove the layout and its {pins.length} pin(s)?<Button variant="danger" size="sm" onClick={removeLayout}>Yes, remove</Button><Button variant="ghost" size="sm" onClick={() => setRemoving(false)}>No</Button></span>
          : <Button variant="danger_outline" onClick={() => setRemoving(true)}><Trash2 size={16} /> Remove layout</Button>}
      </div>
      {areas.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 text-sm" aria-label="Areas">
          <span className="text-gray-600">Areas:</span>
          <button type="button" className={`rounded-full border px-3 py-1 ${areaFilter === "" ? "bg-gray-900 text-white border-gray-900" : "bg-white border-gray-300"}`} onClick={() => setAreaFilter("")}>All</button>
          {areas.map((a) => <button key={a.id} type="button" className={`rounded-full border px-3 py-1 ${areaFilter === String(a.id) ? "bg-gray-900 text-white border-gray-900" : "bg-white border-gray-300"}`} onClick={() => setAreaFilter(areaFilter === String(a.id) ? "" : String(a.id))}>{a.name}</button>)}
        </div>
      )}
      <div className="flex flex-wrap gap-3 text-xs text-gray-700" aria-label="Pin colours">
        {Object.keys(PIN_COLOUR).map((k) => <span key={k} className="inline-flex items-center gap-1"><MapPin size={16} fill={PIN_COLOUR[k]} color="#fff" strokeWidth={1.5} /> {PIN_WORD[k]}</span>)}
      </div>
      <ErrorBox>{error || err}</ErrorBox>
      <div className="grid gap-4 lg:grid-cols-[1fr_20rem]">
        <div className="overflow-auto rounded-lg border-2 border-gray-300 bg-gray-100 max-h-[75vh]" aria-label="Zone map">
          {!image ? <div className="p-10"><Spinner /></div> : (
            <div ref={mapRef} data-map onClick={place} style={{ width: `${zoom * 100}%` }} className={`relative select-none ${adding ? "cursor-crosshair" : ""}`}>
              <img src={image} alt={`Zone ${zone} layout`} draggable={false} className="block w-full h-auto" />
              {pins.map((p) => <Pin key={p.id} pin={p} selected={p.id === selected} dimmed={!!areaFilter && String(p.area?.id || "") !== areaFilter} onSelect={(x) => { setAdding(false); setSelected(x.id); }} onMove={move} />)}
              {draft && <MapPin size={30} fill="#7c3aed" color="#fff" strokeWidth={1.5} className="absolute z-10 animate-pulse" style={{ left: `${draft.x * 100}%`, top: `${draft.y * 100}%`, transform: "translate(-50%, -100%)" }} />}
            </div>
          )}
        </div>
        <div className="space-y-3">
          {current ? <Details pin={current} onEdit={() => setEditing(true)} onDeleted={() => { setSelected(null); refresh(); }} onClose={() => setSelected(null)} /> : (
            <Card title="Pins"><p className="text-sm text-gray-600">{pins.length === 0 ? "No pins yet. Press Add pin, then click the map where the item or event is." : `${pins.length} pin(s). Click one to see its item, or drag it to move it.`}</p></Card>
          )}
          {pins.length > 0 && (
            <Card title="All pins"><ul className="space-y-1 text-sm max-h-64 overflow-y-auto">
              {pins.map((p) => <li key={p.id}><button type="button" className={`flex w-full items-center gap-2 rounded px-2 py-1 text-left hover:bg-gray-100 ${p.id === selected ? "bg-gray-100 font-medium" : ""}`} onClick={() => { setAdding(false); setSelected(p.id); }}><MapPin size={14} fill={PIN_COLOUR[pinState(p)]} color="#fff" /> <span className="truncate">{p.label}</span></button></li>)}
            </ul></Card>
          )}
        </div>
      </div>
      {draft && <PinForm zone={zone} areas={areas} at={draft} onClose={() => { setDraft(null); setAdding(false); }} onDone={() => { setDraft(null); setAdding(false); refresh(); }} />}
      {editing && current && <PinForm zone={zone} areas={areas} pin={current} onClose={() => setEditing(false)} onDone={refresh} />}
    </div>
  );
}
