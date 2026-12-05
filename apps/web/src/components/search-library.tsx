"use client";
import { useEffect, useState, type FormEvent } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import { BookOpen, Search } from "lucide-react";
import { api, errorMessage } from "@/lib/api";
import { catalogOptions, type CatalogNode, type Page } from "@/lib/taxonomy";
import { fileSize, type Resource } from "@/lib/documents";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { RequireAuth } from "@/components/require-auth";
import { StarButton } from "@/components/star-button";

type Mode = "library" | "popular" | "starred";
type Result = Resource & {matched_snippet: string; page_number: number | null; chunk_id: string | null; recent_star_count: number};
type Person = {id: string; name: string};

async function uploaderOptions() {
  const people: Person[] = [];
  for (let offset = 0; ; offset += 100) {
    const page = await api<{items: Person[]; has_more: boolean}>(`/search/uploaders?offset=${offset}`);
    people.push(...page.items);
    if (!page.has_more) return people;
  }
}

function SearchResults({ mode }: { mode: Mode }) {
  const params = useSearchParams();
  const router = useRouter();
  const [options, setOptions] = useState<{courses: CatalogNode[]; types: CatalogNode[]; uploaders: Person[]} | null>(null);
  const [result, setResult] = useState<{key: string; data: Page<Result>} | null>(null);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const offset = Math.max(0, Number(params.get("offset")) || 0);
  const query = new URLSearchParams();
  if (mode === "library") {
    for (const field of ["q", "course_id", "resource_type_id", "year", "file_type", "uploader_id", "sort"]) {
      if (params.get(field)) query.set(field, params.get(field)!);
    }
  }
  if (mode === "popular") query.set("mode", params.get("mode") === "stars" ? "stars" : "recent");
  query.set("offset", String(offset)); query.set("limit", "24");
  const endpoint = mode === "library" ? "/search" : mode === "popular" ? "/documents/popular" : "/users/me/starred";
  const key = `${endpoint}?${query}`;
  const data = result?.key === key ? result.data : null;
  useEffect(() => {
    let active = true;
    api<Page<Result>>(key).then((value) => { if (active) { setResult({key, data: value}); setError(""); } })
      .catch((err) => { if (active) setError(errorMessage(err)); });
    return () => { active = false; };
  }, [key, revision]);
  useEffect(() => {
    if (mode !== "library") return;
    let active = true;
    Promise.all([catalogOptions("/courses"), catalogOptions("/resource-types"), uploaderOptions()])
      .then(([courses, types, uploaders]) => { if (active) setOptions({courses, types, uploaders}); })
      .catch((err) => { if (active) setError(errorMessage(err)); });
    return () => { active = false; };
  }, [mode]);
  const path = mode === "library" ? "/documents" : mode === "popular" ? "/popular" : "/me/starred";
  function page(next: number) {
    const updated = new URLSearchParams(params); updated.set("offset", String(next));
    router.push(`${path}?${updated}`);
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); const updated = new URLSearchParams();
    new FormData(event.currentTarget).forEach((value, name) => { if (String(value).trim()) updated.set(name, String(value).trim()); });
    router.push(`/documents?${updated}`);
  }
  return <div className="mx-auto max-w-7xl px-6 py-12 lg:px-10">
    <p className="eyebrow">{mode === "starred" ? "Starred Resources" : "Campus resources"}</p>
    <h1 className="page-title mt-3">{mode === "library" ? "搜索校园资料" : mode === "popular" ? "热门资料" : "我的 Star 收藏"}</h1>
    <p className="mt-4 text-sm leading-7 text-muted-foreground">{mode === "library" ? "搜索标题、课程、标签、关键词、简介和正文，找到需要的学习资料。" : mode === "popular" ? "学生用 Star 收藏与认可的资料。最近热门按近 30 天新增且仍保留的 Star 排序。" : "Star 同时代表收藏与认可。未发布或不可见的资料会暂时隐藏。"}</p>
    {mode === "library" && <form onSubmit={submit} key={params.toString()} className="panel mt-7 space-y-5 p-5">
      <div className="flex gap-3"><Input aria-label="搜索资料" name="q" maxLength={200} placeholder="课程、知识点或资料标题…" defaultValue={params.get("q") ?? ""} /><Button type="submit"><Search size={17} />搜索</Button></div>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <label><span className="field-label">课程</span><select key={`course_id:${Boolean(options)}`} name="course_id" className="w-full" defaultValue={params.get("course_id") ?? ""}><option value="">全部课程</option>{options?.courses.map((c) => <option key={c.id} value={c.id}>{c.name} · {c.code}</option>)}</select></label>
        <label><span className="field-label">资料类型</span><select key={`resource_type_id:${Boolean(options)}`} name="resource_type_id" className="w-full" defaultValue={params.get("resource_type_id") ?? ""}><option value="">全部类型</option>{options?.types.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</select></label>
        <label><span className="field-label">年份</span><Input name="year" type="number" min={1900} max={2200} placeholder="全部年份" defaultValue={params.get("year") ?? ""} /></label>
        <label><span className="field-label">文件格式</span><select name="file_type" className="w-full" defaultValue={params.get("file_type") ?? ""}><option value="">全部格式</option>{["pdf","docx","pptx","xlsx","txt","md","markdown","png","jpg","jpeg","gif","webp","bmp","tif","tiff"].map((f) => <option key={f} value={f}>{f.toUpperCase()}</option>)}</select></label>
        <label><span className="field-label">上传者</span><select key={`uploader_id:${Boolean(options)}`} name="uploader_id" className="w-full" defaultValue={params.get("uploader_id") ?? ""}><option value="">全部上传者</option>{options?.uploaders.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}</select></label>
        <label><span className="field-label">排序</span><select name="sort" className="w-full" defaultValue={params.get("sort") ?? "relevance"}><option value="relevance">相关性优先</option><option value="stars">Star 最多</option><option value="newest">最新上传</option></select></label>
      </div><Link className="text-sm text-primary" href="/documents">清除筛选</Link>
    </form>}
    {mode === "popular" && <div className="mt-7 flex gap-3"><Button asChild variant={params.get("mode") !== "stars" ? "default" : "outline"}><Link href="/popular?mode=recent">最近热门 · 30 天</Link></Button><Button asChild variant={params.get("mode") === "stars" ? "default" : "outline"}><Link href="/popular?mode=stars">Star 最多</Link></Button></div>}
    <div className="my-6 flex items-center gap-3"><span className="text-sm text-muted-foreground">{data?.total ?? "…"} 份资料</span><Button variant="ghost" size="sm" onClick={() => setRevision((r) => r + 1)}>刷新</Button></div>
    {error && <p className="error mb-5" role="alert">{error}</p>}
    {!data ? <p className="py-12 text-muted-foreground">正在加载…</p> : !data.items.length ? <p className="panel p-12 text-center text-muted-foreground">{mode === "starred" ? "暂时没有可见的收藏，浏览资料后点击 Star 即可收藏。" : "没有找到资料，可以尝试更短的关键词或减少筛选条件。"}</p> : <div className="grid gap-5 md:grid-cols-2 xl:grid-cols-3">
      {data.items.map((doc) => {
        const href = `/documents/${doc.id}${doc.chunk_id && doc.file_type === "pdf" ? `/read?chunk_id=${doc.chunk_id}` : doc.chunk_id ? `?chunk_id=${doc.chunk_id}#matched-content` : ""}`;
        return <article key={doc.id} className="panel flex flex-col p-6">
          <div className="mb-4 flex items-center justify-between"><BookOpen className="text-primary" size={22} /><span className="badge">{doc.resource_type_name}</span></div>
          <Link href={href} className="hover:text-primary"><h2 className="text-lg font-semibold">{doc.title}</h2></Link>
          <p className="mt-2 text-xs text-muted-foreground">{doc.course_name} · {doc.year} · {doc.uploader_name}</p>
          <p className="mt-4 line-clamp-4 flex-1 whitespace-pre-wrap text-sm leading-7 text-muted-foreground">{doc.matched_snippet || doc.description || "暂未填写简介。"}</p>
          {doc.chunk_id && <Link href={href} className="mt-3 text-sm text-primary">{doc.page_number ? `查看正文命中 · 第 ${doc.page_number} 页` : "定位正文命中"} →</Link>}
          <p className="mt-4 text-xs text-muted-foreground">{doc.file_type.toUpperCase()} · {fileSize(doc.size_bytes)}{mode === "popular" && params.get("mode") !== "stars" ? ` · 近 30 天 ${doc.recent_star_count} Star` : ""}</p>
          <div className="mt-5"><StarButton id={doc.id} count={doc.star_count} changed={() => setRevision((r) => r + 1)} /></div>
        </article>;
      })}
    </div>}
    <div className="mt-7 flex justify-end gap-2"><Button variant="outline" disabled={offset === 0} onClick={() => page(Math.max(0, offset - 24))}>上一页</Button><Button variant="outline" disabled={!data || offset + 24 >= data.total} onClick={() => page(offset + 24)}>下一页</Button></div>
  </div>;
}
export function SearchLibrary({ mode = "library" }: { mode?: Mode }) {
  const content = <SearchResults mode={mode} />;
  return mode === "starred" ? <RequireAuth>{content}</RequireAuth> : content;
}
