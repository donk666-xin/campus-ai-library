"use client";
import { useEffect, useState } from 'react';
import { api, errorMessage } from '@/lib/api';
import type { AIProvider } from '@/lib/ai';
import { RequireAuth } from '@/components/require-auth';
import { Button } from '@/components/ui/button';
function Policy() {
  const [items, setItems] = useState<AIProvider[]>([]);
  const [error, setError] = useState(''), [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {let active = true; api<{items: AIProvider[]}>('/ai/providers').then(value => {if(active)setItems(value.items);}).catch(err => {if(active)setError(errorMessage(err));}); return () => {active = false;};}, []);
  async function save() {setBusy(true); setError(''); try {await api('/ai/providers', {method: 'PUT', body: JSON.stringify({allowed: items.filter(p => p.allowed).map(p => p.provider)})}); setNotice('允许列表已保存，后续 AI 请求立即按新策略校验。');} catch(err) {setError(errorMessage(err));} finally {setBusy(false);}}
  return <section className="panel space-y-5 p-6"><h1 className="page-title">允许的 AI Providers</h1><p className="text-sm leading-7">OWNER 只控制允许使用的服务商。学生必须使用自己的 Key；管理后台不提供查看学生凭证的入口。</p>{error && <p className="error" role="alert">{error}</p>}{notice && <p role="status">{notice}</p>}{items.map(item => <label key={item.provider} className="flex gap-3"><input type="checkbox" checked={item.allowed} disabled={busy} onChange={e => setItems(items.map(p => p.provider === item.provider ? {...p, allowed: e.target.checked} : p))} />{item.provider}</label>)}<Button disabled={busy || !items.length} onClick={() => void save()}>保存允许列表</Button><p className="text-xs text-muted-foreground">禁用不会删除学生已保存的配置，但会阻止新请求。已发出的请求可能继续至结束或超时。</p></section>;
}
export default function AIAdminPage() {return <RequireAuth permission="system.manage"><Policy /></RequireAuth>;}
