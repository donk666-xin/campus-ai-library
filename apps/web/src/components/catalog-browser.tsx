"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { ArrowUpRight, BookOpen, Building2, Layers3 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { api, errorMessage } from "@/lib/api";
import { catalogOptions, queryString, type CatalogConfig, type CatalogNode, type Page } from "@/lib/taxonomy";

export function CatalogBrowser({ kind }: { kind: "colleges" | "courses" }) {
  const search = useSearchParams();
  return <CatalogBrowserContent key={`${kind}:${search.toString()}`} kind={kind} />;
}

function CatalogBrowserContent({ kind }: { kind: "colleges" | "courses" }) {
  const search = useSearchParams();
  const [schoolId, setSchoolId] = useState(search.get("school_id") ?? "");
  const [collegeId, setCollegeId] = useState(search.get("college_id") ?? "");
  const [majorId, setMajorId] = useState(search.get("major_id") ?? "");
  const [offset, setOffset] = useState(0);
  const [retry, setRetry] = useState(0);
  const [setup, setSetup] = useState<{ config: CatalogConfig; schools: CatalogNode[] } | null>(null);
  const [setupError, setSetupError] = useState("");
  const [colleges, setColleges] = useState<{ key: string; items: CatalogNode[] }>({ key: "", items: [] });
  const [majors, setMajors] = useState<{ key: string; items: CatalogNode[] }>({ key: "", items: [] });
  const [result, setResult] = useState<{ key: string; page?: Page<CatalogNode>; error?: string }>({ key: "" });
  const [filterError, setFilterError] = useState("");
  const scopeSchool = setup?.config.single_school ? setup.config.default_school_id ?? "" : schoolId;
  const collegeKey = queryString({ school_id: scopeSchool });
  const majorKey = queryString({ school_id: scopeSchool, college_id: collegeId });
  const resultKey = queryString({ school_id: scopeSchool, college_id: kind === "courses" ? collegeId : "",
    major_id: kind === "courses" ? majorId : "", offset, limit: 24 });
  const ready = setup !== null;

  useEffect(() => {
    let active = true;
    Promise.all([api<CatalogConfig>("/catalog/settings"), catalogOptions("/schools")])
      .then(([config, schools]) => { if (active) { setSetup({ config, schools }); setSetupError(""); } })
      .catch((err) => { if (active) setSetupError(errorMessage(err)); });
    return () => { active = false; };
  }, [retry]);
  useEffect(() => {
    if (!ready || kind !== "courses") return;
    let active = true;
    Promise.all([catalogOptions(`/colleges?${collegeKey}`), catalogOptions(`/majors?${majorKey}`)])
      .then(([nextColleges, nextMajors]) => { if (active) {
        setColleges({ key: collegeKey, items: nextColleges }); setMajors({ key: majorKey, items: nextMajors }); setFilterError("");
      } }).catch((err) => { if (active) setFilterError(errorMessage(err)); });
    return () => { active = false; };
  }, [collegeKey, majorKey, kind, ready, retry]);
  useEffect(() => {
    if (!ready) return;
    let active = true;
    api<Page<CatalogNode>>(`/${kind}?${resultKey}`)
      .then((page) => { if (active) setResult({ key: resultKey, page }); })
      .catch((err) => { if (active) setResult({ key: resultKey, error: errorMessage(err) }); });
    return () => { active = false; };
  }, [kind, ready, resultKey, retry]);

  const current = result.key === resultKey ? result : null;
  const page = current?.page;
  const error = setupError || filterError || current?.error;
  const label = kind === "courses" ? "课程" : "学院";
  return <div className="mx-auto max-w-7xl px-6 py-12 lg:px-10">
    <p className="eyebrow">{kind === "courses" ? "Explore courses" : "Explore colleges"}</p>
    <div className="mt-3 flex flex-wrap items-center justify-between gap-4"><h1 className="page-title">{label}浏览</h1><Button asChild variant="outline"><Link href={kind === "courses" ? "/colleges" : "/courses"}>{kind === "courses" ? "按学院浏览" : "查看全部课程"}<ArrowUpRight size={15} /></Link></Button></div>
    <p className="mt-3 text-sm leading-7 text-muted-foreground">{kind === "courses" ? "沿着学院与专业，找到你的课程。公共课程可以关联多个专业。" : "从学院出发，了解专业与课程的关联。"}</p>
    {setup && <div className="panel my-8 flex flex-wrap items-end gap-4 p-5">
      {!setup.config.single_school && <label className="min-w-48 flex-1"><span className="field-label">学校</span><select className="w-full" aria-label="学校筛选" value={schoolId} onChange={(e) => { setSchoolId(e.target.value); setCollegeId(""); setMajorId(""); setOffset(0); }}><option value="">全部学校</option>{setup.schools.map((school) => <option key={school.id} value={school.id}>{school.name}</option>)}</select></label>}
      {kind === "courses" && <>
        <label className="min-w-48 flex-1"><span className="field-label">学院</span><select aria-label="学院筛选" className="w-full" value={collegeId} onChange={(e) => { setCollegeId(e.target.value); setMajorId(""); setOffset(0); }}><option value="">全部学院</option>{(colleges.key === collegeKey ? colleges.items : []).map((college) => <option key={college.id} value={college.id}>{college.name}{!setup.config.single_school && !scopeSchool ? ` · ${setup.schools.find((s) => s.id === college.school_id)?.name ?? ""}` : ""}</option>)}</select></label>
        <label className="min-w-48 flex-1"><span className="field-label">专业</span><select aria-label="专业筛选" className="w-full" value={majorId} onChange={(e) => { setMajorId(e.target.value); setOffset(0); }}><option value="">全部专业</option>{(majors.key === majorKey ? majors.items : []).map((major) => <option key={major.id} value={major.id}>{major.name} · {major.code}</option>)}</select></label>
      </>}
      {kind === "colleges" && setup.config.single_school && <p className="text-sm text-muted-foreground">所有已开放学院</p>}
      {(schoolId || collegeId || majorId) && <Button variant="ghost" onClick={() => { setSchoolId(""); setCollegeId(""); setMajorId(""); setOffset(0); }}>清除筛选</Button>}
      <span className="pb-2 text-xs text-muted-foreground">{page ? `${page.total} ${kind === "courses" ? "门课程" : "个学院"}` : "加载中…"}</span>
    </div>}
    {error ? <div className="space-y-3"><p className="error" role="alert">{error}</p><Button variant="outline" onClick={() => setRetry(retry + 1)}>重试</Button></div> : !page ? <p className="py-16 text-center text-muted-foreground" role="status">正在加载{label}…</p> : !page.items.length ? <div className="panel py-16 text-center"><Layers3 className="mx-auto mb-4 text-muted-foreground" size={30} /><h2 className="font-semibold">暂无符合条件的{label}</h2><p className="mt-3 text-sm text-muted-foreground">可以调整筛选条件，或等待管理员补充课程体系。</p></div> : <>
      <div className="grid gap-5 md:grid-cols-2 xl:grid-cols-3">{page.items.map((item) => <Link href={`/${kind}/${item.id}`} key={item.id} className="panel group flex flex-col p-6 transition hover:border-primary/50 hover:shadow-sm"><div className="mb-5 flex items-center justify-between">{kind === "courses" ? <BookOpen className="text-primary" size={22} /> : <Building2 className="text-primary" size={22} />}<span className="badge">{item.code}</span></div><h2 className="text-lg font-semibold group-hover:text-primary">{item.name}</h2>{!setup?.config.single_school && <p className="mt-2 text-xs text-muted-foreground">{setup?.schools.find((s) => s.id === item.school_id)?.name}</p>}<p className="mt-4 line-clamp-3 flex-1 text-sm leading-7 text-muted-foreground">{item.description || (kind === "courses" ? "了解这门课程及其关联专业。" : "浏览学院内的专业与相关课程。")}</p><span className="mt-6 flex items-center gap-2 text-xs font-medium text-primary">{kind === "courses" ? "课程详情" : "进入学院"}<ArrowUpRight size={14} /></span></Link>)}</div>
      <div className="mt-7 flex items-center justify-between text-xs text-muted-foreground"><span>第 {Math.floor(offset / 24) + 1} 页 · 共 {page.total} 项</span><div className="flex gap-2"><Button variant="outline" disabled={offset === 0} onClick={() => setOffset(offset - 24)}>上一页</Button><Button variant="outline" disabled={offset + 24 >= page.total} onClick={() => setOffset(offset + 24)}>下一页</Button></div></div>
    </>}
  </div>;
}
