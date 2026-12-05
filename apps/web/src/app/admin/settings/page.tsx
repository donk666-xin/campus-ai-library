"use client";
import { useEffect, useState, type FormEvent } from 'react';
import { RequireAuth } from '@/components/require-auth';
import { Button } from '@/components/ui/button';
import { api, errorMessage } from '@/lib/api';

type Site = {name: string; tagline: string; primary_color: string; registration_enabled: boolean; logo_url: string | null; payment_provider: string};
function Settings() {
  const [site, setSite] = useState<Site | null>(null), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  useEffect(() => {const controller = new AbortController(); api<Site>('/admin/settings', {signal: controller.signal}).then(setSite).catch(err => {if (!controller.signal.aborted) setError(errorMessage(err));}); return () => controller.abort();}, []);
  async function save(event: FormEvent) {event.preventDefault(); if (!site) return; setBusy(true); setError(''); try {await api('/admin/settings', {method: 'PUT', body: JSON.stringify({name: site.name, tagline: site.tagline, primary_color: site.primary_color, registration_enabled: site.registration_enabled})}); window.location.reload();} catch (err) {setError(errorMessage(err));} finally {setBusy(false);}}
  async function logo(file?: File) {
    if (!file) return; if (file.size > 256000) {setError('Logo 不能超过256KB。'); return;}
    setBusy(true); setError('');
    try {const content = await new Promise<string>((resolve, reject) => {const reader = new FileReader(); reader.onload = () => resolve(String(reader.result).split(',')[1]); reader.onerror = reject; reader.readAsDataURL(file);}); await api('/admin/settings/logo', {method: 'PUT', body: JSON.stringify({content_base64: content})}); window.location.reload();}
    catch (err) {setError(errorMessage(err));} finally {setBusy(false);}
  }
  async function removeLogo() {setBusy(true); try {await api('/admin/settings/logo', {method: 'DELETE'}); window.location.reload();} catch (err) {setError(errorMessage(err));} finally {setBusy(false);}}
  return <div className="space-y-6"><h1 className="page-title">系统设置与学校品牌</h1>{error && <p className="error" role="alert">{error}</p>}{site && <><form className="panel space-y-4 p-5" onSubmit={save}><label className="block">学校 / 站点名称<input required maxLength={120} className="mt-1 w-full rounded border border-border p-2" value={site.name} onChange={e => setSite({...site, name: e.target.value})} /></label><label className="block">站点简介<input maxLength={160} className="mt-1 w-full rounded border border-border p-2" value={site.tagline} onChange={e => setSite({...site, tagline: e.target.value})} /></label><label className="block">品牌色 <input aria-label="品牌色" type="color" value={site.primary_color} onChange={e => setSite({...site, primary_color: e.target.value})} /></label><label className="flex gap-2"><input type="checkbox" checked={site.registration_enabled} onChange={e => setSite({...site, registration_enabled: e.target.checked})} />允许学生注册</label><Button disabled={busy}>保存设置</Button></form>
    <section className="panel space-y-4 p-5"><h2 className="font-semibold">学校 Logo</h2><p className="text-sm">PNG / JPEG / WebP，不超过256KB、400万像素。上传后去除原始元数据并转为 PNG。</p><input aria-label="上传学校 Logo" type="file" accept="image/png,image/jpeg,image/webp" disabled={busy} onChange={e => void logo(e.target.files?.[0])} />{site.logo_url && <Button variant="outline" disabled={busy} onClick={() => void removeLogo()}>移除 Logo</Button>}</section>
    <p className="text-sm text-muted-foreground">支付模式：{site.payment_provider}。支付密钥与基础设施配置由部署环境管理，此页面不展示密钥。</p></>}</div>;
}
export default function Page() {return <RequireAuth permission="system.manage"><Settings /></RequireAuth>;}
