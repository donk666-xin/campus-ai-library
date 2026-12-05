"use client";
import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import Link from 'next/link';
import { api, errorMessage } from '@/lib/api';
import type { AIConfig } from '@/lib/ai';
import { relatedURL, streamReading, type Conversation, type ReadingLaunch, type ReadingOperation, type ReadingScope, type ReadingTurn } from '@/lib/ai-reading';
import { Button } from '@/components/ui/button';
import { Citations } from '@/components/citations';

const labels = {chat: '询问 AI', explain: '解释', summarize: '总结', translate: '翻译'};
const statusLabels = {QUEUED: '等待发送', RUNNING: '生成中', COMPLETE: '已完成', STOPPED: '已停止', FAILED: '失败'};

export function ReadingAssistant({documentId, page, pageCount, launch}: {documentId?: string; page: number; pageCount: number; launch: ReadingLaunch | null}) {
  const [configs, setConfigs] = useState<AIConfig[]>([]), [loaded, setLoaded] = useState(false);
  const [chosen, setChosen] = useState(''), [conversations, setConversations] = useState<Conversation[]>([]);
  const [conversation, setConversation] = useState(''), [turns, setTurns] = useState<ReadingTurn[]>([]);
  const [conversationOffset, setConversationOffset] = useState(0), [conversationMore, setConversationMore] = useState(false);
  const [conversationsLoaded, setConversationsLoaded] = useState(false);
  const [historyOffset, setHistoryOffset] = useState(0), [historyMore, setHistoryMore] = useState(false), [historyLoading, setHistoryLoading] = useState(false);
  const [scope, setScope] = useState<ReadingScope>(documentId ? 'page' : 'library'), [operation, setOperation] = useState<ReadingOperation>('chat');
  const [question, setQuestion] = useState(''), [language, setLanguage] = useState('简体中文');
  const [sectionStart, setSectionStart] = useState(''), [sectionEnd, setSectionEnd] = useState('');
  const [error, setError] = useState(''), [busy, setBusy] = useState(false), [answer, setAnswer] = useState('');
  const controller = useRef<AbortController | null>(null), activeTurn = useRef<string | null>(null);
  const mounted = useRef(true);
  const historyVersion = useRef(0);
  const selection = launch?.anchor.page_number === page ? launch.anchor : null;
  const latest = historyOffset === 0 ? turns.at(-1) : undefined;
  const remoteActive = latest && ['QUEUED', 'RUNNING'].includes(latest.status);
  const blocked = busy || Boolean(remoteActive);
  const base = documentId ? `/documents/${documentId}/ai/conversations` : '/research/conversations';

  useEffect(() => {
    mounted.current = true;
    const task = new AbortController();
    api<{items: AIConfig[]}>('/ai/configurations', {signal: task.signal}).then(value => {
      const items = value.items.filter(c => c.enabled); setConfigs(items); setChosen(items.find(c => c.is_default)?.id ?? items[0]?.id ?? ''); setLoaded(true);
    }).catch(err => { if (!task.signal.aborted) {setError(errorMessage(err)); setLoaded(true);} });
    return () => { mounted.current = false; task.abort(); controller.current?.abort(); };
  }, []);
  useEffect(() => {
    const task = new AbortController();
    api<{items: Conversation[]; has_more: boolean}>(`${base}?offset=${conversationOffset}`, {signal: task.signal}).then(value => {
      setConversations(value.items); setConversationMore(value.has_more); setConversation(value.items[0]?.id ?? ''); setHistoryOffset(0); setConversationsLoaded(true);
    }).catch(err => { if (!task.signal.aborted) setError(errorMessage(err)); });
    return () => task.abort();
  }, [base, conversationOffset]);
  useEffect(() => {
    if (!launch) return;
    queueMicrotask(() => {setScope('selection'); setOperation(launch.operation); setQuestion('');});
  }, [launch]);
  const loadHistory = useCallback(async (id: string, offset = 0, signal?: AbortSignal) => {
    const version = ++historyVersion.current;
    const value = await api<{items: ReadingTurn[]; has_more: boolean}>(`/ai/conversations/${id}/turns?offset=${offset}`, {signal});
    if (mounted.current && !signal?.aborted && version === historyVersion.current) {setTurns(value.items); setHistoryMore(value.has_more);}
  }, []);
  useEffect(() => {
    const task = new AbortController();
    queueMicrotask(() => { if (!task.signal.aborted) {setTurns([]); setHistoryLoading(Boolean(conversation));} });
    if (conversation) void loadHistory(conversation, historyOffset, task.signal)
      .catch(err => { if (!task.signal.aborted) setError(errorMessage(err)); })
      .finally(() => { if (!task.signal.aborted) setHistoryLoading(false); });
    return () => task.abort();
  }, [conversation, historyOffset, loadHistory]);

  async function send(mode: 'new' | 'retry' | 'regenerate' = 'new') {
    if (!chosen || blocked || historyLoading || !conversationsLoaded) return;
    const task = new AbortController(); controller.current = task; setBusy(true); setError(''); setAnswer('');
    let id = conversation;
    try {
      if (!id) {
        const created = await api<Conversation>(base, {method: 'POST', signal: task.signal});
        id = created.id; setConversations(previous => [created, ...previous]); setConversation(id);
      }
      const turn = await api<ReadingTurn>(`/ai/conversations/${id}/turns`, {method: 'POST', signal: task.signal, body: JSON.stringify({
        config_id: chosen, operation, scope, page_number: page, question, language, mode,
        ...(mode !== 'new' ? {source_turn_id: latest?.id} : {}),
        ...(scope === 'selection' && selection ? {selection} : {}),
        ...(scope === 'section' ? {section_start: Number(sectionStart) || page, section_end: Number(sectionEnd) || page} : {}),
      })});
      activeTurn.current = turn.id;
      await streamReading(turn.id, task.signal, text => setAnswer(previous => previous + text));
    } catch (err) { if (!task.signal.aborted && mounted.current) setError(errorMessage(err)); }
    finally {
      if (id && mounted.current) {
        try { await loadHistory(id); } catch (err) {setError(errorMessage(err));}
      }
      activeTurn.current = null; controller.current = null;
      if (mounted.current) {setBusy(false); setAnswer(''); setHistoryOffset(0);}
    }
  }
  async function stop() {
    const id = activeTurn.current ?? latest?.id;
    if (!id) {controller.current?.abort(); return;}
    try {
      await api(`/ai/reading/turns/${id}/stop`, {method: 'POST'});
      // The server closes the upstream stream and saves the partial answer before its done event.
      if (!busy && conversation) await loadHistory(conversation);
    } catch (err) {setError(errorMessage(err));}
  }
  function submit(e: FormEvent) {e.preventDefault(); void send();}
  return <section className="panel space-y-3 p-4" aria-label="AI 阅读助手">
    <h2 className="font-semibold">{documentId ? 'AI 阅读助手' : 'AI Research · 依据资料库回答'}</h2>
    <p className="text-xs text-muted-foreground">对话仅你可见。整库研究只使用已发布且当前可见的资料；回答将在引用检查完成后显示。</p>
    {error && <p role="alert" className="error text-sm">{error}</p>}
    <div className="flex gap-2"><select aria-label="历史对话" className="min-w-0 flex-1 text-sm" value={conversation} disabled={busy} onChange={e => {setConversation(e.target.value); setHistoryOffset(0);}}><option value="">新对话</option>{conversations.map(c => <option key={c.id} value={c.id}>{new Date(c.created_at).toLocaleString()}</option>)}</select><Button type="button" variant="outline" disabled={busy} onClick={() => {setConversation(''); setTurns([]); setHistoryOffset(0);}}>新建</Button></div>
    <div className="flex gap-3 text-xs"><button disabled={busy || !conversationOffset} onClick={() => setConversationOffset(n => n - 20)}>较新对话</button><button disabled={busy || !conversationMore} onClick={() => setConversationOffset(n => n + 20)}>更早对话</button></div>
    {historyLoading ? <p className="text-sm">正在读取历史…</p> : <div className="max-h-96 space-y-3 overflow-auto" aria-label="我的 AI 对话历史">{turns.map(turn => <article key={turn.id} className="rounded-lg border border-border p-3 text-sm"><p className="text-xs text-muted-foreground">{labels[turn.operation]} · {turn.model} · {statusLabels[turn.status]}{turn.source_turn_id ? ' · 再次生成' : ''}</p><p className="my-2 whitespace-pre-wrap break-words font-medium">{turn.question || labels[turn.operation]}</p><p className="whitespace-pre-wrap break-words leading-6">{turn.answer || '暂无回答'}</p>{turn.context.citations && <Citations items={turn.context.citations} />}{turn.error_code && <p className="error">{turn.error_code}</p>}<p className="mt-2 text-xs text-muted-foreground">参考页：{turn.context.pages.join('、')} · 输入估算 {turn.context.estimated_input_tokens} / 总预算 {turn.context.token_budget}{(turn.context.truncated || turn.context.partial_document) ? ' · 使用有限片段' : ''}</p></article>)}</div>}
    {conversation && <div className="flex gap-3 text-xs"><button disabled={busy || !historyMore} onClick={() => setHistoryOffset(n => n + 20)}>更早消息</button><button disabled={busy || !historyOffset} onClick={() => setHistoryOffset(n => n - 20)}>较新消息</button><button disabled={busy || historyLoading} onClick={() => void loadHistory(conversation, historyOffset).catch(err => setError(errorMessage(err)))}>刷新</button></div>}
    {!loaded ? <p className="text-sm">正在检查个人 AI 配置…</p> : !configs.length ? <p className="text-sm">请先<Link className="text-primary underline" href="/me/ai">配置自己的 API Key 和模型</Link>。阅读、搜索和下载仍可正常使用。</p> : <form className="space-y-3" onSubmit={submit}>
      <label className="block text-sm">模型<select className="mt-1 w-full" disabled={blocked} value={chosen} onChange={e => setChosen(e.target.value)}>{configs.map(c => <option key={c.id} value={c.id}>{c.provider} · {c.model}{c.is_default ? '（默认）' : ''}</option>)}</select></label>
      <label className="block text-sm">上下文<select className="mt-1 w-full" disabled={blocked} value={scope} onChange={e => {setScope(e.target.value as ReadingScope); if (e.target.value === "library") setOperation("chat");}}>{documentId && <><option value="selection">选中文字</option><option value="page">当前页 · 第 {page} 页</option><option value="section">当前章节（指定起止页）</option><option value="document">当前资料（有限片段）</option></>}<option value="library">整个资料库 · AI Research</option></select></label>
      {scope === 'selection' && <blockquote className="max-h-28 overflow-auto whitespace-pre-wrap break-words bg-muted p-2 text-xs">{selection?.quote || '请在当前页选择文字，再点击选区工具栏中的 AI 操作。'}</blockquote>}
      {scope === 'section' && <div className="space-y-2 text-xs"><p>PDF 按页提取，请根据目录指定章节范围，默认当前页。</p><label>起始页 <input aria-label="章节起始页" className="w-16" type="number" min={1} max={page} placeholder={String(page)} value={sectionStart} onChange={e => setSectionStart(e.target.value)} /></label><label> 结束页 <input aria-label="章节结束页" className="w-16" type="number" min={page} max={pageCount} placeholder={String(page)} value={sectionEnd} onChange={e => setSectionEnd(e.target.value)} /></label></div>}
      <label className="block text-sm">操作<select className="mt-1 w-full" value={operation} disabled={blocked || scope === "library"} onChange={e => setOperation(e.target.value as ReadingOperation)}>{Object.entries(labels).map(([key, value]) => <option key={key} value={key}>{value}</option>)}</select></label>
      {operation === 'translate' && <label className="block text-sm">目标语言<input required className="mt-1 w-full rounded border border-border p-2" value={language} maxLength={40} onChange={e => setLanguage(e.target.value)} /></label>}
      <textarea aria-label="阅读问题" placeholder={operation === 'chat' ? '针对资料提出问题…' : '补充要求（可选）'} className="w-full rounded border border-border p-2 text-sm" rows={3} maxLength={1000} required={operation === 'chat'} value={question} disabled={blocked} onChange={e => setQuestion(e.target.value)} />
      <p className="text-xs leading-5 text-muted-foreground">发送后，预算内的资料片段与最近对话会交给所选服务商，使用你的额度。长资料会截断或取样，回答可能不完整，请核对原文。</p>
      <div className="flex flex-wrap gap-2"><Button disabled={blocked || historyLoading || !conversationsLoaded || historyOffset > 0 || (scope === 'selection' && !selection)}>发送</Button>{blocked && <Button type="button" variant="outline" onClick={() => void stop()}>停止</Button>}{latest && ['FAILED', 'STOPPED'].includes(latest.status) && <Button type="button" variant="outline" disabled={blocked} onClick={() => void send('retry')}>重试</Button>}{latest?.status === 'COMPLETE' && <Button type="button" variant="outline" disabled={blocked} onClick={() => void send('regenerate')}>重新生成</Button>}<Link href="/me/ai" className="self-center text-xs text-primary">AI 设置 / 添加模型</Link></div>
    </form>}
    {selection && <Link href={relatedURL(selection.quote)} target="_blank" rel="noopener noreferrer" className="block text-xs text-primary">查找相关资料（普通搜索）</Link>}
    {busy && <div role="status" className="max-h-96 overflow-auto whitespace-pre-wrap break-words border-t border-border pt-3 text-sm leading-7">{answer || '正在生成…'}</div>}
  </section>;
}
