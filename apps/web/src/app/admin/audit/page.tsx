"use client";
import { useEffect, useState } from "react";
import { RequireAuth } from "@/components/require-auth";
import { Button } from "@/components/ui/button";
import { api, errorMessage, type Audit } from "@/lib/api";

function AuditList() {
  const [logs, setLogs] = useState<Audit[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState("");
  useEffect(() => { api<{ items: Audit[]; total: number }>(`/admin/audit?offset=${offset}`).then((result) => { setLogs(result.items); setTotal(result.total); setError(""); }).catch((err) => setError(errorMessage(err))); }, [offset]);
  return <><p className="eyebrow">Audit trail</p><h1 className="page-title mt-2">审计日志</h1><p className="mt-3 text-sm text-muted-foreground">记录登录、用户状态与权限变化。日志只追加，不提供修改或删除入口。</p>{error && <p className="error mt-5" role="alert">{error}</p>}
    <div className="panel mt-7 overflow-x-auto"><table><thead><tr><th>时间 / 动作</th><th>操作者 / 目标</th><th>变更记录</th></tr></thead><tbody>{logs.map((log) => <tr key={log.id}><td className="align-top"><code className="text-xs font-semibold">{log.action}</code><p className="mt-2 whitespace-nowrap text-xs text-muted-foreground">{new Date(log.created_at).toLocaleString("zh-CN")}</p></td><td className="align-top text-xs"><p className="break-all">{log.actor_id ?? "系统"}</p><p className="mt-2 break-all text-muted-foreground">目标：{log.target_id}</p></td><td className="max-w-80 align-top"><details><summary className="cursor-pointer text-xs text-primary">查看详情</summary><pre className="mt-3 overflow-x-auto whitespace-pre-wrap break-all text-[11px] text-muted-foreground">{JSON.stringify(log.details, null, 2)}</pre><p className="mt-2 text-[10px] text-muted-foreground">请求：{log.request_id}</p></details></td></tr>)}{!logs.length && <tr><td colSpan={3} className="py-12 text-center text-muted-foreground">暂无日志</td></tr>}</tbody></table></div>
    <div className="mt-5 flex items-center justify-between text-xs text-muted-foreground"><span>共 {total} 条记录</span><div className="flex gap-2"><Button variant="outline" size="sm" disabled={!offset} onClick={() => setOffset(offset - 30)}>上一页</Button><Button variant="outline" size="sm" disabled={offset + 30 >= total} onClick={() => setOffset(offset + 30)}>下一页</Button></div></div>
  </>;
}
export default function AuditPage() { return <RequireAuth permission="audit.view"><AuditList /></RequireAuth>; }
