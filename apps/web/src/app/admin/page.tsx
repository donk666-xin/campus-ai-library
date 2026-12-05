"use client";
import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/components/auth-provider";

export default function AdminPage() {
  const { user } = useAuth();
  const router = useRouter();
  const target = user?.permissions.some((p)=>["document.approve","document.edit_all","document.delete_all"].includes(p)) ? "/admin/documents" : user?.permissions.includes("taxonomy.manage") ? "/admin/taxonomy"
    : user?.permissions.includes("user.view") ? "/admin/users"
      : user?.permissions.includes("audit.view") ? "/admin/audit" : user?.permissions.includes("tip.manage") ? "/admin/tips" : null;
  useEffect(() => { if (target) router.replace(target); }, [target, router]);
  return <p className="text-sm text-muted-foreground">{target ? "正在打开管理后台…" : "当前账号没有后台管理权限。"}</p>;
}
