import { useRef, useState } from "react";
import { Upload } from "lucide-react";

/** A box to drop a file on, or click to open the file picker. Calls onFile(file) with the chosen file. */
export default function Dropzone({ onFile, accept, label = "Choose a file or drop it here", hint = "Drag a file here", sub = "or click to choose one from your computer", children }) {
  const picker = useRef(null);
  const [over, setOver] = useState(false);
  const key = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); picker.current?.click(); } };
  return (
    <>
      <div
        role="button" tabIndex={0} aria-label={label}
        onClick={() => picker.current?.click()} onKeyDown={key}
        onDragEnter={(e) => { e.preventDefault(); setOver(true); }}
        onDragOver={(e) => { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; setOver(true); }}
        onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOver(false); }}
        onDrop={(e) => { e.preventDefault(); setOver(false); const f = e.dataTransfer?.files?.[0]; if (f) onFile(f); }}
        className={`flex cursor-pointer flex-col items-center justify-center gap-1 rounded-lg border-2 border-dashed px-4 py-8 text-center transition-colors ${over ? "border-blue-500 bg-blue-50" : "border-gray-300 bg-gray-50 hover:border-gray-400"}`}
      >
        {children || (<><Upload size={28} className="text-gray-600" /><span className="font-medium">{over ? "Drop the file to select it" : hint}</span><span className="text-sm text-gray-600">{sub}</span></>)}
      </div>
      <input ref={picker} type="file" accept={accept} aria-label="File" className="sr-only" tabIndex={-1}
        onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) onFile(f); }} />
    </>
  );
}
