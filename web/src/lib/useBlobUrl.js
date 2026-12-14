import { useEffect, useState } from "react";
import api from "../services/api";

/** An object URL for an authenticated image (the browser cannot send the login header from an <img> tag). */
export default function useBlobUrl(path, version) {
  const [url, setUrl] = useState(null);
  useEffect(() => {
    if (!path) { setUrl(null); return undefined; }
    let alive = true, made = null;
    api.get(path, { responseType: "blob" })
      .then((r) => { if (alive) { made = URL.createObjectURL(r.data); setUrl(made); } })
      .catch(() => alive && setUrl(null));
    return () => { alive = false; if (made) URL.revokeObjectURL(made); };
  }, [path, version]);
  return url;
}
