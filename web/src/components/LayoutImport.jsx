import { useEffect, useState } from "react";
import api, { errorMessage } from "../services/api";
import { Button, ErrorBox, Modal, Select, useToast } from "./ui";
import Dropzone from "./Dropzone";
import { imageBlob, isImage, isPdf, renderPdf } from "../lib/pdf";

/**
 * Import layout plans for the zones. A PDF is read in the browser and each page can be given to a zone (so one PDF with
 * the four zone plans fills all four in one go); a PNG, JPG or WebP goes to one zone. With `zone` set it replaces that zone only.
 */
export default function LayoutImport({ zone, status, onClose, onDone }) {
  const [file, setFile] = useState(null);
  const [pages, setPages] = useState([]);                  // [{number, blob, url}]
  const [pick, setPick] = useState({});                    // page number -> zone ("" = not used)
  const [trim, setTrim] = useState(true);                // crop the empty margins of the page
  const [reading, setReading] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const withPins = (z) => status?.find((s) => s.zone === Number(z))?.pin_count || 0;

  useEffect(() => () => pages.forEach((p) => p.url && URL.revokeObjectURL(p.url)), [pages]);

  const choose = async (f, trimOn = trim) => {
    setError(""); setPages([]); setPick({}); setFile(null);
    if (!isPdf(f) && !isImage(f)) { setError(`"${f.name}" is not a PDF, PNG, JPG or WebP file.`); return; }
    setFile(f); setReading(true);
    try {
      if (isPdf(f)) {
        const { pages: rendered, total } = await renderPdf(f, { trim: trimOn });
        setPages(rendered);
        const first = {};
        rendered.forEach((p) => { first[p.number] = zone ? (p.number === 1 ? String(zone) : "") : (p.number <= 4 ? String(p.number) : ""); });
        setPick(first);
        if (total > rendered.length) setError(`Only the first ${rendered.length} of ${total} pages are shown.`);
      } else {
        const blob = await imageBlob(f, { trim: trimOn });
        setPages([{ number: 1, blob, url: URL.createObjectURL(blob) }]);
        setPick({ 1: zone ? String(zone) : String(status?.find((s) => !s.has_image)?.zone || 1) });
      }
    } catch (e) { setError(`Could not read that file: ${e.message || e}`); setFile(null); }
    finally { setReading(false); }
  };

  const chosen = pages.filter((p) => pick[p.number]);
  const targets = chosen.map((p) => Number(pick[p.number]));
  const duplicate = targets.length !== new Set(targets).size;

  const go = async () => {
    setBusy(true); setError("");
    try {
      for (const p of chosen) {
        const body = new FormData();
        const name = isPdf(file) ? `${file.name.replace(/\.pdf$/i, "")} p${p.number}.jpg` : file.name;
        body.append("file", p.blob, name);
        await api.put(`/landscaping/layouts/${pick[p.number]}`, body, { headers: { "Content-Type": "multipart/form-data" } });
      }
      toast(`${chosen.length} layout${chosen.length === 1 ? "" : "s"} imported`);
      onDone(); onClose();
    } catch (e) { setError(errorMessage(e)); } finally { setBusy(false); }
  };

  const zoneOptions = zone ? [zone] : [1, 2, 3, 4];
  return (
    <Modal title={zone ? `Import the layout for Zone ${zone}` : "Import zone layouts"} onClose={onClose} wide>
      <div className="space-y-3 text-sm">
        <p className="text-gray-600">
          Choose a PDF or an image of the layout plan. {zone ? "For a PDF, pick the page to use." : "A PDF with one page per zone fills the zones in one go: page 1 goes to Zone 1, page 2 to Zone 2 and so on, and you can change that below."} Pins you have already dropped keep their positions if you replace a layout.
        </p>
        <Dropzone onFile={choose} accept=".pdf,.png,.jpg,.jpeg,.webp,application/pdf,image/png,image/jpeg,image/webp"
          label="Choose a layout file or drop it here" hint="Drag a PDF or image here" sub="or click to choose a file from your computer">
          {file && <span className="font-medium break-all">{file.name}</span>}
          {file && <span className="text-xs text-gray-600">{reading ? "Reading…" : `${pages.length} page${pages.length === 1 ? "" : "s"} ready · click or drop another file to replace it`}</span>}
        </Dropzone>
        <label className="flex items-center gap-2"><input type="checkbox" checked={trim} onChange={(e) => { setTrim(e.target.checked); if (file) choose(file, e.target.checked); }} /> Crop the empty white margins (makes the map larger on screen)</label>
        {reading && <p className="text-gray-600" aria-live="polite">Reading the file…</p>}
        {pages.length > 0 && (
          <div className="grid gap-3 sm:grid-cols-2" aria-label="Pages">
            {pages.map((p) => (
              <div key={p.number} className="rounded-md border border-gray-200 p-2 space-y-2">
                <img src={p.url} alt={`Page ${p.number}`} className="max-h-56 w-full object-contain bg-white" />
                {zone && pages.length > 1 ? (
                  <label className="flex items-center gap-2"><input type="radio" name="page" checked={!!pick[p.number]} onChange={() => setPick(Object.fromEntries(pages.map((q) => [q.number, q.number === p.number ? String(zone) : ""])))} /> Use page {p.number}</label>
                ) : (
                  <Select label={pages.length > 1 ? `Page ${p.number} goes to` : "Goes to"} value={pick[p.number] || ""} onChange={(e) => setPick({ ...pick, [p.number]: e.target.value })}>
                    {!zone && <option value="">Not used</option>}
                    {zoneOptions.map((z) => <option key={z} value={z}>Zone {z}{status?.find((s) => s.zone === z)?.has_image ? " (replaces the current layout)" : ""}</option>)}
                  </Select>
                )}
                {pick[p.number] && withPins(pick[p.number]) > 0 && <p className="text-xs text-amber-800">Zone {pick[p.number]} has {withPins(pick[p.number])} pin(s): they keep their positions, so check them afterwards.</p>}
              </div>
            ))}
          </div>
        )}
        {duplicate && <p className="text-red-800">Two pages are going to the same zone. Give each zone one page.</p>}
        <ErrorBox>{error}</ErrorBox>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button disabled={busy || reading || chosen.length === 0 || duplicate} onClick={go}>{busy ? "Importing…" : `Import ${chosen.length || ""} layout${chosen.length === 1 ? "" : "s"}`}</Button>
        </div>
      </div>
    </Modal>
  );
}
