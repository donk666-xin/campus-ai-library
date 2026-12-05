/* eslint-disable @next/next/no-img-element -- Same-origin validated PNG; no optimizer or external URL. */
"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { BookOpen, ArrowUpRight, ShieldCheck, LogOut } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/api";
import { cn } from "@/lib/utils";
import { managementPermissions } from "@/lib/documents";

export function SiteShell({ children }: { children: ReactNode }) {
  const { user, loading, logout, siteName, logoUrl, tagline } = useAuth();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const router = useRouter();
  const path = usePathname();
  const canAdmin = user?.permissions.some((p) => ["user.view", "audit.view", "taxonomy.manage", "tip.manage", ...managementPermissions].includes(p));
  async function signOut() {
    setBusy(true); setError("");
    try { await logout(); router.push("/"); } catch (err) { setError(errorMessage(err)); }
    finally { setBusy(false); }
  }
  return <div className="flex min-h-screen flex-col">
    <header className="border-b border-border bg-white">
      <div className="mx-auto flex min-h-20 max-w-7xl flex-wrap items-center justify-between gap-4 px-6 py-4 lg:px-10">
        <Link href="/" className="flex items-center gap-3" aria-label={`${siteName} 首页`}>
          <span className="flex size-10 items-center justify-center rounded-xl bg-primary text-white">{logoUrl ? <img src={logoUrl} alt="学校 Logo" width={32} height={32} className="size-8 object-contain" /> : <BookOpen size={21} />}</span>
          <span><span className="block text-base font-bold tracking-tight">{siteName}</span><span className="block text-[10px] tracking-[.18em] text-muted-foreground">{tagline}</span></span>
        </Link>
        <nav className="flex flex-wrap items-center gap-2 text-sm" aria-label="主导航">
          <Link className={cn("rounded-lg px-3 py-2 text-muted-foreground hover:bg-muted", path === "/" && "text-primary")} href="/">首页</Link>
          <Link className={cn("rounded-lg px-3 py-2 text-muted-foreground hover:bg-muted", path.startsWith("/documents") && "text-primary")} href="/documents">资料库</Link>
          <Link href="/popular" className="rounded-lg px-3 py-2 text-muted-foreground">热门资料</Link>
          <Link href="/research" className="rounded-lg px-3 py-2 text-muted-foreground">语义搜索 / AI Research</Link>
          <Link className={cn("rounded-lg px-3 py-2 text-muted-foreground hover:bg-muted", path.startsWith("/courses") && "text-primary")} href="/courses">课程</Link>
          <Link className={cn("rounded-lg px-3 py-2 text-muted-foreground hover:bg-muted", path.startsWith("/colleges") && "text-primary")} href="/colleges">学院</Link>
          {user ? <>
            {user.permissions.includes("document.upload") && <Link href="/upload" className="rounded-lg px-3 py-2 text-primary">上传</Link>}
            <Link href="/me/starred" className="rounded-lg px-3 py-2 text-muted-foreground">Star 收藏</Link>
            <Link href="/me/ai" className="rounded-lg px-3 py-2 text-muted-foreground">AI 设置</Link>
            <Link href="/me/documents" className="rounded-lg px-3 py-2 text-muted-foreground">我的上传</Link>
            {canAdmin && <Link href="/admin" className="flex items-center gap-1.5 rounded-lg px-3 py-2 text-primary"><ShieldCheck size={15} />管理后台</Link>}
            <Button variant="outline" asChild><Link href="/me">{user.display_name}</Link></Button>
            <Button variant="ghost" disabled={busy} onClick={signOut} aria-label="退出登录"><LogOut size={16} /><span className="hidden sm:inline">退出</span></Button>
          </> : <Button asChild disabled={loading}><Link href="/login">登录账号 <ArrowUpRight size={15} /></Link></Button>}
        </nav>
      </div>
    </header>
    {error && <div className="error mx-auto mt-4 max-w-4xl" role="alert">{error}</div>}
    <main className="flex-1">{children}</main>
    <footer className="border-t border-border px-6 py-6 text-xs text-muted-foreground">
      <div className="mx-auto flex max-w-7xl flex-wrap justify-between gap-3 lg:px-4"><span>{siteName} · 校园知识，共同建设</span><span>免费 · 开源 · 协作</span></div>
    </footer>
  </div>;
}
