"use client";
import { useEffect, useState, type FormEvent } from 'react';
import { api, errorMessage } from '@/lib/api';
import type { AIConfig, AIProvider } from '@/lib/ai';
import { useAuth } from '@/components/auth-provider';
import { RequireAuth } from '@/components/require-auth';
import { AIConsole } from '@/components/ai-console';
import { Button } from '@/components/ui/button';

const initial = {provider: 'openai', endpoint: 'https://api.openai.com/v1', model: '', enabled: true, is_default: true};
function Settings() {
  const {user} = useAuth();
  const [items, setItems] = useState<AIConfig[]>([]);
  const [providers, setProviders] = useState<AIProvider[]>([]);
  const [ready, setReady] = useState(false);
  const [loadState, setLoadState] = useState<'loading' | 'ready' | 'error'>('loading');
  const [loadError, setLoadError] = useState('');
  const [revision, setRevision] = useState(0);
  const [editing, setEditing] = useState<string | null>(null);
  const [form, setForm] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [keyVersion, setKeyVersion] = useState(0);
  const canUseAI = Boolean(user?.permissions.includes('ai.use'));
  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 15000);
    Promise.all([api<{items: AIConfig[]}>('/ai/configurations', {signal: controller.signal}), api<{items: AIProvider[]; encryption_ready: boolean}>('/ai/providers', {signal: controller.signal})]).then(([list, policy]) => {
      if (active) {setItems(list.items); setProviders(policy.items); setReady(policy.encryption_ready); setLoadState('ready'); setLoadError('');}
    }).catch(err => {if(active) {setLoadState('error'); setLoadError(controller.signal.aborted ? '加载 AI 设置超时，请检查服务连接后重试。' : errorMessage(err));}}).finally(() => window.clearTimeout(timeout));
    return () => {active = false; controller.abort(); window.clearTimeout(timeout);};
  }, [revision]);
  function reloadSettings() {setLoadState('loading'); setLoadError(''); setRevision(n => n + 1);}
  function reset() {setEditing(null); setForm(initial); setKeyVersion(n => n + 1);}
  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault(); const values = new FormData(e.currentTarget); const key = String(values.get('api_key') ?? '');
    setBusy(true); setError(''); setNotice('');
    try { await api(`/ai/configurations${editing ? `/${editing}` : ''}`, {method: editing ? 'PUT' : 'POST', body: JSON.stringify({...form, ...(key ? {api_key: key} : {})})}); reset(); setNotice('已保存。API Key 无法重新读取；留空可保留原 Key。'); setRevision(n => n + 1); }
    catch(err) {setError(errorMessage(err));} finally {setBusy(false);}
  }
  async function action(item: AIConfig, test: boolean) {
    setBusy(true); setError(''); setNotice('');
    try {await api(`/ai/configurations/${item.id}${test ? '/test' : ''}`, {method: test ? 'POST' : 'DELETE'}); setNotice(test ? '连接测试成功。' : '配置和对应凭证已删除。'); if (!test) {if(editing === item.id)reset(); setRevision(n => n + 1);}}
    catch(err) {setError(errorMessage(err));} finally {setBusy(false);}
  }
  return <div className="mx-auto max-w-5xl space-y-6 px-6 py-10"><h1 className="page-title">我的 AI 设置</h1><p className="text-sm leading-7 text-muted-foreground">平台不提供公共 API Key。使用你自己的服务商和模型，费用由你的服务商账户承担。Key 加密保存，任何配置页面都无法取回完整 Key。</p>
    {error && <p className="error" role="alert">{error}</p>}{notice && <p className="success" role="status">{notice}</p>}
    {loadState === 'loading' && <p className="text-sm" role="status">正在加载 AI 设置…</p>}
    {loadState === 'error' && <div className="panel space-y-3 p-4"><p className="error" role="alert">{loadError}</p><Button type="button" variant="outline" onClick={reloadSettings}>重新加载 AI 设置</Button></div>}
    {loadState === 'ready' && !ready && <div className="panel space-y-3 p-4" role="status"><p className="text-sm">暂时无法填写或保存：站点尚未启用 API Key 安全加密。</p><p className="text-sm text-muted-foreground">{user?.roles.includes('OWNER') ? '请在后端部署环境配置独立的 AI_ENCRYPTION_KEY 并重启后端。这是站点加密密钥，不是服务商 API Key；配置完成后点击下方重新检查。' : '请联系站点 OWNER 启用凭证加密。你不需要提供 API Key 来完成站点配置。'}其他资料功能不受影响。</p><Button type="button" variant="outline" onClick={reloadSettings}>重新检查</Button></div>}
    {!canUseAI && <p className="text-sm" role="status">当前账号没有 AI 使用权限，请联系 OWNER 授权。你仍可以删除自己的已有配置。</p>}
    <div className="grid gap-5 lg:grid-cols-2"><div className="space-y-4">{items.map(item => <article key={item.id} className="panel space-y-3 p-5"><h2 className="font-semibold">{item.provider} · {item.model}</h2><p className="break-all text-xs text-muted-foreground">{item.endpoint}</p><p className="text-sm">Key：已保存 · {item.enabled ? '启用' : '停用'}{item.is_default ? ' · 默认' : ''}{providers.find(p => p.provider === item.provider)?.allowed === false ? ' · 站点已禁用该 Provider' : ''}</p><div className="flex flex-wrap gap-2"><Button disabled={busy || !user?.permissions.includes('ai.use')} variant="outline" onClick={() => {setEditing(item.id); setForm({provider: item.provider, endpoint: item.endpoint, model: item.model, enabled: item.enabled, is_default: item.is_default}); setKeyVersion(n => n + 1);}}>编辑</Button><Button variant="outline" disabled={busy || !item.enabled || !ready || !user?.permissions.includes('ai.use')} onClick={() => void action(item, true)}>测试连接</Button><Button variant="outline" disabled={busy} onClick={() => void action(item, false)}>删除</Button></div></article>)}<p className="text-xs text-muted-foreground">测试连接会向所选模型发送极短消息，可能消耗少量额度。</p></div>
    <form className="panel space-y-4 p-5" onSubmit={save} aria-busy={loadState === 'loading' || busy}><h2 className="font-semibold">{editing ? '编辑配置' : '新增配置'}</h2><fieldset disabled={busy || loadState !== 'ready' || !ready || !canUseAI} className="space-y-4">
      <label className="block text-sm">Provider<select className="mt-1 w-full" value={form.provider} onChange={e => {const provider = e.target.value; setForm({...form, provider, endpoint: providers.find(p => p.provider === provider)?.endpoint ?? ''}); setKeyVersion(n => n + 1);}}>{providers.map(p => <option key={p.provider} value={p.provider} disabled={!p.allowed}>{p.provider}{!p.allowed ? '（站点禁用）' : ''}</option>)}</select></label>
      <label className="block text-sm">Endpoint<input type="url" required maxLength={300} readOnly={form.provider !== 'openai_compatible'} value={form.endpoint} onChange={e => setForm({...form, endpoint: e.target.value})} className="mt-1 w-full rounded border border-border p-2" placeholder="https://your-provider.example/v1" /></label>
      {form.provider === 'openai_compatible' && <p className="text-xs text-muted-foreground">仅填写你信任的公共 HTTPS 服务根路径。该服务会收到你的 Key 和输入内容；更换地址必须重新填写 Key。</p>}
      <label className="block text-sm">Model<input required maxLength={200} value={form.model} onChange={e => setForm({...form, model: e.target.value})} className="mt-1 w-full rounded border border-border p-2" placeholder="服务商提供的准确模型 ID" /></label>
      <label className="block text-sm">API Key<input key={keyVersion} type="password" name="api_key" autoComplete="new-password" required={!editing} minLength={8} maxLength={512} className="mt-1 w-full rounded border border-border p-2" placeholder={editing ? '留空保留，填写则覆盖原 Key' : '输入你自己的 API Key'} /></label>
      <label className="flex gap-2 text-sm"><input type="checkbox" checked={form.enabled} onChange={e => setForm({...form, enabled: e.target.checked, is_default: e.target.checked && form.is_default})} />启用</label><label className="flex gap-2 text-sm"><input type="checkbox" disabled={!form.enabled} checked={form.is_default} onChange={e => setForm({...form, is_default: e.target.checked})} />设为默认配置</label>
      <div className="flex gap-2"><Button>保存</Button><Button type="button" variant="outline" onClick={reset}>清空 / 新增</Button></div></fieldset></form></div>
    <AIConsole key={revision} />
  </div>;
}
export default function AISettingsPage() {const {user} = useAuth(); return <RequireAuth><Settings key={user?.id} /></RequireAuth>;}
