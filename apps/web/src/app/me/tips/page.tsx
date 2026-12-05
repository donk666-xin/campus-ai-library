"use client";
import { useEffect, useState } from 'react';
import { useAuth } from '@/components/auth-provider';
import { RequireAuth } from '@/components/require-auth';
import { Orders } from '@/components/tips';
import { Button } from '@/components/ui/button';
import { api, errorMessage } from '@/lib/api';

function MyTips() {
  const [enabled, setEnabled] = useState<boolean | null>(null), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  useEffect(() => {const task = new AbortController(); api<{enabled: boolean}>('/users/me/tip-settings', {signal: task.signal}).then(r => setEnabled(r.enabled)).catch(err => {if (!task.signal.aborted) setError(errorMessage(err));}); return () => task.abort();}, []);
  async function toggle() {setBusy(true); setError(''); try {const value = await api<{enabled: boolean}>('/users/me/tip-settings', {method: 'PUT', body: JSON.stringify({enabled: !enabled})}); setEnabled(value.enabled);} catch (err) {setError(errorMessage(err));} finally {setBusy(false);}}
  return <div className="mx-auto max-w-4xl space-y-8 px-6 py-10"><h1 className="page-title">自愿感谢与打赏</h1><section className="panel space-y-3 p-5"><p>允许他人自愿感谢我上传的资料</p><p className="text-sm text-muted-foreground">默认关闭。关闭后不再接受新订单，既有订单继续保留。开启不改变资料的免费访问权限。</p><Button variant="outline" disabled={busy || enabled === null} onClick={() => void toggle()}>{enabled ? '关闭打赏' : '开启打赏'}</Button>{error && <p className="error" role="alert">{error}</p>}</section><Orders /></div>;
}
export default function Page() {const {user} = useAuth(); return <RequireAuth><MyTips key={user?.id} /></RequireAuth>;}
