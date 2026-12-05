"use client";
import Link from 'next/link';
import { useEffect, useState } from 'react';
import { RequireAuth } from '@/components/require-auth';
import { Button } from '@/components/ui/button';
import { api, errorMessage } from '@/lib/api';

type Job = {id?: string; document_id: string; title?: string; status: string; stage?: string; attempt?: number; attempts?: number; error_code: string | null};
function Jobs() {
  const [kind, setKind] = useState('processing-jobs'), [offset, setOffset] = useState(0), [revision, setRevision] = useState(0), [busy, setBusy] = useState(false);
  const [data, setData] = useState<{items: Job[]; has_more: boolean} | null>(null), [error, setError] = useState('');
  useEffect(() => {const task = new AbortController(); api<{items: Job[]; has_more: boolean}>(`/admin/${kind}?offset=${offset}&limit=20`, {signal: task.signal}).then(setData).catch(err => {if (!task.signal.aborted) setError(errorMessage(err));}); return () => task.abort();}, [kind, offset, revision]);
  async function retry(job: Job) {setBusy(true); setError(''); try {await api(kind === 'embeddings' ? `/admin/embeddings/${job.document_id}/retry` : `/documents/${job.document_id}/retry`, {method: 'POST'}); setRevision(n => n+1);} catch (err) {setError(errorMessage(err));} finally {setBusy(false);}}
  return <div className="space-y-5"><h1 className="page-title">资料处理任务</h1><div className="flex gap-3"><select aria-label="任务类型" value={kind} onChange={e => {setKind(e.target.value); setOffset(0); setData(null);}}><option value="processing-jobs">解析 / OCR / Chunk</option><option value="embeddings">Embedding 索引</option></select><Button variant="outline" onClick={() => setRevision(n => n+1)}>刷新</Button></div>{error && <p className="error" role="alert">{error}</p>}
    {data?.items.map(job => <article key={job.id ?? job.document_id} className="panel space-y-2 p-4"><Link className="break-all text-primary underline" href={`/documents/${job.document_id}?manage=1`}>{job.title ?? job.document_id}</Link><p>{job.status} · {job.stage ?? 'EMBEDDING'} · 尝试 {job.attempt ?? job.attempts}</p>{job.error_code && <p className="error">{job.error_code}</p>}{job.status === 'FAILED' && <Button variant="outline" disabled={busy} onClick={() => void retry(job)}>重试</Button>}</article>)}{data && !data.items.length && <p>暂无任务。</p>}<div className="flex gap-2"><Button variant="outline" disabled={!offset} onClick={() => setOffset(n => n-20)}>上一页</Button><Button variant="outline" disabled={!data?.has_more} onClick={() => setOffset(n => n+20)}>下一页</Button></div></div>;
}
export default function Page() {return <RequireAuth permission="document.approve"><Jobs /></RequireAuth>;}
