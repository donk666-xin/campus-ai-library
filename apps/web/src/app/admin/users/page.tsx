"use client";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Search, Upload, ChevronRight, X, LockKeyhole } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { RequireAuth } from "@/components/require-auth";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api, errorMessage, type Permission, type User } from "@/lib/api";

function Users() {
  const { user: actor } = useAuth();
  const [users, setUsers] = useState<User[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [query, setQuery] = useState("");
  const [permissions, setPermissions] = useState<Permission[]>([]);
  const [selected, setSelected] = useState<User | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const can = (p: string) => actor?.permissions.includes(p) ?? false;
  const load = useCallback(async () => {
    try {
      const result = await api<{ items: User[]; total: number }>(`/admin/users?q=${encodeURIComponent(query)}&offset=${offset}`);
      setUsers(result.items); setTotal(result.total); setError("");
    } catch (err) { setError(errorMessage(err)); }
    finally { setLoading(false); }
  }, [offset, query]);
  useEffect(() => {
    let active = true;
    api<{ items: User[]; total: number }>(`/admin/users?q=${encodeURIComponent(query)}&offset=${offset}`)
      .then((result) => { if (active) { setUsers(result.items); setTotal(result.total); setError(""); } })
      .catch((err) => { if (active) setError(errorMessage(err)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [offset, query]);
  useEffect(() => { api<Permission[]>("/admin/permissions").then(setPermissions).catch((err) => setError(errorMessage(err))); }, []);
  async function change(path: string, body: unknown, method = "PUT") {
    setBusy(true); setError(""); setNotice("");
    try { const changed = await api<User>(path, { method, body: JSON.stringify(body) }); await load(); setSelected(changed); setNotice("变更已保存，并写入审计日志。"); }
    catch (err) { setError(errorMessage(err)); }
    finally { setBusy(false); }
  }
  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const nextQuery = String(new FormData(event.currentTarget).get("q") || "");
    setLoading(true);
    if (nextQuery === query && offset === 0) void load();
    else { setOffset(0); setQuery(nextQuery); }
  }
  return <>
    <p className="eyebrow">People & access</p><div className="mt-2 flex items-end justify-between"><h1 className="page-title">用户管理</h1><span className="badge">{total} 位用户</span></div><p className="mt-3 text-sm text-muted-foreground">查看用户、管理账号状态，并为贡献者授予上传权限。</p>
    <div className="mt-7 flex gap-3 rounded-xl border border-primary/15 bg-primary/5 p-4 text-xs leading-6 text-primary"><LockKeyhole className="mt-1 shrink-0" size={16} /><p>OWNER 为系统唯一所有者，不能在后台修改其身份、角色或状态。所有授权以服务端校验结果为准。</p></div>
    <form onSubmit={search} className="my-6 flex max-w-md gap-2"><Input name="q" placeholder="搜索名称或邮箱" aria-label="搜索名称或邮箱" /><Button variant="outline" type="submit"><Search size={16} />搜索</Button></form>
    {error && <p className="error mb-4" role="alert">{error}</p>}{notice && <p className="success mb-4" role="status">{notice}</p>}
    <div className="panel overflow-x-auto"><table><thead><tr><th>用户</th><th>角色</th><th>状态</th><th>上传权限</th><th><span className="sr-only">操作</span></th></tr></thead><tbody>
      {users.map((user) => <tr key={user.id}><td><div className="flex items-center gap-3"><span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-muted font-semibold text-primary">{user.display_name.slice(0, 1)}</span><div><p className="font-medium">{user.display_name}</p><p className="mt-1 text-xs text-muted-foreground">{user.email}</p></div></div></td><td><div className="flex gap-1">{user.roles.map((r) => <span key={r} className="badge">{r}</span>)}</div></td><td><span className={user.status === "active" ? "text-primary" : "text-red-600"}>{user.status === "active" ? "正常" : "已禁用"}</span></td><td><span className="text-xs text-muted-foreground">{user.permissions.includes("document.upload") ? "已授权" : "未授权"}</span></td><td><Button variant="ghost" size="sm" onClick={() => { setSelected(user); setNotice(""); }}>查看<ChevronRight size={14} /></Button></td></tr>)}
      {!users.length && <tr><td colSpan={5} className="py-12 text-center text-muted-foreground">{loading ? "正在加载用户…" : "没有符合条件的用户"}</td></tr>}
    </tbody></table></div>
    <div className="my-5 flex items-center justify-between text-xs text-muted-foreground"><span>显示 {total ? offset + 1 : 0}–{Math.min(offset + 20, total)} / {total}</span><div className="flex gap-2"><Button variant="outline" size="sm" disabled={offset === 0} onClick={() => setOffset(offset - 20)}>上一页</Button><Button variant="outline" size="sm" disabled={offset + 20 >= total} onClick={() => setOffset(offset + 20)}>下一页</Button></div></div>
    {selected && <section className="panel mt-7 p-6" aria-label="用户详情"><div className="mb-5 flex justify-between"><div><h2 className="text-lg font-semibold">{selected.display_name}</h2><p className="mt-1 text-xs text-muted-foreground">{selected.email}</p></div><Button variant="ghost" size="sm" onClick={() => setSelected(null)} aria-label="关闭用户详情"><X size={16} /></Button></div>
      {selected.roles.includes("OWNER") ? <p className="rounded-lg bg-muted p-4 text-sm text-muted-foreground">此账号为唯一 OWNER，核心身份与权限受保护。</p> : <div className="space-y-6">
        <div className="flex flex-wrap items-center gap-3"><span className="mr-auto text-sm">账号状态</span>{can("user.manage") && selected.id !== actor?.id ? <Button variant={selected.status === "active" ? "destructive" : "outline"} size="sm" disabled={busy} onClick={() => change(`/admin/users/${selected.id}/status`, { status: selected.status === "active" ? "disabled" : "active" }, "PATCH")}>{selected.status === "active" ? "禁用账号" : "恢复账号"}</Button> : <span className="text-sm">{selected.status}</span>}</div>
        <div className="flex flex-wrap items-center gap-3"><span className="mr-auto text-sm">账号角色</span>{can("role.manage") ? <select aria-label="账号角色" disabled={busy} value={selected.roles.includes("ADMIN") ? "ADMIN" : "USER"} onChange={(e) => void change(`/admin/users/${selected.id}/roles`, { roles: [e.target.value] })}><option value="USER">USER</option><option value="ADMIN">ADMIN</option></select> : <span className="text-sm">{selected.roles.join(", ")}</span>}</div>
        <div className="flex flex-wrap items-center gap-3"><div className="mr-auto"><p className="flex items-center gap-2 text-sm"><Upload size={15} />资料上传</p><p className="mt-1 text-xs text-muted-foreground">明确撤销后，即使角色有上传权限也不会生效。</p></div>{can("user.grant_upload") ? <Button size="sm" variant={selected.permissions.includes("document.upload") ? "outline" : "default"} disabled={busy} onClick={() => change(`/admin/users/${selected.id}/upload-permission`, { allowed: !selected.permissions.includes("document.upload") })}>{selected.permissions.includes("document.upload") ? "撤销上传权限" : "授予上传权限"}</Button> : <span className="text-sm">{selected.permissions.includes("document.upload") ? "已授权" : "未授权"}</span>}</div>
        {can("permission.manage") && <details className="border-t border-border pt-5"><summary className="cursor-pointer text-sm font-medium">用户权限覆盖</summary><p className="my-3 text-xs text-muted-foreground">继承使用角色默认值；拒绝优先于角色授予。</p><div className="grid gap-3 md:grid-cols-2">{permissions.filter((p) => !p.owner_only).map((p) => <label className="flex items-center justify-between gap-3 rounded-lg bg-muted/40 p-3" key={p.code}><span className="text-xs">{p.description}<code className="mt-1 block text-[10px] text-muted-foreground">{p.code}</code></span><select aria-label={p.description} disabled={busy} value={selected.permission_overrides[p.code] === undefined ? "inherit" : String(selected.permission_overrides[p.code])} onChange={(e) => void change(`/admin/users/${selected.id}/permissions/${p.code}`, { allowed: e.target.value === "inherit" ? null : e.target.value === "true" })}><option value="inherit">继承</option><option value="true">授予</option><option value="false">拒绝</option></select></label>)}</div></details>}
      </div>}
      <details className="mt-5 border-t border-border pt-4"><summary className="cursor-pointer text-xs text-muted-foreground">有效权限（{selected.permissions.length}）</summary><div className="mt-3 flex flex-wrap gap-2">{selected.permissions.map((p) => <code className="badge" key={p}>{p}</code>)}</div></details>
    </section>}
  </>;
}
export default function UsersPage() { return <RequireAuth permission="user.view"><Users /></RequireAuth>; }
