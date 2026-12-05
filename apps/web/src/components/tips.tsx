"use client";
import Link from 'next/link';
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { api, errorMessage } from '@/lib/api';
import { displayAmount, minorUnits, tipLabels, type TipOrder } from '@/lib/tips';
import { useAuth } from '@/components/auth-provider';
import { Button } from '@/components/ui/button';

export function OrderCard({order, changed, admin = false}: {order: TipOrder; changed: () => void; admin?: boolean}) {
  const {user} = useAuth();
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  async function act(path: string, body?: object) {
    setBusy(true); setError('');
    try {await api(path, {method: 'POST', ...(body ? {body: JSON.stringify(body)} : {})}); changed();}
    catch (err) {setError(errorMessage(err));} finally {setBusy(false);}
  }
  const base = admin ? `/admin/tips/orders/${order.id}` : `/tips/orders/${order.id}`;
  return <article className="panel space-y-3 p-4"><p className="font-medium">{order.sandbox ? '模拟订单 · 不涉及真实资金 · ' : ''}{displayAmount(order)} · {tipLabels[order.status]}</p>
    <p className="break-all text-xs text-muted-foreground">订单 {order.id} · {new Date(order.created_at).toLocaleString()}</p><Link className="text-sm text-primary underline" href={`/documents/${order.resource_id}`}>查看资料</Link>
    <p className="text-xs text-muted-foreground">打赏不提供任何资料权限，也不影响 Star 或搜索排名。</p>
    <div className="flex flex-wrap gap-2"><Button variant="outline" disabled={busy} onClick={() => void act(`${base}/refresh`)}>查询支付状态</Button>
      {order.sandbox && !admin && user?.id === order.payer_id && <>{order.status === 'PENDING' && <>
        <Button variant="outline" disabled={busy} onClick={() => void act(`${base}/sandbox`, {status: 'PAID'})}>模拟支付成功</Button>
        <Button variant="outline" disabled={busy} onClick={() => void act(`${base}/sandbox`, {status: 'FAILED'})}>模拟失败</Button>
        <Button variant="outline" disabled={busy} onClick={() => void act(`${base}/sandbox`, {status: 'CANCELLED'})}>模拟取消</Button>
      </>}{order.status === 'PAID' && <Button variant="outline" disabled={busy} onClick={() => void act(`${base}/sandbox`, {status: 'REFUNDED'})}>模拟退款</Button>}</>}
    </div>{error && <p className="error" role="alert">{error}</p>}</article>;
}

export function TipPanel({resourceId, uploaderId}: {resourceId: string; uploaderId: string}) {
  const {user} = useAuth();
  const [availability, setAvailability] = useState<{enabled: boolean; provider: string; sandbox: boolean} | null>(null);
  const [expanded, setExpanded] = useState(false), [amount, setAmount] = useState(''), [currency, setCurrency] = useState('CNY');
  const [order, setOrder] = useState<TipOrder | null>(null), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const request = useRef({fingerprint: '', key: ''});
  useEffect(() => {
    const controller = new AbortController();
    api<typeof availability>(`/documents/${resourceId}/tips`, {signal: controller.signal}).then(setAvailability).catch(() => {});
    return () => controller.abort();
  }, [resourceId]);
  async function submit(event: FormEvent) {
    event.preventDefault(); const cents = minorUnits(amount);
    if (cents === null) {setError('请输入 0.01–1000.00 的金额，最多两位小数。'); return;}
    const fingerprint = `${resourceId}:${currency}:${cents}`;
    if (request.current.fingerprint !== fingerprint) request.current = {fingerprint, key: crypto.randomUUID()};
    setBusy(true); setError('');
    try {setOrder(await api<TipOrder>('/tips/orders', {method: 'POST', body: JSON.stringify({resource_id: resourceId, amount_minor: cents, currency, idempotency_key: request.current.key})}));}
    catch (err) {setError(errorMessage(err));} finally {setBusy(false);}
  }
  async function reload() {if (order) {try {setOrder(await api<TipOrder>(`/tips/orders/${order.id}`));} catch (err) {setError(errorMessage(err));}}}
  if (!availability?.enabled || user?.id === uploaderId) return null;
  return <section className="panel mt-6 space-y-3 p-5"><h2 className="font-medium">支持贡献者 / 请TA喝杯咖啡</h2><p className="text-sm text-muted-foreground">完全自愿。阅读、下载、搜索和 Star 始终免费，打赏不会提升排名。</p>
    {availability.provider === 'disabled' ? <p className="text-sm">站点尚未接入支付，暂不收款。</p> : !user ? <Link href="/login" className="text-primary underline">登录后查看</Link> : <>
      <p className="text-sm">当前为 Sandbox 演示，不收取真实资金。</p>
      {!expanded && <Button variant="outline" onClick={() => setExpanded(true)}>打开模拟打赏</Button>}
      {expanded && !order && <form onSubmit={submit} className="flex flex-wrap items-end gap-3"><label className="text-sm">自定模拟金额<input aria-label="打赏金额" inputMode="decimal" required value={amount} onChange={e => setAmount(e.target.value)} className="mt-1 block rounded border border-border p-2" /></label><label className="text-sm">模拟币种<select aria-label="模拟币种" value={currency} onChange={e => setCurrency(e.target.value)}><option>CNY</option><option>USD</option><option>EUR</option></select></label><Button disabled={busy}>创建模拟订单</Button></form>}
      {order && <OrderCard order={order} changed={() => void reload()} />}
    </>}{error && <p className="error" role="alert">{error}</p>}</section>;
}

export function Orders({admin = false}: {admin?: boolean}) {
  const [direction, setDirection] = useState('sent'), [offset, setOffset] = useState(0), [revision, setRevision] = useState(0);
  const [data, setData] = useState<{items: TipOrder[]; has_more: boolean} | null>(null), [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    api<{items: TipOrder[]; has_more: boolean}>(`${admin ? '/admin/tips/orders' : '/tips/orders'}?limit=20&offset=${offset}&direction=${direction}`, {signal: controller.signal}).then(setData).catch(err => {if (!controller.signal.aborted) setError(errorMessage(err));});
    return () => controller.abort();
  }, [admin, direction, offset, revision]);
  return <section className="space-y-4"><h2 className="text-lg font-semibold">{admin ? '打赏订单管理' : '我的打赏订单'}</h2><p className="text-sm text-muted-foreground">Sandbox 订单为模拟记录，不代表收款、提现或可结算余额。</p>
    {!admin && <select aria-label="订单方向" value={direction} onChange={e => {setDirection(e.target.value); setOffset(0);}}><option value="sent">我发起的</option><option value="received">我收到的</option></select>}
    <Button variant="outline" onClick={() => setRevision(n => n+1)}>刷新列表</Button>{error && <p role="alert" className="error">{error}</p>}
    {data?.items.map(order => <OrderCard key={order.id} order={order} admin={admin} changed={() => setRevision(n => n+1)} />)}{data && !data.items.length && <p>暂无订单。</p>}
    <div className="flex gap-2"><Button variant="outline" disabled={!offset} onClick={() => setOffset(n => n-20)}>上一页</Button><Button variant="outline" disabled={!data?.has_more} onClick={() => setOffset(n => n+20)}>下一页</Button></div></section>;
}
