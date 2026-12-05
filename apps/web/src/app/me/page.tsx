"use client";
import Link from "next/link";
import { useState, type FormEvent } from "react";
import { ShieldCheck, UserRound } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { RequireAuth } from "@/components/require-auth";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api, errorMessage } from "@/lib/api";

function Profile() {
  const { user, refresh } = useAuth();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  if (!user) return null;
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError(""); setSaved(false);
    const data = new FormData(event.currentTarget);
    try { await api("/users/me", { method: "PATCH", body: JSON.stringify({ display_name: data.get("display_name") }) }); await refresh(); setSaved(true); }
    catch (err) { setError(errorMessage(err)); }
    finally { setBusy(false); }
  }
  return <div className="mx-auto max-w-5xl px-6 py-12"><p className="eyebrow">My account</p><h1 className="page-title mt-3">个人中心</h1><p className="mt-3 text-sm text-muted-foreground">管理你的基本资料，了解当前账号权限。</p>
    <div className="mt-6 flex gap-3"><Button asChild><Link href="/me/starred">Starred Resources · 我的收藏</Link></Button><Button asChild variant="outline"><Link href="/me/documents">我的上传</Link></Button><Button asChild variant="outline"><Link href="/me/tips">打赏设置与订单</Link></Button></div>
    <div className="mt-9 grid gap-6 md:grid-cols-[1.5fr_1fr]">
      <section className="panel p-7"><div className="mb-7 flex items-center gap-2"><UserRound size={18} /><h2 className="font-semibold">基本资料</h2></div><form className="space-y-5" onSubmit={save}>
        <div><label className="field-label" htmlFor="display_name">显示名称</label><Input id="display_name" name="display_name" defaultValue={user.display_name} key={user.id} required maxLength={80} /></div>
        <div><label className="field-label" htmlFor="email">邮箱</label><Input id="email" value={user.email} readOnly className="bg-muted/50 text-muted-foreground" /><p className="mt-2 text-xs text-muted-foreground">当前阶段不支持修改登录邮箱。</p></div>
        {error && <p className="error" role="alert">{error}</p>}{saved && <p className="success" role="status">个人资料已保存。</p>}
        <Button disabled={busy} type="submit">{busy ? "保存中…" : "保存修改"}</Button>
      </form></section>
      <section className="panel p-7"><div className="mb-6 flex items-center gap-2"><ShieldCheck size={18} /><h2 className="font-semibold">账号与权限</h2></div><p className="mb-3 text-xs text-muted-foreground">当前角色</p><div className="flex gap-2">{user.roles.map((role) => <span className="badge" key={role}>{role}</span>)}</div><div className="my-6 border-t border-border pt-5"><p className="text-sm font-medium">资料上传权限</p><p className="mt-2 text-sm text-primary">{user.permissions.includes("document.upload") ? "已授权" : "未授权"}</p><p className="mt-2 text-xs leading-6 text-muted-foreground">上传需要 OWNER 授权。已授权后可从导航栏分享资料。</p></div><details><summary className="cursor-pointer text-xs text-muted-foreground">查看全部有效权限（{user.permissions.length}）</summary><ul className="mt-3 space-y-1 text-xs text-muted-foreground">{user.permissions.map((p) => <li key={p}><code>{p}</code></li>)}</ul></details></section>
    </div>
  </div>;
}
export default function ProfilePage() { return <RequireAuth><Profile /></RequireAuth>; }
