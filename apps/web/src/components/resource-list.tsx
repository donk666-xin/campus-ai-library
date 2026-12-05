"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { BookOpen, ArrowUpRight } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { api, errorMessage } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/components/auth-provider";
import { RequireAuth } from "@/components/require-auth";
import { queryString, type Page } from "@/lib/taxonomy";
import { fileSize, managementPermissions, stageLabels, stateLabels, type Resource } from "@/lib/documents";

function List({ mode }: { mode: "library" | "mine" | "admin" }) {
  const search = useSearchParams();
  const [offset, setOffset] = useState(0);
  const [status, setStatus] = useState(mode === "admin" ? "PENDING_REVIEW" : "");
  const [result, setResult] = useState<{key:string;data:Page<Resource>} | null>(null);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const url = mode === "library" ? "/documents" : mode === "mine" ? "/users/me/documents" : "/admin/documents";
  const query = queryString({offset,limit:24,course_id:mode === "library" ? search.get("course_id") ?? "" : "",status:mode === "admin" ? status : ""});
  const key = `${url}?${query}`;
  const data = result?.key === key ? result.data : null;
  useEffect(() => {
    let active = true;
    api<Page<Resource>>(key).then((data) => { if (active) { setResult({key,data}); setError(""); } }).catch((err) => { if (active) setError(errorMessage(err)); });
    return () => { active = false; };
  }, [key, revision]);
  const waiting = data?.items.some((doc) => ["UPLOADING","PROCESSING"].includes(doc.status));
  useEffect(() => { if (!waiting) return; const timer = setInterval(() => setRevision((r) => r + 1), 3000); return () => clearInterval(timer); }, [waiting]);
  const heading = mode === "library" ? "资料库" : mode === "mine" ? "我的上传" : "资料审核与管理";
  return <div className={mode === "admin" ? "" : "mx-auto max-w-7xl px-6 py-12 lg:px-10"}>
    <p className="eyebrow">{mode === "library" ? "Campus resources" : "Resources & review"}</p><div className="mt-3 flex flex-wrap items-center justify-between gap-4"><h1 className="page-title">{heading}</h1>{mode !== "admin" && <Button asChild variant="outline"><Link href="/upload">分享资料<ArrowUpRight size={15} /></Link></Button>}</div>
    <p className="mt-4 text-sm leading-7 text-muted-foreground">{mode === "library" ? "浏览已经审核发布的课程资料。按课程探索，免费下载与阅读。" : mode === "mine" ? "查看上传、后台处理和审核状态。处理失败时可以查看原因并重试。" : "预览资料内容、修改资料信息，并决定是否发布。"}</p>
    <div className="my-6 flex flex-wrap items-center gap-3">{mode === "admin" && <select aria-label="资料状态" value={status} onChange={(e) => { setStatus(e.target.value); setOffset(0); }}><option value="">全部状态</option>{Object.entries(stateLabels).map(([s,label]) => <option key={s} value={s}>{label}</option>)}</select>}<span className="text-xs text-muted-foreground">{data?.total ?? "…"} 份资料</span><Button variant="ghost" size="sm" onClick={() => setRevision((r) => r + 1)}>刷新</Button>{mode === "library" && search.get("course_id") && <Link className="text-sm text-primary" href="/documents">全部课程资料</Link>}</div>
    {error && <p className="error mb-4" role="alert">{error}</p>}
    {!data ? <p className="py-12 text-muted-foreground">正在加载…</p> : !data.items.length ? <div className="panel p-12 text-center text-muted-foreground">{mode === "admin" ? "当前状态下没有资料。" : mode === "mine" ? "你还没有上传资料。" : "暂无已发布资料，欢迎共同建设。"}</div> : <div className="grid gap-5 md:grid-cols-2 xl:grid-cols-3">{data.items.map((doc) => <Link key={doc.id} href={`/documents/${doc.id}${mode === "library" ? "" : "?manage=1"}`} className="panel flex flex-col p-6 hover:border-primary/50"><div className="mb-4 flex items-center justify-between gap-2"><BookOpen className="text-primary" size={22} /><span className="badge">{stateLabels[doc.status]}</span></div><h2 className="text-lg font-semibold">{doc.title}</h2><p className="mt-2 text-xs text-muted-foreground">{doc.course_name} · {doc.resource_type_name} · {doc.year}</p><p className="mt-4 line-clamp-3 flex-1 text-sm leading-7 text-muted-foreground">{doc.description || "暂未填写简介。"}</p>{mode !== "library" && <p className="mt-4 text-xs text-muted-foreground">{doc.status === "FAILED" ? `${stageLabels[doc.failed_stage ?? ""] ?? doc.failed_stage}：${doc.error_message}` : doc.status === "PROCESSING" ? stageLabels[doc.processing_stage ?? ""] : doc.review_reason || ""}</p>}<p className="mt-5 text-xs text-muted-foreground">Star {doc.star_count} · {doc.file_type.toUpperCase()} · {fileSize(doc.size_bytes)} · {doc.uploader_name}</p></Link>)}</div>}
    <div className="mt-7 flex justify-end gap-2"><Button variant="outline" disabled={!data || offset === 0} onClick={() => setOffset(offset-24)}>上一页</Button><Button variant="outline" disabled={!data || offset+24 >= data.total} onClick={() => setOffset(offset+24)}>下一页</Button></div>
  </div>;
}
export function ResourceList({mode}:{mode:"library"|"mine"|"admin"}) {
  const { user } = useAuth();
  const search = useSearchParams();
  const list = <List key={`${mode}:${search.toString()}`} mode={mode} />;
  if (mode === "library") return list;
  if (mode === "admin" && user && !user.permissions.some((p) => managementPermissions.includes(p))) return <p className="error" role="alert">没有资料管理权限。</p>;
  return <RequireAuth>{list}</RequireAuth>;
}
