import { useState } from "react";
import { Copy, RefreshCw } from "lucide-react";
import api, { errorMessage } from "../services/api";
import { Badge, Button, Card, ErrorBox, Spinner, useToast } from "../components/ui";
import { fmt, useApi } from "../hooks";

const Row = ({ label, children }) => (
  <div className="grid grid-cols-[11rem_1fr] gap-2 py-1 text-sm"><dt className="text-gray-500">{label}</dt><dd className="break-words">{children}</dd></div>
);

export default function GoogleCalendar() {
  const { data, error, loading, reload } = useApi("/calendar/status");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [confirmRegen, setConfirmRegen] = useState(false);
  const toast = useToast();

  const run = async (fn, ok) => {
    setBusy(true); setErr("");
    try { await fn(); toast(ok); await reload(); } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); setConfirmRegen(false); }
  };
  const copy = async () => {
    try { await navigator.clipboard.writeText(feedUrl); toast("Feed link copied"); } catch { toast("Select the link and copy it"); }
  };

  if (loading && !data) return <Spinner />;
  if (error) return <ErrorBox>{error}</ErrorBox>;
  // The API only knows its own address; people reach the website, which proxies /api, so build the link from the address bar.
  const feedUrl = data.feed_url.replace(/^https?:\/\/[^/]+/, window.location.origin);
  const waiting = data.sync_requested_at && (!data.last_run_at || data.sync_requested_at > data.last_run_at);
  const state = !data.configured ? ["Not set up", "default"] : data.last_error ? ["Needs attention", "high"] : data.last_ok_at ? ["Connected", "reviewed"] : ["Waiting for the first sync", "default"];

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-bold">Google Calendar</h1>
        <p className="text-sm text-gray-600">
          Maintenance is pushed to a Google calendar automatically (one way: edits made in Google are overwritten). WDOD's operations calendar is read so
          clashes are checked against live data. The app never writes to the operations calendar.
        </p>
      </div>

      <Card title="Connection" actions={<Badge variant={state[1]}>{state[0]}</Badge>}>
        <dl>
          <Row label="Service account">{data.account_email || <span className="text-gray-500">{data.operations_calendar === "Public iCal link" && !data.maintenance_calendar ? "Not needed: reading a public link" : "Not found. Add the key file (see the steps below)."}</span>}</Row>
          <Row label="Maintenance calendar">{data.maintenance_calendar || <span className="text-gray-500">Not set: nothing is published to Google (optional)</span>}{data.maintenance_calendar && <span className="text-gray-500"> (written to)</span>}</Row>
          <Row label="Operations calendar">{data.operations_calendar || <span className="text-gray-500">Not set: WDOD events are not read from Google</span>}{data.operations_calendar && <span className="text-gray-500"> (read only)</span>}</Row>
          <Row label="Last sync">{data.last_run_at ? fmt.when(data.last_run_at) : "never"}{data.last_ok_at && data.last_ok_at !== data.last_run_at ? ` (last success ${fmt.when(data.last_ok_at)})` : ""}</Row>
          <Row label="Last run">{data.created} created, {data.updated} updated, {data.deleted} deleted{data.failed ? `, ${data.failed} failed` : ""}{data.pending ? `, ${data.pending} waiting for the next run` : ""}; {data.operations_read} operations events read</Row>
        </dl>
        {data.last_error && <p className="mt-2 rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-900">{data.last_error}</p>}
        {!data.configured && (
          <p className="mt-2 rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
            Google Calendar is switched off until a calendar ID (or public link) is set in <code>.env</code> and the bot is restarted. Everything else works without it.
          </p>
        )}
        <ErrorBox>{err}</ErrorBox>
        <div className="mt-3 flex items-center gap-3">
          <Button disabled={busy || !data.configured} onClick={() => run(() => api.post("/calendar/sync"), "Sync requested: the bot picks it up within about 30 seconds")}><RefreshCw size={16} /> Sync now</Button>
          {waiting && <span className="text-sm text-gray-600">Requested, waiting for the bot…</span>}
          <Button variant="ghost" onClick={reload}>Refresh</Button>
        </div>
      </Card>

      <Card title="Subscribe from any calendar app (read-only link)">
        <p className="text-sm text-gray-600 mb-2">
          Paste this link into Google Calendar (<i>Other calendars → From URL</i>), Outlook or Apple Calendar. It shows the same maintenance schedule as the push, with Done items marked [DONE].
          Google refreshes subscribed links only every few hours up to a day, so the automatic push above is the fast path.
        </p>
        <div className="flex gap-2">
          <input readOnly aria-label="Feed link" value={feedUrl} onFocus={(e) => e.target.select()} className="flex-1 rounded-md border border-gray-300 bg-gray-50 px-3 py-2 text-sm font-mono" />
          <Button variant="outline" onClick={copy}><Copy size={16} /> Copy</Button>
        </div>
        <p className="mt-2 text-sm text-red-800"><b>Treat this link like a password:</b> anyone who has it can see the schedule. If it leaks, generate a new one; the old link stops working at once.</p>
        <div className="mt-2">
          {!confirmRegen
            ? <Button variant="danger_outline" disabled={busy} onClick={() => setConfirmRegen(true)}>Generate a new link</Button>
            : <span className="inline-flex items-center gap-2 text-sm">Replace the link? Anyone using the old one loses access.
                <Button variant="danger" size="sm" disabled={busy} onClick={() => run(() => api.post("/calendar/feed-key/regenerate"), "New link generated")}>Yes, replace it</Button>
                <Button variant="ghost" size="sm" onClick={() => setConfirmRegen(false)}>No</Button></span>}
        </div>
      </Card>

      <Card title="Set it up (once)">
        <ol className="list-decimal pl-5 space-y-1 text-sm text-gray-800">
          <li><b>Simplest (read only):</b> if you only have WDOD's public calendar link, set <code>GOOGLE_OPERATIONS_CALENDAR_ID</code> (the calendar must be public) or <code>GOOGLE_OPERATIONS_ICS_URL</code> in <code>.env</code> and restart. No key file is needed; steps 1-5 below are then not required. Google refreshes public links slowly (up to a few hours).</li>
          <li>In Google Cloud, create a project, enable the <b>Google Calendar API</b>, create a <b>service account</b> and download its <b>JSON key</b>.</li>
          <li>Save the key as <code>secrets/google-service-account.json</code> next to <code>docker-compose.yml</code> (it is never committed).</li>
          <li>Share WDOD's <b>operations</b> calendar with the service account's email with <b>See all event details</b> (this is how clash checks see WDOD's events).</li>
          <li>Optional: create a <b>maintenance</b> calendar and share it with the same email with <b>Make changes to events</b>, to publish the schedule to Google. Skip it if maintenance only comes from CSV.</li>
          <li>In <code>.env</code> set <code>GOOGLE_SERVICE_ACCOUNT_FILE=/secrets/google-service-account.json</code> and <code>GOOGLE_OPERATIONS_CALENDAR_ID</code> (plus <code>GOOGLE_MAINTENANCE_CALENDAR_ID</code> if you publish), then restart the bot.</li>
        </ol>
        <p className="mt-2 text-xs text-gray-600">Full steps and a test checklist are in the README. If you set both, they must be different calendars.</p>
      </Card>
    </div>
  );
}
