"use client";
import { useRef, useState, type FormEvent } from 'react';
import { api, errorMessage } from '@/lib/api';
import type { Citation } from '@/lib/ai-reading';
import { useAuth } from '@/components/auth-provider';
import { RequireAuth } from '@/components/require-auth';
import { ReadingAssistant } from '@/components/reader/reading-assistant';
import { Citations } from '@/components/citations';
import { Button } from '@/components/ui/button';

function Research() {
  const [query, setQuery] = useState(''), [mode, setMode] = useState('hybrid');
  const [result, setResult] = useState<{items: Citation[]; has_more: boolean; indexed: boolean} | null>(null);
  const [error, setError] = useState(''), [busy, setBusy] = useState(false), [offset, setOffset] = useState(0);
  const lastQuery = useRef({q: '', mode: 'hybrid'});
  async function find(next = 0, q = lastQuery.current.q, kind = lastQuery.current.mode) {
    setBusy(true); setError('');
    try {setResult(await api(`/search/semantic?q=${encodeURIComponent(q)}&mode=${kind}&offset=${next}`)); setOffset(next); lastQuery.current = {q, mode: kind};}
    catch (err) {setError(errorMessage(err));} finally {setBusy(false);}
  }
  function submit(e: FormEvent) {e.preventDefault(); void find(0, query, mode);}
  return <main className="mx-auto max-w-5xl space-y-7 px-5 py-10"><h1 className="page-title">语义搜索与 AI Research</h1>
    <section className="panel space-y-4 p-5"><h2 className="font-semibold">用自然语言找资料</h2><p className="text-sm text-muted-foreground">搜索不需要 AI Key。AI 回答使用下方选定的个人 API 配置。</p>
      <form className="space-y-3" onSubmit={submit}><input aria-label="自然语言搜索" required maxLength={500} value={query} onChange={e => setQuery(e.target.value)} placeholder="帮我找解释 TCP 三次握手比较清楚的资料" className="w-full rounded border border-border p-3" /><div className="flex gap-3"><select aria-label="检索方式" value={mode} onChange={e => setMode(e.target.value)}><option value="hybrid">混合检索</option><option value="semantic">语义检索</option></select><Button disabled={busy}>查找资料</Button></div></form>
      {error && <p role="alert" className="error">{error}</p>}
      {result && <><p className="text-xs text-muted-foreground">{!result.indexed ? '当前可见资料尚无就绪的语义索引。' : '结果来自已索引资料的有限候选集。'} {!result.items.length && '未找到足够相关的资料，请尝试其他说法。'}</p><Citations items={result.items} /><div className="flex gap-3"><Button variant="outline" disabled={busy || !offset} onClick={() => void find(Math.max(0, offset - 24))}>上一组</Button><Button variant="outline" disabled={busy || !result.has_more} onClick={() => void find(offset + 24)}>下一组</Button></div></>}
    </section><ReadingAssistant page={1} pageCount={1} launch={null} /></main>;
}
export default function ResearchPage() {const {user} = useAuth(); return <RequireAuth permission="document.view"><Research key={user?.id} /></RequireAuth>;}
