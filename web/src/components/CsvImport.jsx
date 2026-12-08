import { useRef, useState } from "react";
import { FileSpreadsheet, Upload, X } from "lucide-react";
import api, { errorMessage } from "../services/api";
import { Button, ErrorBox, Modal, useToast } from "./ui";

const isCsv = (f) => f && (/\.csv$/i.test(f.name) || f.type === "text/csv" || f.type === "application/vnd.ms-excel");
const size = (n) => (n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`);

/**
 * One CSV import dialog for every page. Drag a file onto the box, or click the box (or the Import button
 * when no file is chosen yet) to open the computer's file picker. A chosen file is checked straight away
 * without saving anything; Import then saves it.
 */
export default function CsvImportModal({ title, endpoint, help, onClose, onDone }) {
  const picker = useRef(null);
  const [file, setFile] = useState(null);
  const [over, setOver] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const toast = useToast();

  const send = async (f, dry) => {
    setBusy(true); setError("");
    const body = new FormData();
    body.append("file", f);
    if (dry) body.append("dry_run", "1");
    try {
      const { data } = await api.post(endpoint, body, { headers: { "Content-Type": "multipart/form-data" } });
      setResult(data);
      if (!dry) { toast(`Imported: ${data.created} created, ${data.updated} updated`); onDone(); }
    } catch (e) { setError(errorMessage(e)); setResult(null); }
    finally { setBusy(false); }
  };

  const choose = (f) => {
    setResult(null); setError("");
    if (!f) return;
    if (!isCsv(f)) { setFile(null); setError(`"${f.name}" is not a CSV file. In Excel use Save As, "CSV UTF-8".`); return; }
    setFile(f);
    send(f, true);                                       // check it right away; nothing is saved
  };

  const browse = () => picker.current?.click();
  const onPick = (e) => { choose(e.target.files?.[0]); e.target.value = ""; };   // reset so the same file can be picked again
  const onDrop = (e) => { e.preventDefault(); setOver(false); choose(e.dataTransfer?.files?.[0]); };
  const key = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); browse(); } };
  const clear = (e) => { e.stopPropagation(); setFile(null); setResult(null); setError(""); };

  return (
    <Modal title={title} onClose={onClose} wide>
      <div className="space-y-3">
        <p className="text-sm text-gray-600">{help}</p>

        <div
          role="button" tabIndex={0} aria-label="Choose a CSV file or drop it here"
          onClick={browse} onKeyDown={key}
          onDragEnter={(e) => { e.preventDefault(); setOver(true); }}
          onDragOver={(e) => { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; setOver(true); }}
          onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOver(false); }}
          onDrop={onDrop}
          className={`flex cursor-pointer flex-col items-center justify-center gap-1 rounded-lg border-2 border-dashed px-4 py-8 text-center transition-colors
            ${over ? "border-blue-500 bg-blue-50" : "border-gray-300 bg-gray-50 hover:border-gray-400"}`}
        >
          {file ? (
            <>
              <FileSpreadsheet size={28} className="text-gray-700" />
              <span className="font-medium break-all">{file.name}</span>
              <span className="text-xs text-gray-600">{size(file.size)} · click or drop another file to replace it</span>
              <button type="button" onClick={clear} className="mt-1 inline-flex items-center gap-1 text-xs text-gray-700 underline"><X size={12} /> Remove</button>
            </>
          ) : (
            <>
              <Upload size={28} className="text-gray-600" />
              <span className="font-medium">{over ? "Drop the file to select it" : "Drag a CSV file here"}</span>
              <span className="text-sm text-gray-600">or click to choose a file from your computer</span>
            </>
          )}
        </div>
        <input ref={picker} type="file" accept=".csv,text/csv" aria-label="CSV file" className="sr-only" tabIndex={-1} onChange={onPick} />

        <ErrorBox>{error}</ErrorBox>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" disabled={busy || !file} onClick={() => send(file, true)}>Check again (saves nothing)</Button>
          <Button disabled={busy} onClick={() => (file ? send(file, false) : browse())}><Upload size={16} /> {file ? "Import" : "Choose file…"}</Button>
        </div>
        {busy && <p className="text-sm text-gray-600" aria-live="polite">Working…</p>}
        {result && (
          <div className="rounded-md border border-gray-200 bg-gray-50 p-3 text-sm" aria-live="polite">
            <p className="font-medium">
              {result.dry_run ? "Check result (nothing saved yet): " : "Imported: "}
              {result.created} created, {result.updated} updated, {result.skipped.length} skipped
            </p>
            {result.dry_run && result.skipped.length === 0 && <p className="mt-1 text-gray-700">Looks fine. Press Import to save it.</p>}
            {result.skipped.length > 0 && (
              <ul className="mt-2 list-disc pl-5 text-red-800 max-h-48 overflow-y-auto">
                {result.skipped.map((s) => <li key={s.line}>Line {s.line}: {s.reason}</li>)}
              </ul>
            )}
          </div>
        )}
      </div>
    </Modal>
  );
}
