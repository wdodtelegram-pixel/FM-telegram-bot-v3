import { useEffect, useState } from "react";
import { ChevronDown, ChevronRight, Search } from "lucide-react";
import api, { errorMessage } from "../services/api";
import { Badge, Button, ErrorBox, Input, Pagination, Select, Spinner, useToast } from "../components/ui";
import { kindLabel } from "../components/ClashModal";
import { movedText } from "../components/DataGrid";
import { useApi } from "../hooks";

// --- dates, short and readable -------------------------------------------------------------------------------
const day = (iso) => new Date(iso).toLocaleDateString("en-GB", { weekday: "short", day: "2-digit", month: "short" });
const hm = (iso) => iso.slice(11, 16);
const range = (a, b) => {
  if (!a) return "no date";
  if (!b) return `${day(a)} ${hm(a)}`;
  return a.slice(0, 10) === b.slice(0, 10) ? `${day(a)} ${hm(a)}-${hm(b)}` : `${day(a)} ${hm(a)} → ${day(b)} ${hm(b)}`;
};
const shift = (from, to) => (from && to ? movedText(Math.round((new Date(to) - new Date(from)) / 60000)) : "");

// --- the clash filter (unchanged rules) --------------------------------------------------------------------
const BANDS = { morning: [0, 720], afternoon: [720, 1020], evening: [1020, 1440] };
const NO_FILTER = { kind: "", building: "", from: "", to: "", band: "", text: "" };
const minutes = (iso) => Number(iso.slice(11, 13)) * 60 + Number(iso.slice(14, 16));
const clashCriteria = (f) => !!(f.kind || f.building || f.from || f.to || f.band);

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
    if (d1 === d2 && !(minutes(c.starts_at) < hi && minutes(c.ends_at) > lo)) return false;   // a multi-day clash covers every part of the day
  }
  return true;
}

/** An item shows when some clash meets the clash criteria, and the search text is in the item or one of its clashes. */
function itemMatches(p, f) {
  if (clashCriteria(f) && !p.clashes.some((c) => clashMatches(c, p, f))) return false;
  const q = f.text.trim().toLowerCase();
  if (!q) return true;
  const own = `${p.job.job_ref} ${p.job.description} ${p.job.location} ${p.job.building || ""} ${p.job.category}`.toLowerCase();
  return own.includes(q) || p.clashes.some((c) => `${c.title} ${c.location || ""} ${c.building || ""}`.toLowerCase().includes(q));
}

const KIND_HELP = {
  double_booking: "Another job of the same trade in the same building is booked at the same time.",
  site_wide: "A WDOD event that is not tied to one building, so it affects every item.",
  building: "A WDOD event in the same building at the same time.",
};
const kindKey = (c) => (c.kind === "double_booking" ? "double_booking" : c.site_wide ? "site_wide" : "building");

function Why({ p }) {
  if (p.clashes.length === 0) return <span className="text-gray-600">No clash on the current dates now (the event may have been moved or removed).</span>;
  return (
    <ul className="space-y-1.5">
      {p.clashes.map((c, i) => (
        <li key={i} className="leading-snug">
          <span title={KIND_HELP[kindKey(c)]}><Badge variant="high">{kindLabel(c)}</Badge></span>{" "}
          {c.kind === "double_booking" ? "Same time as " : "Overlaps "}<b>{c.title}</b>
          <span className="block text-xs text-gray-600">{[c.location, range(c.starts_at, c.ends_at)].filter(Boolean).join(" · ")}</span>
        </li>
      ))}
    </ul>
  );
}

function Row({ p, onDone }) {
  const [pick, setPick] = useState("0");                    // an index into the suggestions, or "custom"
  const [custom, setCustom] = useState("");
  const [confirmKeep, setConfirmKeep] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const alts = p.alternatives || [];
  const chosen = pick === "custom" ? (custom ? custom.replace("T", " ") : null) : alts[Number(pick)]?.start;
  const pending = p.state === "pending";

  const accept = async () => {
    setBusy(true); setError("");
    try {
      await api.post(`/proposals/${p.id}/accept`, pick === "custom" ? { start: custom.replace("T", " ") } : { choice: Number(pick) });
      toast(`${p.job.job_ref} moved to ${chosen ? range(chosen.replace(" ", "T"), null) : "the new date"}`);
      onDone();
    } catch (e) { setError(errorMessage(e)); } finally { setBusy(false); }
  };
  const keep = async () => {
    setBusy(true); setError("");
    try { await api.post(`/proposals/${p.id}/reject`); toast(`${p.job.job_ref} keeps its current date`); onDone(); }
    catch (e) { setError(errorMessage(e)); } finally { setBusy(false); setConfirmKeep(false); }
  };

  return (
    <div role="row" data-proposal={p.id} className="grid gap-x-4 gap-y-2 border-b border-gray-200 px-3 py-3 text-sm lg:grid-cols-[minmax(11rem,1.1fr)_minmax(15rem,1.6fr)_minmax(14rem,1.3fr)_minmax(13rem,1fr)]">
      <div role="cell">
        <div><span className="font-mono text-xs text-gray-600">{p.job.job_ref}</span> <b>{p.job.description}</b></div>
        <div className="text-xs text-gray-600">{[p.job.location, p.job.building, p.job.zone ? `Zone ${p.job.zone}` : null].filter(Boolean).join(" · ")}</div>
        <div className="text-xs text-gray-600">{p.job.category}</div>
      </div>
      <div role="cell"><div className="mb-1 text-xs font-medium uppercase tracking-wide text-gray-500 lg:hidden">Why it needs a new date</div><Why p={p} /></div>
      <div role="cell" className="space-y-1.5">
        <div className="text-xs font-medium uppercase tracking-wide text-gray-500 lg:hidden">Dates</div>
        <div><span className="text-gray-600">Now: </span><span className="whitespace-nowrap">{range(p.current_start, p.current_end)}</span></div>
        {pending ? (
          <>
            <Select aria-label={`New date for ${p.job.job_ref}`} value={pick} onChange={(e) => setPick(e.target.value)}>
              {alts.map((a, i) => <option key={i} value={i}>{`${range(a.start, a.end)}${i === 0 ? "  (first free)" : ""}`}</option>)}
              <option value="custom">Pick my own time…</option>
            </Select>
            {pick === "custom" && <Input aria-label="Your own start time" type="datetime-local" value={custom} onChange={(e) => setCustom(e.target.value)} />}
            {chosen && <div className="text-xs text-gray-700">{range(p.current_start, p.current_end)} <b>→</b> <b>{range(chosen.replace(" ", "T"), null)}</b>{shift(p.current_start, chosen.replace(" ", "T")) ? ` (${shift(p.current_start, chosen.replace(" ", "T"))})` : ""}</div>}
          </>
        ) : p.state === "accepted" ? (
          <div><span className="text-gray-600">Moved to: </span><b className="whitespace-nowrap">{range(p.chosen_start, p.chosen_end)}</b> <span className="text-xs text-gray-600">({shift(p.current_start, p.chosen_start)})</span></div>
        ) : <div className="text-gray-600">Kept the current date.</div>}
      </div>
      <div role="cell" className="space-y-2">
        {pending ? (
          <>
            <div className="flex flex-wrap gap-2">
              <Button disabled={busy || !chosen} onClick={accept}>Move to this date</Button>
              {confirmKeep
                ? <span className="inline-flex items-center gap-1 text-xs">Dismiss the suggestion? <Button size="sm" variant="danger" disabled={busy} onClick={keep}>Yes</Button><Button size="sm" variant="ghost" onClick={() => setConfirmKeep(false)}>No</Button></span>
                : <Button variant="outline" disabled={busy} onClick={() => setConfirmKeep(true)}>Keep current date</Button>}
            </div>
            <ErrorBox>{error}</ErrorBox>
          </>
        ) : (
          <div className="text-xs text-gray-600">{p.state === "accepted" ? "Accepted" : "Dismissed"}{p.decided_at ? ` ${day(p.decided_at)} ${hm(p.decided_at)}` : ""}{p.decided_by ? ` by ${p.decided_by}` : ""}</div>
        )}
      </div>
    </div>
  );
}

function Tab({ id, label, count, current, onPick }) {
  return (
    <button type="button" role="tab" aria-selected={current === id} onClick={() => onPick(id)}
      className={`-mb-px flex items-center gap-2 border-b-2 px-4 py-2 text-sm font-medium ${current === id ? "border-gray-900 text-gray-900" : "border-transparent text-gray-600 hover:text-gray-900"}`}>
      {label}{count !== undefined && count !== null && <span className={`rounded-full px-2 py-0.5 text-xs ${current === id ? "bg-gray-900 text-white" : "bg-gray-200 text-gray-800"}`}>{count}</span>}
    </button>
  );
}

export default function Review() {
  const [state, setState] = useState("pending");
  const [page, setPage] = useState(1);
  const [filter, setFilter] = useState(NO_FILTER);
  const [more, setMore] = useState(false);
  const [bulkOpen, setBulkOpen] = useState(false);
  const [days, setDays] = useState(14);
  const [onlyClashing, setOnlyClashing] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [noteHidden, setNoteHidden] = useState(false);
  const toast = useToast();
  const set = (patch) => setFilter((f) => ({ ...f, ...patch }));

  const list = useApi("/proposals", { state, page, per_page: 100 });
  const nWaiting = useApi("/proposals", { state: "pending", per_page: 1 });
  const nAccepted = useApi("/proposals", { state: "accepted", per_page: 1 });
  const nRejected = useApi("/proposals", { state: "rejected", per_page: 1 });
  const refresh = () => { list.reload(); nWaiting.reload(); nAccepted.reload(); nRejected.reload(); window.dispatchEvent(new Event("fm:refresh-counts")); };
  useEffect(() => { setPage(1); }, [state]);

  const items = list.data?.items || [];
  const buildings = [...new Set(items.flatMap((p) => [p.job.building, ...p.clashes.map((c) => c.building)]).filter(Boolean))].sort();
  const shown = items.filter((p) => itemMatches(p, filter));
  const withEvent = items.filter((p) => p.clashes.some((c) => c.kind === "operation")).length;
  const doubles = items.filter((p) => p.clashes.some((c) => c.kind === "double_booking")).length;
  const filtering = clashCriteria(filter) || filter.text.trim();

  const bulk = async () => {
    setBusy(true); setError("");
    try {
      const { data: c } = await api.post("/proposals/bulk", { days: Number(days), only_clashing: onlyClashing });
      toast(`${c.created} suggestion(s) ready` + (c.no_clash ? `, ${c.no_clash} had no clash` : "") + (c.already_pending ? `, ${c.already_pending} already waiting` : "") + (c.no_slot ? `, ${c.no_slot} found no free slot` : ""));
      setState("pending"); setPage(1); refresh();
    } catch (e) { setError(errorMessage(e)); } finally { setBusy(false); }
  };

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-bold">Review dates</h1>
        <p className="text-sm text-gray-700">Maintenance dates that clash with a WDOD event or with each other. For each one, pick a new date and press <b>Move to this date</b>, or keep the current date. Nothing changes until you do.</p>
      </div>
      {list.data?.work_hours?.placeholder && !noteHidden && (
        <p className="flex items-start justify-between gap-3 rounded-md border border-amber-200 bg-amber-50 p-2 text-sm text-amber-900">
          <span>Suggested dates assume working hours of {list.data.work_hours.start}-{list.data.work_hours.end}, Mon-Fri. These are placeholders until WDOD confirms them (<code>WORK_START</code>, <code>WORK_END</code>, <code>WORK_DAYS</code> in <code>.env</code>).</span>
          <button type="button" className="shrink-0 underline" onClick={() => setNoteHidden(true)}>Hide</button>
        </p>
      )}

      <div role="tablist" aria-label="Status" className="flex gap-1 border-b border-gray-300">
        <Tab id="pending" label="Waiting" count={nWaiting.data?.total} current={state} onPick={setState} />
        <Tab id="accepted" label="Accepted" count={nAccepted.data?.total} current={state} onPick={setState} />
        <Tab id="rejected" label="Dismissed" count={nRejected.data?.total} current={state} onPick={setState} />
      </div>
      {state === "pending" && items.length > 0 && <p className="text-sm text-gray-700">{items.length} waiting · {withEvent} clash with a WDOD event · {doubles} double booking{doubles === 1 ? "" : "s"}</p>}

      <div className="space-y-2">
        <div className="flex flex-wrap items-end gap-2">
          <label className="relative block">
            <span className="sr-only">Search</span>
            <Search size={14} className="pointer-events-none absolute left-2 top-3 text-gray-500" />
            <input aria-label="Search items and clashes" value={filter.text} onChange={(e) => set({ text: e.target.value })} placeholder="Search item, place or event"
              className="w-64 rounded-md border border-gray-300 bg-white py-2 pl-7 pr-2 text-sm" />
          </label>
          <div className="w-60">
            <Select aria-label="Clash type" value={filter.kind} onChange={(e) => set({ kind: e.target.value })}>
              <option value="">Any kind of clash</option>
              <option value="same_building">Event in the same building</option>
              <option value="site_wide">Site-wide event</option>
              <option value="double_booking">Double booking</option>
            </Select>
          </div>
          <Button variant="ghost" size="sm" aria-expanded={more} onClick={() => setMore(!more)}>{more ? <ChevronDown size={14} /> : <ChevronRight size={14} />} More filters</Button>
          {filtering && <Button variant="ghost" size="sm" onClick={() => setFilter(NO_FILTER)}>Clear filters</Button>}
          <div className="ml-auto flex flex-wrap items-center gap-2">
            <span className="text-sm text-gray-700">For items in the next</span>
            <div className="w-20"><Input aria-label="Days ahead" type="number" min="1" max="365" value={days} onChange={(e) => setDays(e.target.value)} /></div>
            <span className="text-sm text-gray-700">days</span>
            <Button disabled={busy} onClick={bulk}>{busy ? "Working…" : "Find clashes and suggest dates"}</Button>
            <Button variant="ghost" size="sm" aria-expanded={bulkOpen} onClick={() => setBulkOpen(!bulkOpen)}>Options</Button>
          </div>
        </div>
        {bulkOpen && (
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={onlyClashing} onChange={(e) => setOnlyClashing(e.target.checked)} /> Only suggest for items that clash (untick to suggest dates for every item in range)</label>
        )}
        {more && (
          <div className="grid gap-3 rounded-md border border-gray-200 bg-gray-50 p-3 sm:grid-cols-2 lg:grid-cols-4">
            <Select label="Building" value={filter.building} onChange={(e) => set({ building: e.target.value })}>
              <option value="">Any building</option>{buildings.map((b) => <option key={b} value={b}>{b}</option>)}
            </Select>
            <Select label="Time of day" value={filter.band} onChange={(e) => set({ band: e.target.value })}>
              <option value="">Any time</option><option value="morning">Morning (before 12:00)</option>
              <option value="afternoon">Afternoon (12:00-17:00)</option><option value="evening">Evening and night (after 17:00)</option>
            </Select>
            <Input label="Clash on or after" type="date" value={filter.from} onChange={(e) => set({ from: e.target.value })} />
            <Input label="Clash on or before" type="date" value={filter.to} onChange={(e) => set({ to: e.target.value })} />
          </div>
        )}
        <ErrorBox>{error}</ErrorBox>
      </div>

      <ErrorBox>{list.error}</ErrorBox>
      {list.loading && !list.data ? <Spinner /> : (
        <div role="table" aria-label="Dates to review" className="rounded-lg border-2 border-gray-300 bg-white">
          <div role="row" className="hidden gap-x-4 border-b border-gray-300 bg-gray-50 px-3 py-2 text-xs font-semibold uppercase tracking-wide text-gray-600 lg:grid lg:grid-cols-[minmax(11rem,1.1fr)_minmax(15rem,1.6fr)_minmax(14rem,1.3fr)_minmax(13rem,1fr)]">
            <div role="columnheader">Item</div><div role="columnheader">Why it needs a new date</div>
            <div role="columnheader">{state === "pending" ? "Now and new date" : "Dates"}</div><div role="columnheader">{state === "pending" ? "Decide" : "Decision"}</div>
          </div>
          {shown.map((p) => <Row key={p.id} p={p} onDone={refresh} />)}
          {items.length === 0 && (
            <p className="p-6 text-sm text-gray-700">
              {state === "pending"
                ? <>Nothing is waiting for review. Press <b>Find clashes and suggest dates</b> above, or use <b>Dates → Recommend a date</b> on an item on the Scheduled page.</>
                : state === "accepted" ? "No dates have been moved yet." : "Nothing has been dismissed."}
            </p>
          )}
          {items.length > 0 && shown.length === 0 && <p className="p-6 text-sm text-gray-700">No item matches these filters. <button type="button" className="underline" onClick={() => setFilter(NO_FILTER)}>Clear the filters</button> to see them all.</p>}
        </div>
      )}
      {list.data && <Pagination page={list.data.page} pages={list.data.pages} total={list.data.total} onPage={setPage} />}
    </div>
  );
}
