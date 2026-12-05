"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowLeft, ArrowUpRight, BookOpen } from "lucide-react";
import { Button } from "@/components/ui/button";
import { api, errorMessage } from "@/lib/api";
import { catalogOptions, queryString, type CatalogConfig, type CollegeDetail, type CourseDetail, type CatalogNode } from "@/lib/taxonomy";

export function CatalogDetail({ kind, id }: { kind: "courses" | "colleges"; id: string }) {
  const [retry, setRetry] = useState(0);
  const [state, setState] = useState<{ item: CourseDetail | CollegeDetail; config: CatalogConfig; majors: CatalogNode[] } | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    Promise.all([
      api<CourseDetail | CollegeDetail>(`/${kind}/${id}`), api<CatalogConfig>("/catalog/settings"),
      kind === "colleges" ? catalogOptions(`/majors?college_id=${id}`) : Promise.resolve([]),
    ]).then(([item, config, majors]) => { if (active) { setState({ item, config, majors }); setError(""); } })
      .catch((err) => { if (active) setError(errorMessage(err)); });
    return () => { active = false; };
  }, [kind, id, retry]);
  const back = <Link href={`/${kind}`} className="inline-flex items-center gap-2 text-sm text-primary"><ArrowLeft size={15} />返回{kind === "courses" ? "课程" : "学院"}浏览</Link>;
  if (error) return <div className="mx-auto max-w-4xl space-y-6 px-6 py-14">{back}<p className="error" role="alert">{error}</p><Button onClick={() => setRetry(retry + 1)} variant="outline">重新加载</Button></div>;
  if (!state) return <p role="status" className="p-16 text-center text-muted-foreground">正在加载详情…</p>;
  const { item, config } = state;
  const majors = "majors" in item ? item.majors : state.majors;
  return <div className="mx-auto max-w-5xl px-6 py-12">{back}<section className="panel mt-7 p-7 sm:p-10"><div className="mb-5 flex flex-wrap items-center gap-3"><span className="badge">{item.code}</span>{!config.single_school && <span className="text-xs text-muted-foreground">{item.school_name}</span>}</div><h1 className="page-title">{item.name}</h1><p className="mt-5 whitespace-pre-wrap text-sm leading-8 text-muted-foreground">{item.description || "暂未填写简介。"}</p></section>
    <section className="mt-10"><div className="mb-5 flex flex-wrap items-center justify-between gap-3"><h2 className="text-lg font-semibold">{kind === "courses" ? "关联专业" : "学院专业"}</h2>{kind === "colleges" && <Button asChild variant="outline"><Link href={`/courses?${queryString({ school_id: item.school_id, college_id: item.id })}`}>查看学院课程<ArrowUpRight size={15} /></Link></Button>}</div>
      {!majors.length ? <p className="panel p-6 text-sm text-muted-foreground">{kind === "courses" ? "尚未关联可见专业，可从学校课程列表找到此课程。" : "学院尚未配置专业。"}</p> : <div className="grid gap-4 sm:grid-cols-2">{majors.map((major) => <Link className="panel p-5 hover:border-primary/50" key={major.id} href={`/courses?${queryString({ school_id: major.school_id, college_id: major.college_id, major_id: major.id })}`}><h3 className="font-medium">{major.name}</h3><p className="mt-2 text-xs text-muted-foreground">{major.code}{"college_name" in major ? ` · ${String(major.college_name)}` : ""}</p><span className="mt-4 inline-flex items-center gap-1 text-xs text-primary">浏览专业课程<ArrowUpRight size={13} /></span></Link>)}</div>}
    </section>
    {kind === "courses" && <section className="panel mt-10 flex gap-4 p-7"><BookOpen className="shrink-0 text-primary" size={24} /><div><h2 className="font-semibold">课程资料</h2><p className="mt-2 text-sm leading-7 text-muted-foreground">查看这门课程已经审核发布的学习资料。</p><Button asChild className="mt-4" variant="outline"><Link href={`/documents?course_id=${item.id}`}>浏览课程资料<ArrowUpRight size={15} /></Link></Button></div></section>}
  </div>;
}
