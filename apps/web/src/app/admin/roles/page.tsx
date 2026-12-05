"use client";
import { useEffect, useState } from "react";
import { LockKeyhole } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { RequireAuth } from "@/components/require-auth";
import { Button } from "@/components/ui/button";
import { api, errorMessage, type Permission, type Role } from "@/lib/api";

function Roles() {
  const { user, refresh } = useAuth();
  const [roles, setRoles] = useState<Role[]>([]);
  const [permissions, setPermissions] = useState<Permission[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { Promise.all([api<Role[]>("/admin/roles"), api<Permission[]>("/admin/permissions")]).then(([r, p]) => { setRoles(r); setPermissions(p); }).catch((err) => setError(errorMessage(err))); }, []);
  async function save(role: Role) {
    setBusy(true); setError(""); setNotice("");
    try { await api(`/admin/roles/${role.code}/permissions`, { method: "PUT", body: JSON.stringify({ permissions: role.permissions }) }); await refresh(); setNotice(`${role.code} 权限已保存。现有会话将立即使用新权限。`); }
    catch (err) { setError(errorMessage(err)); }
    finally { setBusy(false); }
  }
  const canEdit = user?.permissions.includes("permission.manage");
  return <><p className="eyebrow">Roles & permissions</p><h1 className="page-title mt-2">角色与权限</h1><p className="mt-3 text-sm leading-7 text-muted-foreground">角色定义默认权限。用户级拒绝覆盖角色授予；OWNER 保留权限不可委派。</p>{error && <p className="error mt-5" role="alert">{error}</p>}{notice && <p className="success mt-5" role="status">{notice}</p>}
    <div className="mt-7 space-y-6">{roles.map((role) => <section key={role.code} className="panel p-6"><div className="mb-5 flex items-center justify-between"><div><h2 className="flex items-center gap-2 text-base font-semibold">{role.code}{role.code === "OWNER" && <LockKeyhole size={15} />}</h2><p className="mt-1 text-xs text-muted-foreground">{role.description}</p></div>{role.code !== "OWNER" && canEdit && <Button disabled={busy} size="sm" onClick={() => save(role)}>保存权限</Button>}</div>
      <div className="grid gap-3 sm:grid-cols-2">{permissions.map((permission) => <label key={permission.code} className="flex items-start gap-3 rounded-lg bg-muted/30 px-3 py-2.5 text-xs"><input type="checkbox" className="mt-1 accent-emerald-700" checked={role.permissions.includes(permission.code)} disabled={!canEdit || busy || role.code === "OWNER" || permission.owner_only} onChange={(e) => setRoles(roles.map((r) => r.code !== role.code ? r : { ...r, permissions: e.target.checked ? [...r.permissions, permission.code] : r.permissions.filter((p) => p !== permission.code) }))} /><span>{permission.description}{permission.owner_only && <span className="ml-2 text-[10px] text-muted-foreground">OWNER 专属</span>}<code className="mt-1 block text-[10px] text-muted-foreground">{permission.code}</code></span></label>)}</div>
    </section>)}</div>
  </>;
}
export default function RolesPage() { return <RequireAuth permission="user.view"><Roles /></RequireAuth>; }
