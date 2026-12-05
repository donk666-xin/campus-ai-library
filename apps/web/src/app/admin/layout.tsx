"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { Users, KeyRound, ScrollText, ShieldCheck, Library } from "lucide-react";
import { RequireAuth } from "@/components/require-auth";
import { useAuth } from "@/components/auth-provider";
import { cn } from "@/lib/utils";

export default function AdminLayout({ children }: { children: ReactNode }) {
  const path = usePathname();
  const { user } = useAuth();
  const links = [
    { href: "/admin/settings", label: "系统设置与品牌", icon: KeyRound, permission: "system.manage" },
    { href: "/admin/jobs", label: "处理与索引任务", icon: Library, permission: "document.approve" },
    { href: "/admin/tips", label: "打赏订单", icon: ScrollText, permission: "tip.manage" },
    { href: "/admin/ai", label: "AI Provider 策略", icon: KeyRound, permission: "system.manage" },
    { href: "/admin/documents", label: "资料审核与管理", icon: Library, permission: "documents" },
    { href: "/admin/taxonomy", label: "校园资料分类", icon: Library, permission: "taxonomy.manage" },
    { href: "/admin/users", label: "用户管理", icon: Users, permission: "user.view" },
    { href: "/admin/roles", label: "角色与权限", icon: KeyRound, permission: "user.view" },
    { href: "/admin/audit", label: "审计日志", icon: ScrollText, permission: "audit.view" },
  ];
  const canAccess = (p:string) => p === "documents" ? user?.permissions.some((p)=>["document.approve","document.edit_all","document.delete_all"].includes(p)) : user?.permissions.includes(p);
  return <RequireAuth><div className="mx-auto grid max-w-7xl gap-8 px-6 py-10 lg:grid-cols-[200px_1fr] lg:px-10">
    <aside><div className="mb-7 flex items-center gap-2 text-sm font-semibold"><ShieldCheck size={17} className="text-primary" />管理控制台</div><nav aria-label="管理导航" className="flex gap-2 overflow-x-auto lg:flex-col">{links.filter((l) => canAccess(l.permission)).map(({ href, label, icon: Icon }) => <Link key={href} href={href} className={cn("flex shrink-0 items-center gap-3 rounded-lg px-3 py-3 text-sm text-muted-foreground", path === href && "bg-primary/8 font-semibold text-primary")}><Icon size={16} />{label}</Link>)}</nav><div className="mt-9 hidden rounded-lg border border-border p-4 text-xs leading-6 text-muted-foreground lg:block">权限变更会立即生效，并写入审计日志。</div></aside>
    <div className="min-w-0">{children}</div>
  </div></RequireAuth>;
}
