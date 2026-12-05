"use client";
import { useCallback, useEffect, useState, type FormEvent } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import type { PDFDocumentProxy } from 'pdfjs-dist';
import { api, errorMessage } from '@/lib/api';
import type { Resource } from '@/lib/documents';
import { emptyLocation, pageWindow, quoteRange, type ReaderLocation, type ReadingEntry } from '@/lib/reader';
import { RequireAuth } from '@/components/require-auth';
import { useAuth } from '@/components/auth-provider';
import { Button } from '@/components/ui/button';
import { PdfPage } from './pdf-page';
import './reader.css';
import { ReadingAssistant } from './reading-assistant';
import { relatedURL, type ReadingLaunch } from '@/lib/ai-reading';

type Info = {document: Resource; page_count: number; file_hash: string};
type Hit = {page_number: number; snippet: string; anchor: ReaderLocation};
type Outline = {title: string; dest: string | unknown[] | null; depth: number};
type Draft = {kind: ReadingEntry['kind']; anchor: ReaderLocation; content: string; entry?: ReadingEntry};
function ExtractedText({text, target}: {text: string; target: ReaderLocation | null}) {
  const span = target && quoteRange(text, target.quote);
  return span ? <>{text.slice(0, span[0])}<mark className="bg-orange-200">{text.slice(...span)}</mark>{text.slice(span[1])}</> : text;
}
function Reader({id}: {id: string}) {
  const [aiLaunch, setAiLaunch] = useState<ReadingLaunch | null>(null);
  const params = useSearchParams();
  const [info, setInfo] = useState<Info | null>(null);
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null);
  const [outline, setOutline] = useState<Outline[]>([]);
  const [outlineOffset, setOutlineOffset] = useState(0);
  const [page, setPage] = useState(1);
  const [scale, setScale] = useState(1);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [progress, setProgress] = useState('正在载入资料…');
  const [target, setTarget] = useState<ReaderLocation | null>(null);
  const [selected, setSelected] = useState<ReaderLocation | null>(null);
  const [entries, setEntries] = useState<ReadingEntry[]>([]);
  const [entryOffset, setEntryOffset] = useState(0);
  const [entryMore, setEntryMore] = useState(false);
  const [revision, setRevision] = useState(0);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [busy, setBusy] = useState(false);
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<{items: Hit[]; has_more: boolean} | null>(null);
  const [searchOffset, setSearchOffset] = useState(0);
  const [searchBusy, setSearchBusy] = useState(false);
  const [text, setText] = useState<{section_id: string; text: string} | null>(null);
  const [showText, setShowText] = useState(false);
  const base = `/documents/${id}/reader`;
  const chunk = params.get('chunk_id'), initialPage = params.get('page');
  useEffect(() => {
    const controller = new AbortController();
    api<Info>(base, {signal: controller.signal}).then(setInfo).catch(err => { if (!controller.signal.aborted) setError(errorMessage(err)); });
    return () => controller.abort();
  }, [base]);
  useEffect(() => {
    if (!info || info.document.file_type !== 'pdf') return;
    let active = true, task: ReturnType<typeof import('pdfjs-dist')['getDocument']> | undefined;
    async function load() {
      try {
        const lib = await import('pdfjs-dist');
        if (!active) return;
        const assets = `/pdfjs/${lib.version}/`;
        lib.GlobalWorkerOptions.workerSrc = `${assets}pdf.worker.min.mjs`;
        task = lib.getDocument({url: `/api/v1/documents/${id}/file?download=false`, withCredentials: true,
          cMapUrl: `${assets}cmaps/`, cMapPacked: true, standardFontDataUrl: `${assets}standard_fonts/`, wasmUrl: `${assets}wasm/`,
          disableStream: true, disableAutoFetch: true, rangeChunkSize: 262144, enableXfa: false});
        task.onProgress = (p: {loaded: number; total: number}) => { if (active) setProgress(p.total ? `正在读取文件 ${Math.min(100, Math.round(p.loaded / p.total * 100))}%` : '正在读取文件…'); };
        const document = await task.promise;
        if (!active) return;
        setPdf(document); setProgress('');
        const tree = await document.getOutline();
        const flattened: Outline[] = [];
        const pending = (tree ?? []).map(item => ({item, depth: 0})).reverse();
        while (pending.length && flattened.length < 2000) {
          const {item, depth} = pending.pop()!;
          flattened.push({title: item.title, dest: item.dest, depth});
          for (let i = item.items.length - 1; i >= 0; i--) pending.push({item: item.items[i], depth: depth + 1});
        }
        if (active) setOutline(flattened);
      } catch (err) { if (active) { setError(`PDF 无法载入：${errorMessage(err)}`); setProgress(''); } }
    }
    void load();
    return () => { active = false; void task?.destroy(); };
  }, [id, info]);
  const navigate = useCallback((next: number, anchor: ReaderLocation | null = null) => {
    if (!Number.isInteger(next) || next < 1 || next > (pdf?.numPages ?? info?.page_count ?? 0)) return;
    setPage(next); setTarget(anchor); setSelected(null); setEntryOffset(0); setDraft(null); setText(null); setShowText(false);
    const url = new URL(window.location.href); url.searchParams.set('page', String(next));
    if (anchor?.chunk_id) url.searchParams.set('chunk_id', anchor.chunk_id); else url.searchParams.delete('chunk_id');
    // Preserve deep links without retriggering Next's search-param initialization effect.
    window.history.replaceState(null, '', url);
  }, [pdf, info]);
  useEffect(() => {
    if (!pdf) return;
    let active = true;
    if (chunk) api<{anchor: ReaderLocation | null}>(`${base}/location/${encodeURIComponent(chunk)}`)
      .then(value => { if (active && value.anchor) { setPage(value.anchor.page_number); setTarget(value.anchor); } })
      .catch(err => { if (active) setError(errorMessage(err)); });
    else { const value = Number(initialPage); if (Number.isInteger(value) && value >= 1 && value <= pdf.numPages) queueMicrotask(() => { if (active) setPage(value); }); }
    return () => { active = false; };
  }, [pdf, base, chunk, initialPage]);
  useEffect(() => {
    const controller = new AbortController();
    api<{items: ReadingEntry[]; has_more: boolean}>(`${base}/entries?page=${page}&offset=${entryOffset}`, {signal: controller.signal})
      .then(value => { setEntries(value.items); setEntryMore(value.has_more); }).catch(err => { if (!controller.signal.aborted) setError(errorMessage(err)); });
    return () => controller.abort();
  }, [base, page, entryOffset, revision]);
  useEffect(() => {
    if (!showText) return;
    const controller = new AbortController();
    api<{section_id: string; text: string}>(`${base}/pages/${page}`, {signal: controller.signal}).then(setText)
      .catch(err => { if (!controller.signal.aborted) setError(errorMessage(err)); });
    return () => controller.abort();
  }, [base, page, showText]);
  async function find(value: string, offset = 0) {
    if (!value.trim()) return;
    setSearchBusy(true); setError('');
    try { setResults(await api(`${base}/search?q=${encodeURIComponent(value.trim())}&offset=${offset}`)); setQuery(value); setSearchOffset(offset); }
    catch (err) { setError(errorMessage(err)); } finally { setSearchBusy(false); }
  }
  async function save(value: Draft) {
    setBusy(true); setError('');
    try {
      if (value.entry) await api(`/reader/entries/${value.entry.id}`, {method: 'PATCH', body: JSON.stringify({version: value.entry.version, content: value.content})});
      else await api(`${base}/entries`, {method: 'POST', body: JSON.stringify({kind: value.kind, anchor: value.anchor, content: value.content})});
      setDraft(null); setSelected(null); window.getSelection()?.removeAllRanges(); setNotice('已保存，仅你可见。'); setRevision(n => n + 1);
    } catch (err) { setError(errorMessage(err)); } finally { setBusy(false); }
  }
  async function remove(entry: ReadingEntry) {
    setBusy(true); setError('');
    try { await api(`/reader/entries/${entry.id}?version=${entry.version}`, {method: 'DELETE'}); setRevision(n => n + 1); setNotice('已删除。'); }
    catch (err) { setError(errorMessage(err)); } finally { setBusy(false); }
  }
  async function goOutline(item: Outline) {
    try {
      const dest = typeof item.dest === 'string' ? await pdf?.getDestination(item.dest) : item.dest;
      if (!dest?.length || !pdf) { setNotice('这条目录没有可用的页码。'); return; }
      const ref = dest[0];
      const index = typeof ref === 'number' ? ref : await pdf.getPageIndex(ref as {num: number; gen: number});
      navigate(index + 1);
    } catch { setNotice('无法定位该目录项，请使用页码。'); }
  }
  function selectExtracted(e: React.SyntheticEvent<HTMLPreElement>) {
    const selection = window.getSelection();
    if (!selection || !text || !info || selection.isCollapsed || !selection.rangeCount) return;
    const range = selection.getRangeAt(0), root = e.currentTarget;
    if (!root.contains(range.startContainer) || !root.contains(range.endContainer)) return;
    const prefix = document.createRange(); prefix.selectNodeContents(root); prefix.setEnd(range.startContainer, range.startOffset);
    const quote = range.toString(), start = prefix.toString().length;
    if (!quote.trim() || quote.length > 5000) { setSelected(null); return; }
    const anchor = emptyLocation(id, page, info.file_hash); anchor.quote = quote; anchor.location.section_id = text.section_id;
    anchor.text_range = {start, end: start + quote.length, source: 'section_text', unit: 'utf16'}; setSelected(anchor);
  }
  function searchSubmit(e: FormEvent<HTMLFormElement>) { e.preventDefault(); void find(String(new FormData(e.currentTarget).get('q') ?? '')); }
  return <main className="mx-auto max-w-[1800px] px-4 py-6">
    <Link href={`/documents/${id}`} className="text-sm text-primary">← 资料详情</Link>
    <h1 className="my-4 text-xl font-semibold">{info?.document.title ?? '在线阅读'}</h1>
    {error && <p role="alert" className="error mb-3">{error} <button className="underline" onClick={() => window.location.reload()}>重新加载</button></p>}
    {notice && <p role="status" className="mb-3 text-sm">{notice}</p>}
    {info && info.document.file_type !== 'pdf' ? <p>此格式暂不支持分页阅读。<Link href={`/documents/${id}`} className="text-primary">返回资料详情查看文本预览</Link></p> : <>
    <div className="mb-4 flex flex-wrap items-center gap-3 rounded-xl border border-border bg-white p-3" aria-label="阅读控制">
      <Button variant="outline" disabled={!pdf || page <= 1} onClick={() => navigate(page - 1)}>上一页</Button>
      <form className="flex items-center gap-2" onSubmit={e => { e.preventDefault(); navigate(Number(new FormData(e.currentTarget).get('page'))); }}>
        <input key={page} name="page" aria-label="跳转页码" type="number" min={1} max={pdf?.numPages ?? 1} defaultValue={page} className="w-20 rounded border border-border p-2" />
        <span>/ {pdf?.numPages ?? '…'}</span><Button variant="outline" disabled={!pdf}>跳页</Button>
      </form>
      <Button variant="outline" disabled={!pdf || page >= pdf.numPages} onClick={() => navigate(page + 1)}>下一页</Button>
      <label className="ml-auto text-sm">缩放 <select aria-label="缩放" value={scale} onChange={e => {setScale(Number(e.target.value)); setSelected(null);}}>{[0.5,0.75,1,1.25,1.5,2,3].map(n => <option key={n} value={n}>{n * 100}%</option>)}</select></label>
    </div>
    <div className="reader-layout">
      <aside className="reader-side panel p-4" aria-label="页码与目录">
        <h2 className="font-semibold">文档内搜索</h2><form onSubmit={searchSubmit} className="my-3 space-y-2"><input name="q" required maxLength={100} placeholder="输入关键词" aria-label="文档内关键词" className="w-full rounded border border-border p-2 text-sm" /><Button disabled={searchBusy || !info} variant="outline">查找</Button></form>
        {results && <div className="mb-5 space-y-3 text-sm"><p>“{query}” · 每页首处命中</p>{!results.items.length && <p>未找到匹配文字。</p>}{results.items.map(hit => <button key={hit.page_number} className="block w-full rounded border border-border p-2 text-left hover:bg-muted" onClick={() => navigate(hit.page_number, hit.anchor)}><strong>第 {hit.page_number} 页</strong><p className="mt-1 line-clamp-3">{hit.snippet}</p></button>)}<div className="flex gap-2"><button disabled={searchBusy || searchOffset === 0} onClick={() => void find(query, searchOffset - 30)}>上一组</button><button disabled={searchBusy || !results.has_more} onClick={() => void find(query, searchOffset + 30)}>下一组</button></div></div>}
        <h2 className="font-semibold">Pages</h2><div className="my-3 grid grid-cols-5 gap-1">{pageWindow(page, pdf?.numPages ?? 0).map(n => <button key={n} aria-current={n === page ? 'page' : undefined} onClick={() => navigate(n)} className={`rounded p-2 text-xs ${n === page ? 'bg-primary text-white' : 'bg-muted'}`}>{n}</button>)}</div>
        <div className="mb-5 flex justify-between text-xs"><button disabled={page <= 25} onClick={() => navigate(Math.max(1, page - 25))}>前 25 页</button><button disabled={!pdf || pageWindow(page, pdf.numPages).at(-1) === pdf.numPages} onClick={() => navigate(Math.min(pdf!.numPages, page + 25))}>后 25 页</button></div>
        <h2 className="font-semibold">目录</h2>{!outline.length && <p className="my-3 text-xs text-muted-foreground">此 PDF 没有内嵌目录，可使用页码导航。</p>}
        {outline.slice(outlineOffset, outlineOffset + 50).map((item, i) => <button key={outlineOffset + i} className="my-2 block w-full break-words text-left text-sm hover:text-primary" style={{paddingLeft: Math.min(item.depth, 4) * 8}} onClick={() => void goOutline(item)}>{item.title}</button>)}
        {outline.length > 50 && <div className="flex gap-2 text-xs"><button disabled={!outlineOffset} onClick={() => setOutlineOffset(n => n - 50)}>上一组目录</button><button disabled={outlineOffset + 50 >= outline.length} onClick={() => setOutlineOffset(n => n + 50)}>下一组目录</button></div>}
      </aside>
      <section className="min-w-0" aria-label="文档阅读区">
        {target?.page_number === page && <div className="mb-3 rounded-lg bg-orange-50 p-3 text-sm"><strong>定位原文 · 第 {page} 页</strong><p className="mt-2 max-h-28 overflow-auto whitespace-pre-wrap">{target.quote}</p><p className="mt-2 text-xs">能匹配页面文字时会高亮；扫描页可展开提取文本核对。</p></div>}
        <div className="reader-center rounded-lg border border-border bg-slate-200">{progress && <p className="p-5" role="status">{progress}</p>}{pdf && info && <PdfPage key={`${page}:${scale}`} pdf={pdf} page={page} scale={scale} id={id} hash={info.file_hash} entries={entries} target={target} onSelect={setSelected} />}</div>
        <Button className="mt-3" variant="outline" onClick={() => setShowText(!showText)}>{showText ? '收起' : '展开'}本页提取文本</Button>
        {showText && <div className="panel mt-3 p-4"><p className="mb-3 text-xs text-muted-foreground">扫描件使用 OCR 文本，可能存在识别误差。选择文字可添加私人笔记。</p>{text ? <pre tabIndex={0} onPointerUp={selectExtracted} onKeyUp={selectExtracted} className="max-h-80 overflow-auto whitespace-pre-wrap break-words font-sans text-sm leading-7"><ExtractedText text={text.text.slice(0, 100000) || '本页没有提取到文字。'} target={target?.page_number === page ? target : null} /></pre> : <p>正在读取…</p>}{text && text.text.length > 100000 && <p className="text-xs">本页文本过长，当前展示前 100,000 字符。</p>}</div>}
      </section>
      <aside className="reader-notes reader-side space-y-4" aria-label="私人笔记与 AI 助手">
        <div id="reader-ai"><ReadingAssistant documentId={id} page={page} pageCount={info?.page_count ?? 1} launch={aiLaunch} /></div>
        <section className="panel p-4"><h2 className="font-semibold">我的标注与笔记 · 第 {page} 页</h2><p className="mt-2 text-xs text-muted-foreground">只有你可以查看、修改。</p><Button variant="outline" className="mt-3" disabled={!info || busy} onClick={() => setDraft({kind: 'NOTE', anchor: emptyLocation(id, page, info!.file_hash), content: ''})}>添加本页笔记</Button>
          {draft && <form className="mt-4 space-y-3" onSubmit={e => {e.preventDefault(); void save(draft);}}><p className="text-sm">{draft.kind === 'ANNOTATION' ? '添加标注' : '编辑笔记'}</p>{draft.anchor.quote && <blockquote className="max-h-20 overflow-auto text-xs text-muted-foreground">{draft.anchor.quote}</blockquote>}<textarea aria-label="私人笔记内容" autoFocus required maxLength={10000} value={draft.content} onChange={e => setDraft({...draft, content: e.target.value})} rows={5} className="w-full rounded border border-border p-2 text-sm" /><div className="flex gap-2"><Button disabled={busy}>保存</Button><Button type="button" variant="outline" disabled={busy} onClick={() => setDraft(null)}>取消</Button></div></form>}
          <div className="mt-4 space-y-3">{entries.filter(e => e.anchor.page_number === page).map(entry => <article key={entry.id} className="rounded-lg border border-border p-3 text-sm"><button className="text-primary" onClick={() => setTarget(entry.anchor)}>{entry.kind === 'HIGHLIGHT' ? '高亮' : entry.kind === 'ANNOTATION' ? '标注' : '笔记'} · 定位</button><blockquote className="my-2 max-h-28 overflow-auto whitespace-pre-wrap text-xs text-muted-foreground">{entry.anchor.quote}</blockquote><p className="max-h-48 overflow-auto whitespace-pre-wrap break-words">{entry.content}</p><div className="mt-2 flex gap-3 text-xs"><button disabled={busy} onClick={() => setDraft({kind: entry.kind, anchor: entry.anchor, content: entry.content, entry})}>编辑</button><button disabled={busy} onClick={() => void remove(entry)}>删除</button></div></article>)}</div>
          <div className="mt-3 flex gap-3 text-xs"><button disabled={!entryOffset} onClick={() => setEntryOffset(n => n - 50)}>上一组</button><button disabled={!entryMore} onClick={() => setEntryOffset(n => n + 50)}>下一组</button><button onClick={() => setRevision(n => n + 1)}>刷新</button></div>
        </section>
      </aside>
    </div>
    {selected && <div role="toolbar" aria-label="选中文字操作" className="fixed bottom-5 left-1/2 z-50 flex w-[min(95vw,800px)] -translate-x-1/2 flex-wrap justify-center gap-2 rounded-2xl border border-border bg-white p-3 shadow-xl" onPointerDown={e => e.preventDefault()}>
      <Button variant="outline" onClick={() => {void navigator.clipboard.writeText(selected.quote).then(() => setNotice('已复制选中文字。')).catch(() => setNotice('复制失败，请使用系统复制快捷键。'));}}>复制</Button>
      <Button disabled={busy} variant="outline" onClick={() => void save({kind: 'HIGHLIGHT', anchor: selected, content: ''})}>高亮</Button>
      <Button variant="outline" onClick={() => {setDraft({kind: 'ANNOTATION', anchor: selected, content: ''}); setSelected(null);}}>标注</Button>
      <Button variant="outline" onClick={() => {setDraft({kind: 'NOTE', anchor: selected, content: ''}); setSelected(null);}}>笔记</Button>
      {([{label: 'AI解释', operation: 'explain'}, {label: '询问AI', operation: 'chat'}, {label: '总结', operation: 'summarize'}, {label: '翻译', operation: 'translate'}] as const).map(item => <Button key={item.label} variant="outline" onClick={() => {setAiLaunch({anchor: selected, operation: item.operation, nonce: Date.now()}); setSelected(null); requestAnimationFrame(() => document.getElementById('reader-ai')?.scrollIntoView({block: 'nearest'}));}}>{item.label}</Button>)}
      <Button asChild variant="outline"><Link href={relatedURL(selected.quote)} target="_blank" rel="noopener noreferrer">查找相关资料</Link></Button>
      <button aria-label="关闭选中工具栏" onClick={() => setSelected(null)}>×</button>
    </div>}
    </>}
  </main>;
}
export function ReaderClient({id}: {id: string}) {
  const {user, loading, error} = useAuth();
  const params = useSearchParams();
  if (!user && !loading && !error) return <div className="mx-auto my-20 max-w-md space-y-5 text-center"><h1 className="page-title">登录后继续阅读</h1><Button asChild><Link href={`/login?next=${encodeURIComponent(`/documents/${id}/read?${params.toString()}`)}`}>前往登录</Link></Button></div>;
  return <RequireAuth permission="document.view"><Reader key={`${id}:${user?.id}`} id={id} /></RequireAuth>;
}
