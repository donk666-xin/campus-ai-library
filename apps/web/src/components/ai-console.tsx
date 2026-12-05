"use client";
import Link from 'next/link';
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { api, errorMessage } from '@/lib/api';
import { streamChat, type AIConfig, type AIRequest } from '@/lib/ai';
import { Button } from '@/components/ui/button';

export type AILaunch = {text: string; operation: AIRequest['operation']; nonce: number};
export function AIConsole({launch}: {launch?: AILaunch | null}) {
  const [configs, setConfigs] = useState<AIConfig[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [chosen, setChosen] = useState('');
  const [operation, setOperation] = useState<AIRequest['operation']>(launch?.operation ?? 'chat');
  const [text, setText] = useState(launch?.text ?? '');
  const [language, setLanguage] = useState('简体中文');
  const [answer, setAnswer] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const controller = useRef<AbortController | null>(null);
  useEffect(() => {
    let active = true;
    api<{items: AIConfig[]}>('/ai/configurations').then(value => {
      if (!active) return;
      const enabled = value.items.filter(c => c.enabled); setConfigs(enabled);
      setChosen(enabled.find(c => c.is_default)?.id ?? enabled[0]?.id ?? '');
    }).catch(err => {if (active) setError(errorMessage(err));}).finally(() => {if (active) setLoaded(true);});
    return () => { active = false; controller.current?.abort(); };
  }, []);
  async function send(e: FormEvent) {
    e.preventDefault(); if (!chosen || !text.trim()) return;
    const task = new AbortController(); controller.current = task; setBusy(true); setError(''); setAnswer('');
    const request: AIRequest = {config_id: chosen, operation, language, ...(operation === 'chat' ? {messages: [{role: 'user', content: text}]} : {text})};
    try { await streamChat(request, task.signal, value => setAnswer(previous => previous + value)); }
    catch (err) { if (!task.signal.aborted) setError(errorMessage(err)); }
    finally { if (controller.current === task) {controller.current = null; setBusy(false);} }
  }
  return <section className="panel space-y-3 p-4"><h2 className="font-semibold">AI Assistant · BYOK</h2>
    {error && <p role="alert" className="error text-sm">{error}</p>}
    {!loaded ? <p className="text-sm">正在检查个人 AI 配置…</p> : !configs.length ? <p className="text-sm">请先<Link className="text-primary underline" href="/me/ai">配置自己的 API Key</Link>。阅读、搜索和下载仍可正常使用。</p> : <form className="space-y-3" onSubmit={send}>
      <label className="block text-sm">使用配置<select className="mt-1 w-full" disabled={busy} value={chosen} onChange={e => setChosen(e.target.value)}>{configs.map(c => <option key={c.id} value={c.id}>{c.provider} · {c.model}{c.is_default ? '（默认）' : ''}</option>)}</select></label>
      <label className="block text-sm">操作<select className="mt-1 w-full" value={operation} disabled={busy} onChange={e => setOperation(e.target.value as AIRequest['operation'])}><option value="chat">询问 AI</option><option value="explain">解释</option><option value="summarize">概括</option><option value="translate">翻译</option></select></label>
      {operation === 'translate' && <label className="block text-sm">目标语言<input className="mt-1 w-full rounded border border-border p-2" value={language} maxLength={40} onChange={e => setLanguage(e.target.value)} /></label>}
      <textarea aria-label="发送给 AI 的内容" placeholder="输入问题，或选择文档文字后询问…" className="w-full rounded border border-border p-2 text-sm" rows={5} maxLength={20000} required value={text} disabled={busy} onChange={e => setText(e.target.value)} />
      <p className="text-xs leading-5 text-muted-foreground">点击发送后，以上文字会发给你选定的服务商，使用你自己的额度。本阶段不会自动发送整份资料。</p>
      <div className="flex gap-2"><Button disabled={busy}>发送</Button>{busy && <Button type="button" variant="outline" onClick={() => controller.current?.abort()}>停止</Button>}<Link href="/me/ai" className="self-center text-xs text-primary">AI 设置</Link></div>
    </form>}
    {answer && <div aria-live="polite" className="max-h-96 overflow-auto whitespace-pre-wrap break-words border-t border-border pt-3 text-sm leading-7">{answer}</div>}
  </section>;
}
