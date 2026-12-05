import { cp, mkdir, readFile } from 'node:fs/promises';
const source = new URL('../node_modules/pdfjs-dist/', import.meta.url);
const { version } = JSON.parse(await readFile(new URL('package.json', source), 'utf8'));
const dest = new URL(`../public/pdfjs/${version}/`, import.meta.url);
await mkdir(dest, { recursive: true });
for (const name of ['cmaps', 'standard_fonts', 'wasm', 'LICENSE']) {
  await cp(new URL(name, source), new URL(name, dest), { recursive: true });
}
await cp(new URL('build/pdf.worker.min.mjs', source), new URL('pdf.worker.min.mjs', dest));
console.log(`Prepared self-hosted PDF.js ${version}`);
