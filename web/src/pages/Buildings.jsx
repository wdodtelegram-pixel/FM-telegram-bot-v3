import { useState } from "react";
import { X } from "lucide-react";
import api, { errorMessage } from "../services/api";
import { Button, Card, ErrorBox, Input, Spinner, useToast } from "../components/ui";
import { useApi } from "../hooks";

function BuildingCard({ b, onChanged }) {
  const [name, setName] = useState(b.name);
  const [alias, setAlias] = useState("");
  const [error, setError] = useState("");
  const toast = useToast();
  const run = async (fn, ok) => {
    setError("");
    try { await fn(); if (ok) toast(ok); onChanged(); } catch (e) { setError(errorMessage(e)); }
  };
  return (
    <Card>
      <div className="space-y-3 text-sm">
        <div className="flex flex-wrap items-end gap-2">
          <div className="flex-1 min-w-[12rem]"><Input label="Building name" value={name} onChange={(e) => setName(e.target.value)} /></div>
          <Button variant="outline" disabled={name.trim() === b.name} onClick={() => run(() => api.patch(`/buildings/${b.id}`, { name }), "Renamed")}>Rename</Button>
          <span className="text-gray-600 pb-2">{b.item_count} item(s) · {b.event_count} event(s)</span>
        </div>
        <div>
          <div className="font-medium mb-1">Other names (as written on the operations calendar)</div>
          <div className="flex flex-wrap gap-2 mb-2">
            {b.aliases.length === 0 && <span className="text-gray-500">None yet.</span>}
            {b.aliases.map((a) => (
              <span key={a.id} className="inline-flex items-center gap-1 rounded-full border border-gray-300 bg-gray-50 px-3 py-1">
                {a.alias}
                <button aria-label={`Remove alias ${a.alias}`} className="rounded p-0.5 hover:bg-gray-200" onClick={() => run(() => api.delete(`/aliases/${a.id}`), "Alias removed")}><X size={12} /></button>
              </span>
            ))}
          </div>
          <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); run(async () => { await api.post(`/buildings/${b.id}/aliases`, { alias }); setAlias(""); }, "Alias added"); }}>
            <div className="flex-1"><Input aria-label={`New alias for ${b.name}`} placeholder="e.g. Tower A" value={alias} onChange={(e) => setAlias(e.target.value)} /></div>
            <Button type="submit" variant="outline" disabled={!alias.trim()}>Add alias</Button>
          </form>
        </div>
        <ErrorBox>{error}</ErrorBox>
      </div>
    </Card>
  );
}

export default function Buildings() {
  const { data, error, loading, reload } = useApi("/buildings");
  const [name, setName] = useState("");
  const [addError, setAddError] = useState("");
  const toast = useToast();
  const add = async (e) => {
    e.preventDefault(); setAddError("");
    try { await api.post("/buildings", { name }); setName(""); toast("Building added"); reload(); } catch (err) { setAddError(errorMessage(err)); }
  };
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-bold">Buildings</h1>
        <p className="text-sm text-gray-600">Operations events are matched to a building by its name or any alias. An event that matches no building is treated as site-wide and clashes with everything. Changing names or aliases re-matches existing events straight away.</p>
      </div>
      <Card title="Add a building">
        <form className="flex gap-2" onSubmit={add}>
          <div className="flex-1"><Input aria-label="New building name" placeholder="e.g. Block 4" value={name} onChange={(e) => setName(e.target.value)} /></div>
          <Button type="submit" disabled={!name.trim()}>Add</Button>
        </form>
        <ErrorBox>{addError}</ErrorBox>
      </Card>
      <ErrorBox>{error}</ErrorBox>
      {loading && !data ? <Spinner /> : <div className="space-y-3">{data?.items.map((b) => <BuildingCard key={`${b.id}-${b.name}-${b.aliases.length}`} b={b} onChanged={reload} />)}
        {data?.items.length === 0 && <Card><p className="text-sm text-gray-600">No buildings yet. Add one above, or import items with a building column.</p></Card>}</div>}
    </div>
  );
}
