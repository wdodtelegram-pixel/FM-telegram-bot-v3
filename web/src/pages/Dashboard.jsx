import { Link } from "react-router-dom";
import { Card, ErrorBox, Spinner, Table, Td, Th } from "../components/ui";
import { useApi } from "../hooks";

const Stat = ({ label, value, to, tone = "" }) => (
  <Link to={to} className="block rounded-md border border-gray-200 bg-gray-50 p-3 hover:bg-gray-100">
    <div className={`text-2xl font-bold ${tone}`}>{value}</div>
    <div className="text-xs text-gray-600">{label}</div>
  </Link>
);

export default function Dashboard() {
  const { data, error, loading } = useApi("/dashboard");
  if (loading && !data) return <Spinner />;
  if (error) return <ErrorBox>{error}</ErrorBox>;
  const { scheduled: s, reports: r, access: a, major: m, calendar: c } = data;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">Dashboard</h1>
      <div className="grid gap-4 lg:grid-cols-2 xl:grid-cols-4">
        <Card title="Scheduled items & events">
          <div className="grid grid-cols-2 gap-3">
            <Stat label="Total" value={s.total} to="/scheduled" />
            <Stat label="Today" value={s.today} to="/scheduled" />
            <Stat label="Next 7 days" value={s.next_7_days} to="/scheduled" />
            <Stat label="Overdue" value={s.overdue} to="/scheduled" tone={s.overdue ? "text-red-700" : ""} />
          </div>
        </Card>
        <Card title="Major maintenance">
          <div className="grid grid-cols-2 gap-3">
            <Stat label="Ongoing" value={m.ongoing} to="/major" />
            <Stat label="Upcoming" value={m.upcoming} to="/major" />
            <Stat label="Finished" value={m.finished} to="/major" />
          </div>
        </Card>
        <Card title="Google Calendar">
          <div className="grid grid-cols-1 gap-3">
            <Link to="/google-calendar" className="block rounded-md border border-gray-200 bg-gray-50 p-3 hover:bg-gray-100">
              <div className={`text-lg font-bold ${c.last_error ? "text-red-700" : ""}`}>{!c.configured ? "Not set up" : c.last_error ? "Needs attention" : c.last_ok_at ? "Connected" : "Waiting for first sync"}</div>
              <div className="text-xs text-gray-600">{c.last_ok_at ? `Last success ${new Date(c.last_ok_at).toLocaleString()}` : "Push maintenance to Google automatically"}</div>
            </Link>
          </div>
        </Card>
        <Card title="Defect reports">
          <div className="grid grid-cols-2 gap-3">
            <Stat label="Open" value={r.open} to="/defects" />
            <Stat label="Last 7 days" value={r.last_7_days} to="/defects" />
            <Stat label="Matched a scheduled item" value={r.scheduled} to="/defects" />
            <Stat label="Unscheduled" value={r.unscheduled} to="/defects" />
          </div>
          <p className="mt-3 text-xs text-gray-600">{r.added_to_existing} report(s) were added to an earlier report instead of creating a duplicate.</p>
        </Card>
        <Card title="Access">
          <div className="grid grid-cols-2 gap-3">
            <Stat label="Waiting for approval" value={a.pending} to="/access" tone={a.pending ? "text-red-700" : ""} />
            <Stat label="Approved" value={a.approved} to="/access" />
            <Stat label="Master control" value={a.master_control} to="/access" />
            <Stat label="Denied / revoked" value={a.denied + a.revoked} to="/access" />
          </div>
        </Card>
      </div>

      <Card title="By equipment type">
        <Table>
          <thead><tr><Th>Type</Th><Th>Scheduled</Th><Th>Not done</Th><Th>Overdue</Th><Th>Defect reports</Th></tr></thead>
          <tbody>
            {s.by_type.map((t) => (
              <tr key={t.key}>
                <Td>{t.emoji} {t.name}</Td><Td>{t.scheduled_total}</Td><Td>{t.scheduled_open}</Td><Td className={t.scheduled_overdue ? "text-red-700 font-medium" : ""}>{t.scheduled_overdue}</Td><Td>{t.reports}</Td>
              </tr>
            ))}
          </tbody>
        </Table>
      </Card>
    </div>
  );
}
