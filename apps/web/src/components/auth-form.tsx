"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { ArrowRight, ShieldCheck } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api, errorMessage, type AuthResult } from "@/lib/api";
import { safeReturn } from "@/lib/safe-return";

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const register = mode === "register";
  const { accept, registrationEnabled } = useAuth();
  const router = useRouter();
  const [error, setError] = useState("");
  const [success, setSuccess] = useState(false);
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError("");
    const data = new FormData(event.currentTarget);
    const payload = { email: data.get("email"), password: data.get("password"), ...(register ? { display_name: data.get("display_name") } : {}) };
    try {
      if (register) { await api("/auth/register", { method: "POST", body: JSON.stringify(payload) }); setSuccess(true); }
      else { accept(await api<AuthResult>("/auth/login", { method: "POST", body: JSON.stringify(payload) })); router.push(safeReturn(new URLSearchParams(window.location.search).get("next"))); }
    } catch (err) { setError(errorMessage(err)); }
    finally { setBusy(false); }
  }
  return <div className="mx-auto grid max-w-5xl gap-14 px-6 py-14 md:grid-cols-2 md:py-24">
    <section className="pt-5"><p className="eyebrow">Your campus. Your library.</p><h1 className="mt-5 text-4xl leading-snug font-semibold tracking-tight">{register ? "从你的第一个账号，\n开始共同建设。" : "欢迎回来，\n继续你的学习旅程。"}</h1><p className="mt-6 text-sm leading-7 text-muted-foreground">连接校园里的知识与分享。你的账号将用于收藏资料、记录笔记，以及配置属于自己的 AI 助手。</p><div className="mt-8 flex items-center gap-2 text-xs text-muted-foreground"><ShieldCheck size={16} className="text-primary" />权限由站点 OWNER 授予，个人数据按用户隔离。</div></section>
    <section className="panel p-7 sm:p-9"><h2 className="text-xl font-semibold">{register ? "创建账号" : "登录账号"}</h2><p className="mt-2 mb-7 text-sm text-muted-foreground">{register ? "填写基本信息即可注册。" : "使用你的邮箱和密码登录。"}</p>
      {success ? <div className="space-y-5"><p className="success" role="status">注册成功。你现在可以登录账号。</p><Button className="w-full" asChild><Link href="/login">前往登录<ArrowRight size={16} /></Link></Button></div> : register && !registrationEnabled ? <p className="error">此站点暂未开放注册，请联系管理员。</p> : <form onSubmit={submit} className="space-y-5">
        {register && <div><label htmlFor="display_name" className="field-label">显示名称</label><Input id="display_name" name="display_name" autoComplete="nickname" required maxLength={80} placeholder="希望大家如何称呼你" /></div>}
        <div><label htmlFor="email" className="field-label">邮箱</label><Input id="email" name="email" type="email" autoComplete="email" required maxLength={254} placeholder="you@example.edu" /></div>
        <div><label htmlFor="password" className="field-label">密码</label><Input id="password" name="password" type="password" autoComplete={register ? "new-password" : "current-password"} required minLength={register ? 12 : 1} maxLength={128} placeholder={register ? "至少 12 个字符" : "输入你的密码"} /></div>
        {error && <p className="error" role="alert">{error}</p>}
        <Button type="submit" className="w-full" disabled={busy}>{busy ? "正在提交…" : register ? "创建账号" : "登录"}<ArrowRight size={16} /></Button>
      </form>}
      <p className="mt-6 text-center text-xs text-muted-foreground">{register ? "已有账号？" : "还没有账号？"} <Link className="font-medium text-primary hover:underline" href={register ? "/login" : "/register"}>{register ? "直接登录" : "免费注册"}</Link></p>
    </section>
  </div>;
}
