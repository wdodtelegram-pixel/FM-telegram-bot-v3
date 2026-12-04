import { useState } from "react";
import api, { errorMessage } from "../services/api";
import { Badge, Button, Card, ErrorBox, Input, Pagination, Select, Spinner, useToast } from "../components/ui";
import { kindLabel } from "../components/ClashModal";
import { fmt, useApi } from "../hooks";

const range = (a, b) => `${fmt.when(a)} → ${b ? fmt.when(b) : "…"}`;

function ProposalCard({ p, onDone }) {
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
    <Card>
      <div className="space-y-3 text-sm">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-xs">{p.job.job_ref}</span><b>{p.job.description}</b>
          <span className="text-gray-600">{p.job.location}{p.job.building ? ` · ${p.job.building}` : ""}{p.job.zone ? ` · Zone ${p.job.zone}` : ""}</span>
          {!pending && <Badge variant={p.state === "accepted" ? "reviewed" : "default"}>{p.state}</Badge>}
        </div>
        <div><span className="text-gray-500">Current dates: </span>{range(p.current_start, p.current_end)}</div>
        {p.clashes.length > 0 ? (
          <ul className="space-y-1">
            {p.clashes.map((c, i) => (
              <li key={i} className="rounded border border-red-200 bg-red-50 px-3 py-2">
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
  const { data, error: loadError, loading, reload } = useApi("/proposals", { ...(state ? { state } : {}), page });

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
      {loading && !data ? <Spinner /> : (
        <div className="space-y-3">
          {data?.items.map((p) => <ProposalCard key={p.id} p={p} onDone={reload} />)}
          {data?.items.length === 0 && <Card><p className="text-sm text-gray-600">{state === "pending" ? "Nothing is waiting for review. Use \"Recommend a date\" on a scheduled item, or the bulk button above." : "Nothing here."}</p></Card>}
          {data && <Pagination page={data.page} pages={data.pages} total={data.total} onPage={setPage} />}
        </div>
      )}
    </div>
  );
}
