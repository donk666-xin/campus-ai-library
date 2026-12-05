"use client";
import Link from "next/link";
import type { ReactNode } from "react";
import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";

export function RequireAuth({ children, permission }: { children: ReactNode; permission?: string }) {
  const { user, loading, error, refresh } = useAuth();
  if (loading) return <div className="p-12 text-center text-muted-foreground" role="status">正在验证登录状态…</div>;
  if (error) return <div className="mx-auto my-16 max-w-md space-y-4 p-6"><p className="error" role="alert">{error}</p><Button onClick={() => void refresh()}>重新连接</Button></div>;
  if (!user) return <div className="mx-auto my-20 max-w-md space-y-5 text-center"><h1 className="page-title">请先登录</h1><p className="text-muted-foreground">登录后访问个人资料及已授权的功能。</p><Button asChild><Link href="/login">前往登录</Link></Button></div>;
  if (permission && !user.permissions.includes(permission)) return <div className="mx-auto my-20 max-w-md space-y-4 text-center"><h1 className="page-title">暂无访问权限</h1><p className="text-muted-foreground">请联系站点 OWNER 了解授权安排。</p><Button variant="outline" asChild><Link href="/me">返回个人中心</Link></Button></div>;
  return children;
}
