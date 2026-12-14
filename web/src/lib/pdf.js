// Turning a chosen file into something the layout upload accepts (PNG, JPG or WebP, at most 5 MB).
// PDFs are read in the browser with pdf.js, loaded only when a PDF is actually chosen.

const LIMIT = 4.5 * 1024 * 1024;
const OK = ["image/png", "image/jpeg", "image/webp"];

const toBlob = (canvas, type, quality) => new Promise((resolve) => canvas.toBlob(resolve, type, quality));

/** JPEG, lowering the quality until it fits the upload limit. */
async function jpegWithin(canvas) {
  for (const q of [0.9, 0.8, 0.7, 0.55]) {
    const blob = await toBlob(canvas, "image/jpeg", q);
    if (blob && blob.size <= LIMIT) return blob;
  }
  return toBlob(canvas, "image/jpeg", 0.4);
}

/**
 * Crop the empty white margins of a scanned page. A row or column only counts as content when it has a handful of
 * dark pixels, so specks of dust at the edges of a scan do not stop the crop. Returns the same canvas when there is
 * nothing worth cropping.
 */
export function trimCanvas(canvas, { threshold = 232, minPixels = 6, pad = 0.015 } = {}) {
  const { width, height } = canvas;
  const { data } = canvas.getContext("2d").getImageData(0, 0, width, height);
  const rows = new Uint32Array(height), cols = new Uint32Array(width);
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const i = (y * width + x) * 4;
      if (data[i + 3] > 0 && (data[i] < threshold || data[i + 1] < threshold || data[i + 2] < threshold)) { rows[y]++; cols[x]++; }
    }
  }
  const first = (a) => a.findIndex((n) => n >= minPixels);
  const last = (a) => { for (let i = a.length - 1; i >= 0; i--) if (a[i] >= minPixels) return i; return -1; };
  let top = first(rows), bottom = last(rows), left = first(cols), right = last(cols);
  if (top < 0 || left < 0) return canvas;                                  // blank page: leave it
  const px = Math.round(width * pad), py = Math.round(height * pad);
  left = Math.max(0, left - px); right = Math.min(width - 1, right + px);
  top = Math.max(0, top - py); bottom = Math.min(height - 1, bottom + py);
  const w = right - left + 1, h = bottom - top + 1;
  if (w * h >= width * height * 0.97) return canvas;                       // nothing worth cropping
  const out = document.createElement("canvas");
  out.width = w; out.height = h;
  out.getContext("2d").drawImage(canvas, left, top, w, h, 0, 0, w, h);
  return out;
}

export const isPdf = (f) => /\.pdf$/i.test(f.name) || f.type === "application/pdf";
export const isImage = (f) => OK.includes(f.type) || /\.(png|jpe?g|webp)$/i.test(f.name);

/** [{number, blob, url, width, height}] for the pages of a PDF, drawn on white at up to maxSide pixels. */
export async function renderPdf(file, { maxPages = 12, maxSide = 2400, trim = true } = {}) {
  const pdfjs = await import("pdfjs-dist");
  const worker = (await import("pdfjs-dist/build/pdf.worker.min.mjs?url")).default;
  pdfjs.GlobalWorkerOptions.workerSrc = worker;
  const doc = await pdfjs.getDocument({ data: await file.arrayBuffer() }).promise;
  const pages = [];
  for (let n = 1; n <= Math.min(doc.numPages, maxPages); n++) {
    const page = await doc.getPage(n);
    const base = page.getViewport({ scale: 1 });
    const viewport = page.getViewport({ scale: Math.min(4, maxSide / Math.max(base.width, base.height)) });
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(viewport.width); canvas.height = Math.round(viewport.height);
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, canvas.width, canvas.height);          // a transparent page would turn black in a JPEG
    await page.render({ canvasContext: ctx, viewport }).promise;
    const done = trim ? trimCanvas(canvas) : canvas;
    const blob = await jpegWithin(done);
    pages.push({ number: n, blob, url: URL.createObjectURL(blob), width: done.width, height: done.height });
  }
  return { pages, total: doc.numPages };
}

/** An image file as a blob the server accepts: used as is when small enough, else shrunk to a JPEG. */
export async function imageBlob(file, { maxSide = 2800, trim = true } = {}) {
  const small = OK.includes(file.type) && file.size <= LIMIT;
  if (small && !trim) return file;
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bitmap.width * scale); canvas.height = Math.round(bitmap.height * scale);
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  const done = trim ? trimCanvas(canvas) : canvas;
  if (small && done === canvas) return file;                              // nothing cropped, nothing to shrink
  return jpegWithin(done);
}
