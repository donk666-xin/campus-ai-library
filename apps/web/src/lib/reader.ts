export type Rect = { x: number; y: number; width: number; height: number };
export type ReaderLocation = {
  document_id: string; page_number: number; chunk_id?: string | null;
  text_range?: { start: number; end: number; source: 'pdf_text' | 'section_text'; unit: 'utf16' | 'codepoint' } | null;
  location: { version: 1; coordinate_space: 'normalized_page'; section_id?: string | null; rects: Rect[] };
  quote: string; file_hash?: string | null;
};
export type ReadingEntry = { id: string; kind: 'HIGHLIGHT' | 'ANNOTATION' | 'NOTE'; anchor: ReaderLocation; content: string; color: string; version: number };
export const MAX_CANVAS_PIXELS = 8_000_000;
export function renderSize(width: number, height: number, scale: number, dpr: number) {
  const cssScale = Math.min(scale, 4096 / Math.max(width, height));
  const ratio = Math.min(dpr, 2, Math.sqrt(MAX_CANVAS_PIXELS / (width * height * cssScale ** 2)));
  return { scale: cssScale, ratio, width: Math.floor(width * cssScale * ratio), height: Math.floor(height * cssScale * ratio) };
}
export function pageWindow(page: number, total: number) {
  const start = Math.floor((page - 1) / 25) * 25 + 1;
  return Array.from({ length: Math.max(0, Math.min(25, total - start + 1)) }, (_, i) => start + i);
}
export function emptyLocation(id: string, page: number, hash: string): ReaderLocation {
  return { document_id: id, page_number: page, file_hash: hash, quote: '', location: { version: 1, coordinate_space: 'normalized_page', rects: [] } };
}
// Preserve UTF-16 indices while ignoring whitespace inserted by different PDF extractors.
export function quoteRange(text: string, quote: string): [number, number] | null {
  const needle = quote.replace(/\s/g, '');
  if (!needle) return null;
  let compact = '';
  const offsets: number[] = [];
  for (let i = 0; i < text.length; i++) if (!/\s/.test(text[i])) { compact += text[i]; offsets.push(i); }
  const index = compact.indexOf(needle);
  // Repeated quotes cannot identify one location reliably; keep the page/excerpt fallback.
  return index < 0 || compact.indexOf(needle, index + 1) >= 0 ? null : [offsets[index], offsets[index + needle.length - 1] + 1];
}
export function normalizedRects(rects: Iterable<Pick<DOMRect, 'left' | 'top' | 'right' | 'bottom'>>, box: Pick<DOMRect, 'left' | 'top' | 'width' | 'height'>): Rect[] {
  if (box.width <= 0 || box.height <= 0) return [];
  return Array.from(rects).map(r => {
    const x = Math.max(0, Math.min(1, (r.left - box.left) / box.width));
    const y = Math.max(0, Math.min(1, (r.top - box.top) / box.height));
    return { x, y, width: Math.max(0, Math.min(1, (r.right - box.left) / box.width) - x), height: Math.max(0, Math.min(1, (r.bottom - box.top) / box.height) - y) };
  }).filter(r => r.width > 0 && r.height > 0).slice(0, 200);
}
