import { useState } from "react";
import api, { errorMessage } from "../services/api";
import { Badge, Button, Card, ErrorBox, Input, Pagination, Select, Spinner, useToast } from "../components/ui";
import { kindLabel } from "../components/ClashModal";
import { fmt, useApi } from "../hooks";

const BANDS = { morning: [0, 720], afternoon: [720, 1020], evening: [1020, 1440] };
const NO_FILTER = { mode: "highlight", kind: "", building: "", from: "", to: "", band: "", text: "" };
const isActive = (f) => !!(f.kind || f.building || f.from || f.to || f.band || f.text.trim());
const minutes = (iso) => Number(iso.slice(11, 13)) * 60 + Number(iso.slice(14, 16));

/** Does one clash meet every criterion that is set? Place = building, date = the days it covers, time = part of the day. */
function clashMatches(c, p, f) {
  if (f.kind === "same_building" && (c.kind !== "operation" || c.site_wide)) return false;
  if (f.kind === "site_wide" && !(c.kind === "operation" && c.site_wide)) return false;
  if (f.kind === "double_booking" && c.kind !== "double_booking") return false;
  if (f.building && (c.building || p.job.building) !== f.building) return false;
  const d1 = c.starts_at.slice(0, 10), d2 = c.ends_at.slice(0, 10);
  if (f.from && d2 < f.from) return false;
  if (f.to && d1 > f.to) return false;
  if (f.band) {
    const [lo, hi] = BANDS[f.band];
    const sameDay = d1 === d2;
    if (sameDay && !(minutes(c.starts_at) < hi && minutes(c.ends_at) > lo)) return false;   // a multi-day clash covers every part of the day
  }
  const q = f.text.trim().toLowerCase();
  if (q && !`${c.title} ${c.location || ""} ${c.building || ""}`.toLowerCase().includes(q)) return false;
  return true;
}

/** Which of an item's clashes match (all of them when no criterion is set: "highlight every clash"). */
const matchingClashes = (p, f) => p.clashes.map((c, i) => (clashMatches(c, p, f) ? i : -1)).filter((i) => i >= 0);

const range = (a, b) => `${fmt.when(a)} → ${b ? fmt.when(b) : "…"}`;

function ProposalCard({ p, onDone, hits, dim }) {
  const [choice, setChoice] = useState(0);
  const [custom, setCustom] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const pending = p.state === "pending";

  const act = async (kind) => {
    setBusy(true); setError("");
    try {
      if (kind === "accept") {
        await api.post(`/proposals/${p.id}/accept`, custom ? { start: custom.replace("T", " ") } : { choice });
        toast(`${p.job.job_ref} rescheduled`);
      } else { await api.post(`/proposals/${p.id}/reject`); toast("Proposal rejected"); }
      onDone();
    } catch (e) { setError(errorMessage(e)); }
    finally { setBusy(false); }
  };

  return (
    <div className={`rounded-lg transition-opacity ${hits?.length ? "ring-2 ring-amber-400" : ""} ${dim ? "opacity-50" : ""}`} data-highlighted={hits?.length ? "true" : "false"}>
    <Card>
      <div className="space-y-3 text-sm">
        <div className="flex flex-wrap items-center gap-2">
          {hits?.length > 0 && <Badge variant="high">Matches filter</Badge>}
          <span className="font-mono text-xs">{p.job.job_ref}</span><b>{p.job.description}</b>
          <span className="text-gray-600">{p.job.location}{p.job.building ? ` · ${p.job.building}` : ""}{p.job.zone ? ` · Zone ${p.job.zone}` : ""}</span>
          {!pending && <Badge variant={p.state === "accepted" ? "reviewed" : "default"}>{p.state}</Badge>}
        </div>
        <div><span className="text-gray-500">Current dates: </span>{range(p.current_start, p.current_end)}</div>
        {p.clashes.length > 0 ? (
          <ul className="space-y-1">
            {p.clashes.map((c, i) => (
              <li key={i} className={`rounded border px-3 py-2 ${hits?.includes(i) ? "border-amber-500 bg-amber-100 font-medium" : "border-red-200 bg-red-50"}`}>
                <b>{c.title}</b> <Badge variant="high">{kindLabel(c)}</Badge>
                <span className="text-gray-700"> {range(c.starts_at, c.ends_at)}</span>
              </li>
            ))}
          </ul>
        ) : <p className="text-gray-600">No clash on the current dates.</p>}

        {pending ? (
          <>
            <fieldset className="space-y-1">
              <legend className="font-medium">Recommended dates</legend>
              {p.alternatives.map((a, i) => (
                <label key={i} className="flex items-center gap-2">
                  <input type="radio" name={`choice-${p.id}`} checked={!custom && choice === i} onChange={() => { setChoice(i); setCustom(""); }} />
                  <span>{range(a.start, a.end)}</span>{i === 0 && <Badge>first free</Badge>}
                </label>
              ))}
            </fieldset>
            <Input label="Or choose another start time" type="datetime-local" value={custom} onChange={(e) => setCustom(e.target.value)} />
            <ErrorBox>{error}</ErrorBox>
            <div className="flex justify-end gap-2">
              <Button variant="danger_outline" disabled={busy} onClick={() => act("reject")}>Reject</Button>
              <Button disabled={busy} onClick={() => act("accept")}>Accept</Button>
            </div>
          </>
        ) : (
          <p className="text-gray-600">{p.state === "accepted" ? <>Accepted: {range(p.chosen_start, p.chosen_end)}</> : null} {p.decided_at ? `(${fmt.when(p.decided_at)})` : ""}</p>
        )}
      </div>
    </Card>
    </div>
  );
}

function FilterBar({ f, set, buildings, shown, total }) {
  const on = isActive(f);
  return (
    <Card title="Highlight clashes">
      <div className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Select label="Clash type" value={f.kind} onChange={(e) => set({ kind: e.target.value })}>
            <option value="">Any clash</option>
            <option value="same_building">Event in the same building (place)</option>
            <option value="site_wide">Site-wide event</option>
            <option value="double_booking">Double booking (same trade and building)</option>
          </Select>
          <Select label="Building / place" value={f.building} onChange={(e) => set({ building: e.target.value })}>
            <option value="">Any building</option>
            {buildings.map((b) => <option key={b} value={b}>{b}</option>)}
          </Select>
          <Select label="Time of day" value={f.band} onChange={(e) => set({ band: e.target.value })}>
            <option value="">Any time</option>
            <option value="morning">Morning (before 12:00)</option>
            <option value="afternoon">Afternoon (12:00-17:00)</option>
            <option value="evening">Evening and night (after 17:00)</option>
          </Select>
          <Input label="Clash text (event, place)" value={f.text} onChange={(e) => set({ text: e.target.value })} placeholder="e.g. fire drill" />
          <Input label="Clash on or after" type="date" value={f.from} onChange={(e) => set({ from: e.target.value })} />
          <Input label="Clash on or before" type="date" value={f.to} onChange={(e) => set({ to: e.target.value })} />
        </div>
        <div className="flex flex-wrap items-center gap-4 text-sm">
          <fieldset className="flex items-center gap-3">
            <legend className="sr-only">How to show matches</legend>
            <label className="flex items-center gap-1"><input type="radio" name="clash-mode" checked={f.mode === "highlight"} onChange={() => set({ mode: "highlight" })} /> Highlight matches</label>
            <label className="flex items-center gap-1"><input type="radio" name="clash-mode" checked={f.mode === "only"} onChange={() => set({ mode: "only" })} /> Show only matches</label>
          </fieldset>
          <span className="text-gray-700" aria-live="polite">{on ? `${shown} of ${total} item(s) match` : `${shown} of ${total} item(s) have a clash (highlighted)`}</span>
          {on && <Button variant="ghost" onClick={() => set({ ...NO_FILTER, mode: f.mode })}>Clear filters</Button>}
        </div>
      </div>
    </Card>
  );
}

export default function Review() {
  const [state, setState] = useState("pending");
  const [page, setPage] = useState(1);
  const [days, setDays] = useState(14);
  const [onlyClashing, setOnlyClashing] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const toast = useToast();
  const [filter, setFilter] = useState(NO_FILTER);
  const set = (patch) => setFilter((f) => ({ ...f, ...patch }));
  const { data, error: loadError, loading, reload } = useApi("/proposals", { ...(state ? { state } : {}), page, per_page: 100 });
  const rows = (data?.items || []).map((p) => ({ p, hits: matchingClashes(p, filter) }));
  const matched = rows.filter((r) => r.hits.length > 0);
  const visible = filter.mode === "only" ? matched : rows;
  const buildings = [...new Set((data?.items || []).flatMap((p) => [p.job.building, ...p.clashes.map((c) => c.building)]).filter(Boolean))].sort();

  const bulk = async () => {
    setBusy(true); setError("");
    try {
      const { data: c } = await api.post("/proposals/bulk", { days: Number(days), only_clashing: onlyClashing });
      toast(`${c.created} recommendation(s) created` + (c.no_clash ? `, ${c.no_clash} had no clash` : "") + (c.already_pending ? `, ${c.already_pending} already waiting` : "") + (c.no_slot ? `, ${c.no_slot} found no free slot` : ""));
      setState("pending"); setPage(1); reload();
    } catch (e) { setError(errorMessage(e)); }
    finally { setBusy(false); }
  };

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-bold">Review recommended dates</h1>
        <p className="text-sm text-gray-600">Nothing changes on an item until you accept a recommendation. Accepting re-checks the date at that moment.</p>
      </div>
      {data?.work_hours?.placeholder && (
        <p className="rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          Working hours used for recommendations are <b>placeholders</b> ({data.work_hours.start}-{data.work_hours.end}, Mon-Fri) until WDOD confirms them. Set <code>WORK_DAYS</code>, <code>WORK_START</code> and <code>WORK_END</code> in <code>.env</code> to change them.
        </p>
      )}
      <Card title="Recommend in bulk">
        <div className="flex flex-wrap items-end gap-3">
          <div className="w-40"><Input label="Items due in the next (days)" type="number" min="1" max="365" value={days} onChange={(e) => setDays(e.target.value)} /></div>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={onlyClashing} onChange={(e) => setOnlyClashing(e.target.checked)} /> Only items that clash</label>
          <Button disabled={busy} onClick={bulk}>{busy ? "Working…" : "Recommend dates"}</Button>
        </div>
        <ErrorBox>{error}</ErrorBox>
      </Card>
      <div className="w-56">
        <Select label="Show" value={state} onChange={(e) => { setState(e.target.value); setPage(1); }}>
          <option value="pending">Waiting for review</option><option value="accepted">Accepted</option><option value="rejected">Rejected</option><option value="">Everything</option>
        </Select>
      </div>
      <ErrorBox>{loadError}</ErrorBox>
      {data && data.items.length > 0 && <FilterBar f={filter} set={set} buildings={buildings} shown={matched.length} total={data.items.length} />}
      {loading && !data ? <Spinner /> : (
        <div className="space-y-3">
          {visible.map(({ p, hits }) => <ProposalCard key={p.id} p={p} onDone={reload} hits={hits} dim={filter.mode === "highlight" && isActive(filter) && hits.length === 0} />)}
          {data && data.items.length > 0 && visible.length === 0 && <Card><p className="text-sm text-gray-600">No item matches these filters. Clear a filter to see them again.</p></Card>}
          {data?.items.length === 0 && <Card><p className="text-sm text-gray-600">{state === "pending" ? "Nothing is waiting for review. Use \"Recommend a date\" on a scheduled item, or the bulk button above." : "Nothing here."}</p></Card>}
          {data && <Pagination page={data.page} pages={data.pages} total={data.total} onPage={setPage} />}
        </div>
      )}
    </div>
  );
}
