// Real PDF.js parsing and rasterization in Node, not a substitute for browser UI QA.
import assert from 'node:assert/strict';
import { performance } from 'node:perf_hooks';
import { fileURLToPath } from 'node:url';
import { getDocument } from 'pdfjs-dist/legacy/build/pdf.mjs';
import { createCanvas } from '@napi-rs/canvas';
import { renderSize, MAX_CANVAS_PIXELS } from '../src/lib/reader.ts';

function fixture(count) {
  const objects = ['<< /Type /Catalog /Pages 2 0 R >>', '', '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>'];
  const pages = [];
  for (let p = 1; p <= count; p++) {
    const index = objects.length + 1; pages.push(`${index} 0 R`);
    const stream = `BT /F1 24 Tf 50 700 Td (Campus Library page ${p}) Tj ET`;
    objects.push(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents ${index + 1} 0 R >>`);
    objects.push(`<< /Length ${Buffer.byteLength(stream)} >>\nstream\n${stream}\nendstream`);
  }
  objects[1] = `<< /Type /Pages /Kids [${pages.join(' ')}] /Count ${count} >>`;
  let pdf = '%PDF-1.4\n'; const offsets = [0];
  for (let i = 0; i < objects.length; i++) { offsets.push(Buffer.byteLength(pdf)); pdf += `${i + 1} 0 obj\n${objects[i]}\nendobj\n`; }
  const xref = Buffer.byteLength(pdf);
  pdf += `xref\n0 ${offsets.length}\n0000000000 65535 f \n`;
  pdf += offsets.slice(1).map(n => `${String(n).padStart(10,'0')} 00000 n \n`).join('');
  pdf += `trailer\n<< /Size ${offsets.length} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF`;
  return new Uint8Array(Buffer.from(pdf));
}
const started = performance.now();
const task = getDocument({data: fixture(500), standardFontDataUrl: fileURLToPath(new URL('../node_modules/pdfjs-dist/standard_fonts/', import.meta.url)).replaceAll('\\', '/'), useSystemFonts: false});
const pdf = await task.promise;
assert.equal(pdf.numPages, 500);
const loadedAt = performance.now();
const timings = [];
let maximumPixels = 0;
for (const number of [1,250,500,2,499]) {
  const before = performance.now();
  const page = await pdf.getPage(number);
  const viewport = page.getViewport({scale: 1});
  const size = renderSize(viewport.width, viewport.height, 1.5, 2);
  const canvas = createCanvas(size.width, size.height);
  maximumPixels = Math.max(maximumPixels, canvas.width * canvas.height);
  await page.render({canvas, viewport: page.getViewport({scale: size.scale}), transform: [size.ratio,0,0,size.ratio,0,0]}).promise;
  const content = await page.getTextContent();
  assert.ok(content.items.some(item => item.str?.includes(`page ${number}`)));
  assert.ok(canvas.toBuffer('image/png').length > 1000);
  timings.push({page: number, ms: Math.round(performance.now() - before)});
  page.cleanup(); canvas.width = 1; canvas.height = 1;
}
await task.destroy();
assert.ok(maximumPixels <= MAX_CANVAS_PIXELS);
console.log(JSON.stringify({fixture: '500-page text PDF', pagesRendered: timings.length, activeCanvases: 1, loadMs: Math.round(loadedAt - started), timings, maximumPixels, canvasMB: +(maximumPixels * 4 / 1024 ** 2).toFixed(1), totalMs: Math.round(performance.now() - started), scope: 'Node PDF.js; browser layout, text selection and scanned/image-heavy PDFs require browser QA'}, null, 2));
