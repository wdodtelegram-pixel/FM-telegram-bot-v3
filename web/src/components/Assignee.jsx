import { Select } from "./ui";
import { useApi } from "../hooks";

/** Dropdown of everyone who can be assigned (every approved member). value = member id or "". */
export function AssigneeSelect({ value, onChange }) {
  const { data, error } = useApi("/assignees");
  return (
    <Select label="Assigned to" value={value ?? ""} onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))}>
      <option value="">Unassigned</option>
      {data?.items.map((m) => (
        <option key={m.id} value={m.id}>{m.name}{m.tier === "master_control" ? " (master control)" : ""}</option>
      ))}
      {error && <option disabled>Could not load people</option>}
    </Select>
  );
}

export const assigneeName = (item) => item.assignee?.name || "";

/** Telegram time-input value ("2026-12-03T09:00") from an ISO string, and back to what the API reads. */
export const toInput = (iso, dateOnly = false) => (iso ? iso.slice(0, dateOnly ? 10 : 16) : "");

/** Only the fields that differ from the original, so an edit never overwrites what nobody touched. */
export function changed(original, form) {
  const out = {};
  for (const k of Object.keys(form)) if ((original[k] ?? "") !== (form[k] ?? "")) out[k] = form[k];
  return out;
}
