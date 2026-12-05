"use client";
import { useEffect, useRef, useState, type CSSProperties } from 'react';
import type { PDFDocumentProxy, PDFPageProxy, RenderTask, TextLayer } from 'pdfjs-dist';
import { emptyLocation, normalizedRects, quoteRange, renderSize, type ReaderLocation, type ReadingEntry, type Rect } from '@/lib/reader';

function domRange(root: HTMLElement, start: number, end: number) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const range = document.createRange();
  let node: Node | null, offset = 0, found = false;
  while ((node = walker.nextNode())) {
    const length = node.textContent?.length ?? 0;
    if (!found && start < offset + length) { range.setStart(node, start - offset); found = true; }
    if (found && end <= offset + length) { range.setEnd(node, end - offset); return range; }
    offset += length;
  }
  return null;
}
function locate(root: HTMLElement, anchor: ReaderLocation): Rect[] {
  if (anchor.location.rects.length) return anchor.location.rects;
  const span = quoteRange(root.textContent ?? '', anchor.quote);
  const range = span && domRange(root, ...span);
  return range ? normalizedRects(range.getClientRects(), root.getBoundingClientRect()) : [];
}
const colors: Record<string, string> = {yellow: '#facc15', green: '#4ade80', blue: '#60a5fa', pink: '#f472b6'};
export function PdfPage({ pdf, page, scale, id, hash, entries, target, onSelect }: {
  pdf: PDFDocumentProxy; page: number; scale: number; id: string; hash: string;
  entries: ReadingEntry[]; target: ReaderLocation | null; onSelect: (anchor: ReaderLocation | null) => void;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const textRoot = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({width: 612, height: 792, scale: 1});
  const [ready, setReady] = useState(false);
  const [error, setError] = useState('');
  const [marks, setMarks] = useState<{rect: Rect; color: string}[]>([]);
  useEffect(() => {
    let active = true, task: RenderTask | undefined, layer: TextLayer | undefined, loaded: PDFPageProxy | undefined;
    const element = canvas.current!, container = textRoot.current!;
    async function render() {
      try {
        const lib = await import('pdfjs-dist');
        loaded = await pdf.getPage(page);
        if (!active) { loaded.cleanup(); return; }
        const base = loaded.getViewport({scale: 1});
        const budget = renderSize(base.width, base.height, scale, window.devicePixelRatio || 1);
        const viewport = loaded.getViewport({scale: budget.scale});
        setSize({width: viewport.width, height: viewport.height, scale: budget.scale});
        element.width = budget.width; element.height = budget.height;
        container.style.setProperty('--total-scale-factor', String(budget.scale));
        container.replaceChildren();
        task = loaded.render({canvas: element, viewport, transform: [budget.ratio, 0, 0, budget.ratio, 0, 0]});
        await task.promise;
        if (!active) return;
        layer = new lib.TextLayer({textContentSource: loaded.streamTextContent(), container, viewport});
        await layer.render();
        if (active) setReady(true);
      } catch (err) { if (active) setError(err instanceof Error ? `该页无法显示：${err.message}` : '该页无法显示'); }
    }
    void render();
    return () => {
      active = false; task?.cancel(); layer?.cancel(); container.replaceChildren();
      void Promise.resolve(task?.promise).catch(() => {}).finally(() => { loaded?.cleanup(); element.width = 0; element.height = 0; });
    };
  }, [pdf, page, scale]);
  useEffect(() => {
    if (!ready || !textRoot.current) return;
    const root = textRoot.current;
    const result = entries.filter(e => e.anchor.page_number === page && e.anchor.file_hash === hash)
      .flatMap(e => locate(root, e.anchor).map(rect => ({rect, color: colors[e.color] ?? colors.yellow})));
    if (target?.page_number === page) result.push(...locate(root, target).map(rect => ({rect, color: '#fb923c'})));
    // Derived from the completed text layer, not from React's DOM during render.
    setMarks(result);
  }, [entries, target, page, hash, ready]);
  function select() {
    const selection = window.getSelection(), root = textRoot.current;
    if (!root || !selection || selection.isCollapsed || !selection.rangeCount) { onSelect(null); return; }
    const range = selection.getRangeAt(0);
    if (!root.contains(range.startContainer) || !root.contains(range.endContainer)) { onSelect(null); return; }
    const prefix = document.createRange(); prefix.selectNodeContents(root); prefix.setEnd(range.startContainer, range.startOffset);
    const start = prefix.toString().length, quote = range.toString();
    if (!quote.trim() || quote.length > 5000) { onSelect(null); return; }
    const anchor = emptyLocation(id, page, hash);
    anchor.quote = quote;
    anchor.text_range = {start, end: start + quote.length, source: 'pdf_text', unit: 'utf16'};
    anchor.location.rects = normalizedRects(range.getClientRects(), root.getBoundingClientRect());
    onSelect(anchor);
  }
  return <div className="relative min-w-fit py-4">
    {!ready && !error && <p role="status" className="p-3 text-sm">正在绘制第 {page} 页…</p>}
    {error && <p className="error p-3" role="alert">{error}</p>}
    <div className="pdf-page relative mx-auto bg-white shadow" style={{width: size.width, height: size.height, '--total-scale-factor': size.scale} as CSSProperties}>
      <canvas ref={canvas} aria-label={`文档第 ${page} 页`} style={{width: size.width, height: size.height}} />
      <div ref={textRoot} className="textLayer" onPointerUp={select} onKeyUp={select} tabIndex={0} aria-label="可选择的页面文字" />
      <div className="pointer-events-none absolute inset-0" aria-hidden="true">{marks.map(({rect, color}, i) => <span key={i} className="absolute opacity-35 mix-blend-multiply" style={{left: `${rect.x * 100}%`, top: `${rect.y * 100}%`, width: `${rect.width * 100}%`, height: `${rect.height * 100}%`, background: color}} />)}</div>
    </div>
  </div>;
}
