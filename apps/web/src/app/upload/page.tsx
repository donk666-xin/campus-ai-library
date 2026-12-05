"use client";
import { useEffect, useRef, useState, type FormEvent } from "react";
import Link from "next/link";
import { UploadCloud } from "lucide-react";
import { RequireAuth } from "@/components/require-auth";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api, errorMessage, getCsrfToken } from "@/lib/api";
import { catalogOptions, type CatalogNode } from "@/lib/taxonomy";
import { fileSize, type Resource } from "@/lib/documents";

function Upload() {
  const [setup, setSetup] = useState<{ courses: CatalogNode[]; types: CatalogNode[]; max_bytes: number; extensions: string[] } | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState(0);
  const [uploaded, setUploaded] = useState<Resource | null>(null);
  const [retry, setRetry] = useState(0);
  const xhrRef = useRef<XMLHttpRequest | null>(null);
  useEffect(() => {
    let active = true;
    Promise.all([catalogOptions("/courses"), catalogOptions("/resource-types"), api<{max_bytes:number;extensions:string[]}>("/documents/upload-options")])
      .then(([courses, types, options]) => { if (active) { setSetup({ courses, types, ...options }); setError(""); } })
      .catch((err) => { if (active) setError(errorMessage(err)); });
    return () => { active = false; };
  }, [retry]);
  useEffect(() => () => { xhrRef.current?.abort(); }, []);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault(); if (!setup) return;
    const form = new FormData(e.currentTarget);
    const file = form.get("file");
    if (!(file instanceof File) || !file.size) { setError("请选择非空文件。"); return; }
    if (file.size > setup.max_bytes) { setError(`文件不能超过 ${fileSize(setup.max_bytes)}。`); return; }
    setBusy(true); setError(""); setUploaded(null); setProgress(0);
    try {
      const resource = await api<Resource>("/documents/uploads", {method:"POST",body:JSON.stringify({filename:file.name,mime_type:file.type || "application/octet-stream",course_id:form.get("course_id"),resource_type_id:form.get("resource_type_id"),year:Number(form.get("year")),description:form.get("description")})});
      const result = await new Promise<Resource>((resolve, reject) => {
        const xhr = new XMLHttpRequest(); xhrRef.current = xhr;
        xhr.open("PUT", `/api/v1/documents/uploads/${resource.id}/content`);
        xhr.setRequestHeader("X-CSRF-Token", getCsrfToken());
        xhr.setRequestHeader("Content-Type", file.type || "application/octet-stream");
        xhr.upload.onprogress = (event) => { if (event.lengthComputable) setProgress(Math.round(event.loaded / event.total * 100)); };
        xhr.onload = () => {
          let data: Resource & {detail?:string};
          try { data = JSON.parse(xhr.responseText); } catch { reject(new Error("上传响应异常，请查看我的上传。")); return; }
          if (xhr.status >= 200 && xhr.status < 300) resolve(data);
          else reject(new Error(data.detail || "上传失败，请查看我的上传。"));
        };
        xhr.onerror = () => reject(new Error("网络连接失败，请查看我的上传后重新上传。"));
        xhr.onabort = () => reject(new Error("上传已取消，可在我的上传中查看状态。"));
        xhr.timeout = 950000; xhr.ontimeout = () => reject(new Error("上传超时，请重新上传。"));
        xhr.send(file);
      });
      setUploaded(result); setProgress(100);
    } catch (err) { setError(errorMessage(err)); }
    finally { setBusy(false); xhrRef.current = null; }
  }
  return <div className="mx-auto max-w-2xl px-6 py-12">
    <p className="eyebrow">Share your knowledge</p><h1 className="page-title mt-3">上传资料</h1><p className="mt-4 text-sm leading-7 text-muted-foreground">选择文件和课程，补充资料类型与年份。资料处理完成后将交由管理员审核。</p>
    {error && <div className="error mt-5" role="alert">{error}{!setup && <Button variant="ghost" onClick={() => setRetry((r) => r + 1)}>重新连接</Button>}</div>}
    {uploaded ? <section className="panel mt-7 space-y-4 p-7"><h2 className="text-lg font-semibold">上传已接收</h2><p className="text-sm leading-7 text-muted-foreground">文件正在后台验证与处理，你可以离开此页面。在「我的上传」查看进度、失败原因及审核结果。</p><Button asChild><Link href={`/documents/${uploaded.id}?manage=1`}>查看处理状态</Link></Button><Button asChild variant="outline"><Link href="/me/documents">我的上传</Link></Button></section> : setup ? <form onSubmit={submit} className="panel mt-7 space-y-5 p-7"><fieldset disabled={busy} className="space-y-5">
      <label className="block rounded-lg border border-dashed border-primary/30 bg-primary/5 p-6"><UploadCloud className="mb-3 text-primary" size={26} /><span className="field-label">文件</span><Input className="h-auto py-3" name="file" type="file" required accept={setup.extensions.map((ext) => `.${ext}`).join(",")} /><span className="mt-3 block text-xs leading-6 text-muted-foreground">PDF、Office、文本、Markdown 和常见图片；最大 {fileSize(setup.max_bytes)}。</span></label>
      <label className="block"><span className="field-label">课程</span><select className="w-full" name="course_id" required defaultValue=""><option value="" disabled>请选择课程</option>{setup.courses.map((course) => <option key={course.id} value={course.id}>{course.name} · {course.code}</option>)}</select></label>
      <div className="grid gap-4 sm:grid-cols-2"><label><span className="field-label">资料类型</span><select className="w-full" name="resource_type_id" required defaultValue=""><option value="" disabled>请选择资料类型</option>{setup.types.map((type) => <option key={type.id} value={type.id}>{type.name}</option>)}</select></label><label><span className="field-label">年份</span><Input name="year" type="number" min={1900} max={2200} required defaultValue={new Date().getFullYear()} /></label></div>
      <label className="block"><span className="field-label">简介（可选）</span><textarea name="description" rows={3} maxLength={2000} className="w-full rounded-lg border border-border bg-white p-3" /></label>
      {!setup.courses.length && <p className="text-sm text-muted-foreground">尚无可选课程，请联系管理员配置课程。</p>}
      <Button type="submit" disabled={busy || !setup.courses.length || !setup.types.length}>{busy ? "上传中…" : "上传并提交审核"}</Button>
    </fieldset>{busy && <div role="status" className="space-y-2"><progress className="w-full accent-emerald-700" max={100} value={progress} /><p className="text-xs text-muted-foreground">{progress < 100 ? `文件发送 ${progress}%` : "文件已发送，正在确认接收…"}</p><Button type="button" variant="outline" onClick={() => xhrRef.current?.abort()}>取消上传</Button></div>}</form> : <p className="py-12 text-muted-foreground">正在加载上传配置…</p>}
  </div>;
}
export default function UploadPage() { return <RequireAuth permission="document.upload"><Upload /></RequireAuth>; }
