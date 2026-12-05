"use client";
import { useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { api, errorMessage } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";
import { RequireAuth } from "@/components/require-auth";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { catalogOptions, type CatalogNode } from "@/lib/taxonomy";
import { fileSize, managementPermissions, stateLabels, stageLabels, type Resource } from "@/lib/documents";

import { TipPanel } from "@/components/tips";
import { StarButton } from "@/components/star-button";
import { MatchedLocation } from "@/components/matched-location";

type Preview = {items:{id:string;title:string;page_number:number|null;text:string}[];has_more:boolean};
function Metadata({doc,saved}:{doc:Resource;saved:()=>void}) {
  const [options,setOptions] = useState<{courses:CatalogNode[];types:CatalogNode[]}|null>(null);
  const [error,setError] = useState("");
  const [busy,setBusy] = useState(false);
  useEffect(() => { let active = true; Promise.all([catalogOptions("/courses"),catalogOptions("/resource-types")]).then(([courses,types]) => {if(active)setOptions({courses,types});}).catch((err) => {if(active)setError(errorMessage(err));}); return () => {active=false;}; }, []);
  async function submit(e:FormEvent<HTMLFormElement>) {
    e.preventDefault(); setBusy(true); setError(""); const values = new FormData(e.currentTarget);
    try { await api(`/documents/${doc.id}`,{method:"PATCH",body:JSON.stringify({title:values.get("title"),course_id:values.get("course_id"),resource_type_id:values.get("resource_type_id"),year:Number(values.get("year")),description:values.get("description"),tags:String(values.get("tags")??"").split(/[,，]/).map((t)=>t.trim()).filter(Boolean),keywords:String(values.get("keywords")??"").split(/[,，]/).map((t)=>t.trim()).filter(Boolean)})}); saved(); }
    catch(err) {setError(errorMessage(err));} finally {setBusy(false);}
  }
  return <form onSubmit={submit} className="panel mt-6 space-y-4 p-6"><h2 className="font-semibold">编辑资料信息</h2>{doc.status === "PUBLISHED" && <p className="text-sm text-muted-foreground">保存后资料将重新进入待审核状态，通过审核后再次公开。</p>}{error && <p className="error" role="alert">{error}</p>}<fieldset disabled={busy || !options} className="space-y-4"><label className="block"><span className="field-label">标题</span><Input name="title" required maxLength={200} defaultValue={doc.title} /></label><div className="grid gap-4 sm:grid-cols-2"><label><span className="field-label">课程</span><select name="course_id" className="w-full" required defaultValue={doc.course_id}>{!options?.courses.some((c)=>c.id===doc.course_id) && <option value={doc.course_id}>{doc.course_name}（当前不可选）</option>}{options?.courses.map((c)=><option key={c.id} value={c.id}>{c.name} · {c.code}</option>)}</select></label><label><span className="field-label">资料类型</span><select name="resource_type_id" className="w-full" required defaultValue={doc.resource_type_id}>{!options?.types.some((t)=>t.id===doc.resource_type_id) && <option value={doc.resource_type_id}>{doc.resource_type_name}（当前不可选）</option>}{options?.types.map((t)=><option key={t.id} value={t.id}>{t.name}</option>)}</select></label></div><label className="block"><span className="field-label">年份</span><Input type="number" name="year" min={1900} max={2200} required defaultValue={doc.year} /></label><label className="block"><span className="field-label">简介</span><textarea name="description" rows={3} maxLength={2000} className="w-full rounded-lg border border-border p-3" defaultValue={doc.description} /></label><label className="block"><span className="field-label">Tags（逗号分隔，最多 20 个）</span><Input name="tags" defaultValue={doc.tags.join(", ")} /></label><label className="block"><span className="field-label">Keywords（逗号分隔，最多 20 个）</span><Input name="keywords" defaultValue={doc.keywords.join(", ")} /></label><Button type="submit" disabled={busy || !options}>保存资料信息</Button></fieldset></form>;
}

function Detail({id,manage}:{id:string;manage:boolean}) {
  const {user} = useAuth();
  const search = useSearchParams();
  const [doc,setDoc] = useState<Resource|null>(null);
  const [preview,setPreview] = useState<Preview|null>(null);
  const [offset,setOffset] = useState(0);
  const [revision,setRevision] = useState(0);
  const [error,setError] = useState("");
  const [previewError,setPreviewError] = useState("");
  const [notice,setNotice] = useState("");
  const [editing,setEditing] = useState(false);
  const [reason,setReason] = useState("");
  const [busy,setBusy] = useState(false);
  useEffect(() => {
    let active=true; api<Resource>(`/documents/${id}${manage?"/manage":""}`).then((doc)=>{if(active){setDoc(doc);setError("");}}).catch((err)=>{if(active)setError(errorMessage(err));}); return ()=>{active=false;};
  }, [id,manage,revision]);
  const waiting = doc && ["UPLOADING","PROCESSING"].includes(doc.status);
  useEffect(()=>{if(!waiting)return;const timer=setInterval(()=>setRevision((r)=>r+1),3000);return ()=>clearInterval(timer);},[waiting]);
  useEffect(()=>{
    if(!user || !doc || waiting)return;let active=true;
    api<Preview>(`/documents/${id}/preview?offset=${offset}&limit=10`).then((value)=>{if(active){setPreview(value);setPreviewError("");}}).catch((err)=>{if(active)setPreviewError(errorMessage(err));});return ()=>{active=false;};
  },[id,user,doc,waiting,offset]);
  async function action(path:string,body?:unknown) {
    setBusy(true);setError("");setNotice("");
    try{await api(`/documents/${id}/${path}`,{method:"POST",...(body?{body:JSON.stringify(body)}:{})});setNotice("操作已保存。");setRevision((r)=>r+1);}catch(err){setError(errorMessage(err));}finally{setBusy(false);}
  }
  if(!doc)return <div className="mx-auto max-w-4xl px-6 py-12">{error?<p className="error" role="alert">{error}</p>:<p>正在加载资料…</p>}<Button className="mt-4" variant="outline" onClick={()=>setRevision((r)=>r+1)}>重新加载</Button></div>;
  const canManage = user && (doc.uploader_id===user.id || user.permissions.some((p)=>managementPermissions.includes(p)));
  return <div className="mx-auto max-w-5xl px-6 py-12"><Link href={manage?"/me/documents":"/documents"} className="text-sm text-primary">← 返回{manage?"我的上传":"资料库"}</Link><section className="panel mt-6 p-7"><div className="flex flex-wrap items-center gap-3"><span className="badge">{stateLabels[doc.status]}</span><span className="text-xs text-muted-foreground">{doc.course_name} · {doc.resource_type_name} · {doc.year}</span></div><h1 className="page-title mt-5">{doc.title}</h1>{doc.file_type === "pdf" && doc.processing_stage === "READY" && <Button asChild className="mt-4"><Link href={`/documents/${id}/read`}>在线阅读 PDF</Link></Button>}<p className="mt-4 whitespace-pre-wrap text-sm leading-8 text-muted-foreground">{doc.description || "暂未填写简介。"}</p><div className="mt-4 flex flex-wrap gap-2">{doc.tags.map((tag)=><span className="badge" key={tag}>{tag}</span>)}</div><p className="mt-5 text-xs leading-7 text-muted-foreground">{doc.uploader_name} · {new Date(doc.created_at).toLocaleString("zh-CN")} · {doc.file_type.toUpperCase()} · {fileSize(doc.size_bytes)}</p>
      <div className="mt-5 flex flex-wrap gap-3">{doc.status === "PUBLISHED" ? <StarButton id={id} count={doc.star_count} /> : <span className="badge">Star · {doc.star_count}</span>}{user && (doc.status==="PUBLISHED" || doc.processing_stage==="READY") && <><Button asChild><a href={`/api/v1/documents/${id}/file`} target="_blank" rel="noreferrer">免费下载</a></Button>{["pdf","png","jpg","jpeg","webp","gif","bmp","tif","tiff"].includes(doc.file_type) && <Button asChild variant="outline"><a href={`/api/v1/documents/${id}/file?download=false`} target="_blank" rel="noreferrer">打开文件预览</a></Button>}</>}{!user && <Button asChild><Link href="/login">登录后免费预览与下载</Link></Button>}{canManage && !manage && <Button asChild variant="outline"><Link href={`/documents/${id}?manage=1`}>管理资料</Link></Button>}{manage && doc.can_edit && !waiting && <Button variant="outline" onClick={()=>setEditing(!editing)}>{editing?"关闭编辑":"编辑资料信息"}</Button>}</div></section>
    {doc.status === "PUBLISHED" && <TipPanel key={`${id}:${user?.id}`} resourceId={id} uploaderId={doc.uploader_id} />}
    {search.get("chunk_id") && <MatchedLocation key={`${id}:${search.get("chunk_id")}`} id={id} chunkId={search.get("chunk_id")!} fileType={doc.file_type} />}
    {error && <p className="error mt-5" role="alert">{error}</p>}{notice && <p className="success mt-5" role="status">{notice}</p>}
    {manage && <section className="panel mt-6 space-y-3 p-6" aria-label="处理状态"><h2 className="font-semibold">{stateLabels[doc.status]} · {stageLabels[doc.processing_stage??""]??doc.processing_stage}</h2>{waiting && <p className="text-sm text-muted-foreground">正在后台处理，页面会自动更新。你可以稍后从我的上传查看结果。</p>}{doc.status==="FAILED" && <><p className="error" role="alert">{stageLabels[doc.failed_stage??""]}：{doc.error_message}（{doc.error_code}）</p>{doc.retryable?<Button disabled={busy} onClick={()=>void action("retry")}>重试处理</Button>:<Button asChild variant="outline"><Link href="/upload">重新上传文件</Link></Button>}</>}{doc.review_reason && <p className="text-sm leading-7">审核说明：{doc.review_reason}</p>}{doc.can_review && doc.status==="PENDING_REVIEW" && <div className="space-y-3 border-t border-border pt-4"><label className="block"><span className="field-label">审核说明（拒绝时必填）</span><textarea aria-label="审核说明" maxLength={1000} rows={3} value={reason} onChange={(e)=>setReason(e.target.value)} className="w-full rounded-lg border border-border p-3" /></label><div className="flex gap-3"><Button disabled={busy} onClick={()=>void action("review",{decision:"approve",reason})}>通过并发布</Button><Button variant="destructive" disabled={busy || !reason.trim()} onClick={()=>void action("review",{decision:"reject",reason})}>拒绝</Button></div></div>}</section>}
    {manage && editing && doc.can_edit && <Metadata key={doc.updated_at} doc={doc} saved={()=>{setEditing(false);setNotice("资料信息已保存，发布需要审核。");setRevision((r)=>r+1);}} />}
    <section className="mt-9"><h2 className="mb-4 text-lg font-semibold">内容预览</h2>{previewError && <p className="error" role="alert">{previewError}</p>}{waiting?<p className="text-sm text-muted-foreground">文件处理完成后提供内容预览。</p>:!user?<p className="text-sm text-muted-foreground">登录后可以查看提取文本，打开文件或免费下载。</p>:!preview?.items.length?<p className="panel p-6 text-sm text-muted-foreground">暂无可预览的文本。</p>:<div className="space-y-5">{preview.items.map((section)=><article className="panel p-6" key={section.id}><h3 className="font-medium">{section.title}</h3><pre className="mt-4 whitespace-pre-wrap break-words font-sans text-sm leading-8 text-muted-foreground">{section.text}</pre></article>)}<div className="flex justify-end gap-2"><Button variant="outline" disabled={offset===0} onClick={()=>setOffset(offset-10)}>上一组</Button><Button variant="outline" disabled={!preview.has_more} onClick={()=>setOffset(offset+10)}>下一组</Button></div></div>}</section>
  </div>;
}
export function ResourceDetail({id}:{id:string}) {const search=useSearchParams();const manage=search.get("manage")==="1";const detail=<Detail key={`${id}:${manage}`} id={id} manage={manage} />;return manage?<RequireAuth>{detail}</RequireAuth>:detail;}
