import { useState } from "react";
import { useNavigate } from "react-router-dom";
import api, { errorMessage } from "../services/api";
import { Badge, Button, ErrorBox, Modal, Spinner, useToast } from "./ui";
import { fmt, useApi } from "../hooks";

export const kindLabel = (c) => (c.kind === "double_booking" ? "Double booking" : c.site_wide ? "Site-wide" : c.building || "Same building");

/** What an item's current dates clash with, and a button that asks for a recommended date. */
export default function ClashModal({ job, onClose, onChanged }) {
  const { data, error, loading } = useApi(`/scheduled/${job.id}/clashes`);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const toast = useToast();
  const navigate = useNavigate();

  const recommend = async () => {
    setBusy(true); setErr("");
    try {
      await api.post(`/scheduled/${job.id}/recommend`);
      toast(`Recommendation ready for ${job.job_ref}: review it`);
      onChanged?.(); onClose(); navigate("/review");
    } catch (e) { setErr(errorMessage(e)); }
    finally { setBusy(false); }
  };

  return (
    <Modal title={`Clash check: ${job.job_ref}`} onClose={onClose} wide>
      {loading && !data ? <Spinner /> : error ? <ErrorBox>{error}</ErrorBox> : (
        <div className="space-y-3 text-sm">
          <p><b>{job.description}</b>{data.window && <> · {fmt.when(data.window.start)} → {fmt.when(data.window.end)}</>}</p>
          {data.clashes.length === 0 ? (
            <p className="rounded-md border border-green-200 bg-green-50 p-3 text-green-900">No clashes with the operations calendar{job.building ? ` in ${job.building}` : ""}.</p>
          ) : (
            <ul className="space-y-2">
              {data.clashes.map((c, i) => (
                <li key={i} className="rounded-md border border-red-200 bg-red-50 p-3">
                  <div className="flex flex-wrap items-center gap-2"><b>{c.title}</b><Badge variant="high">{kindLabel(c)}</Badge></div>
                  <div className="text-gray-700">{fmt.when(c.starts_at)} → {fmt.when(c.ends_at)}{c.location ? ` · ${c.location}` : ""}</div>
                </li>
              ))}
            </ul>
          )}
          {data.building_missing && <p className="text-amber-800">This item has no building, so only site-wide events can be checked. Set a building for an accurate check.</p>}
          {data.work_hours.placeholder && <p className="text-xs text-gray-600">Working hours used for recommendations are placeholders ({data.work_hours.start}-{data.work_hours.end}) until WDOD confirms them.</p>}
          <ErrorBox>{err}</ErrorBox>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={onClose}>Close</Button>
            <Button disabled={busy || job.done} onClick={recommend}>{busy ? "Working…" : "Recommend a date"}</Button>
          </div>
        </div>
      )}
    </Modal>
  );
}
