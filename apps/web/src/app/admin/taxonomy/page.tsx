"use client";
import { useEffect, useState, type FormEvent } from "react";
import { Plus, Pencil, X } from "lucide-react";
import { RequireAuth } from "@/components/require-auth";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api, errorMessage } from "@/lib/api";
import { catalogKinds, catalogOptions, type CatalogConfig, type CatalogKind, type CatalogNode, type Page } from "@/lib/taxonomy";
import { cn } from "@/lib/utils";

type Options = { schools: CatalogNode[]; colleges: CatalogNode[]; majors: CatalogNode[] };
const endpoint = "/admin/taxonomy";

function SettingsForm({ config, schools, saved }: { config: CatalogConfig; schools: CatalogNode[]; saved: () => void }) {
  const [single, setSingle] = useState(config.single_school);
  const [school, setSchool] = useState(config.default_school_id ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(e: FormEvent) {
    e.preventDefault(); setBusy(true); setError("");
    try {
      await api(`${endpoint}/settings`, { method: "PUT", body: JSON.stringify({ single_school: single, default_school_id: school || null }) });
      saved();
    } catch (err) { setError(errorMessage(err)); }
    finally { setBusy(false); }
  }
  return <form onSubmit={submit} className="panel space-y-4 p-5">
    <h2 className="font-semibold">学校展示方式</h2>
    <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={single} onChange={(e) => setSingle(e.target.checked)} />单校模式：浏览页隐藏学校层，仅展示选定学校</label>
    <div className="flex flex-wrap items-end gap-3"><label className="space-y-2 text-sm"><span className="block">默认学校</span><select aria-label="默认学校" required={single} value={school} onChange={(e) => setSchool(e.target.value)}><option value="">未选择</option>{schools.filter((s) => s.is_active || s.id === school).map((s) => <option key={s.id} value={s.id}>{s.name}{!s.is_active && "（已停用）"}</option>)}</select></label><Button type="submit" variant="outline" disabled={busy}>保存展示设置</Button></div>
    {error && <p className="error" role="alert">{error}</p>}
  </form>;
}

function Editor({ kind, item, options, saved, cancel }: { kind: CatalogKind; item: CatalogNode | null; options: Options; saved: () => void; cancel: () => void }) {
  const [school, setSchool] = useState(item?.school_id ?? "");
  const [college, setCollege] = useState(item?.college_id ?? "");
  const [majors, setMajors] = useState<string[]>(item?.major_ids ?? []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const label = catalogKinds.find((k) => k.value === kind)!.label;
  const collegeName = (id?: string) => options.colleges.find((c) => c.id === id)?.name ?? "";
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault(); setError(""); setBusy(true);
    const fields = new FormData(e.currentTarget);
    const body: Record<string, unknown> = {
      name: fields.get("name"), code: fields.get("code"), description: fields.get("description"),
      sort_order: Number(fields.get("sort_order")), is_active: fields.has("is_active"),
    };
    if (!item && (kind === "colleges" || kind === "courses")) body.school_id = school;
    if (!item && kind === "majors") body.college_id = college;
    if (kind === "courses") body.major_ids = majors;
    try {
      await api(`${endpoint}/${kind}${item ? `/${item.id}` : ""}`, { method: item ? "PATCH" : "POST", body: JSON.stringify(body) });
      saved();
    } catch (err) { setError(errorMessage(err)); }
    finally { setBusy(false); }
  }
  return <form className="panel mt-6 space-y-5 p-6" onSubmit={submit} aria-label={`${item ? "编辑" : "新增"}${label}`}>
    <div className="flex items-center justify-between"><h2 className="text-lg font-semibold">{item ? "编辑" : "新增"}{label}</h2><Button variant="ghost" type="button" onClick={cancel} disabled={busy} aria-label="关闭编辑"><X size={17} /></Button></div>
    <fieldset disabled={busy} className="space-y-5">
      <div className="grid gap-4 sm:grid-cols-2"><label className="space-y-2 text-sm"><span>名称</span><Input name="name" required maxLength={120} defaultValue={item?.name ?? ""} /></label><label className="space-y-2 text-sm"><span>编码</span><Input name="code" required maxLength={40} pattern={"[A-Za-z0-9][A-Za-z0-9_\\-]*"} title="以英文或数字开头，可包含下划线和短横线" defaultValue={item?.code ?? ""} /><span className="block text-xs text-muted-foreground">以英文或数字开头，可包含下划线和短横线；保存为大写。</span></label></div>
      {(kind === "colleges" || kind === "courses") && <label className="block space-y-2 text-sm"><span>所属学校{item && "（不可变更）"}</span><select className="block w-full" aria-label="所属学校" required disabled={!!item} value={school} onChange={(e) => { setSchool(e.target.value); setMajors([]); }}><option value="">请选择学校</option>{options.schools.filter((s) => s.is_active || s.id === school).map((s) => <option key={s.id} value={s.id}>{s.name}{!s.is_active && "（已停用）"}</option>)}</select></label>}
      {kind === "majors" && <label className="block space-y-2 text-sm"><span>所属学院{item && "（不可变更）"}</span><select className="block w-full" aria-label="所属学院" required disabled={!!item} value={college} onChange={(e) => setCollege(e.target.value)}><option value="">请选择学院</option>{options.colleges.filter((c) => (c.is_active && options.schools.some((s) => s.id === c.school_id && s.is_active)) || c.id === college).map((c) => <option key={c.id} value={c.id}>{options.schools.find((s) => s.id === c.school_id)?.name} / {c.name}{!c.is_active && "（已停用）"}</option>)}</select></label>}
      {kind === "courses" && <div><p className="mb-2 text-sm">关联专业（可多选，可留空作为全校公共课程）</p><div className="grid max-h-64 gap-2 overflow-y-auto rounded-lg border border-border p-3 sm:grid-cols-2">{options.majors.filter((m) => m.school_id === school).map((m) => {
        const active = m.is_active && options.colleges.some((c) => c.id === m.college_id && c.is_active) && options.schools.some((s) => s.id === school && s.is_active);
        return <label key={m.id} className="flex items-start gap-2 text-sm"><input type="checkbox" aria-label={`${collegeName(m.college_id)} / ${m.name}`} className="mt-1" checked={majors.includes(m.id)} disabled={!active && !majors.includes(m.id)} onChange={(e) => setMajors(e.target.checked ? [...majors, m.id] : majors.filter((id) => id !== m.id))} /><span>{m.name}<span className="block text-xs text-muted-foreground">{collegeName(m.college_id)}{!active && " · 当前不可见，已有关系可保留或移除"}</span></span></label>;
      })}{!options.majors.some((m) => m.school_id === school) && <p className="text-sm text-muted-foreground">该学校暂无专业，可先保存课程。</p>}</div></div>}
      <label className="block space-y-2 text-sm"><span>简介（可选）</span><textarea className="w-full rounded-lg border border-border bg-white p-3" name="description" rows={3} maxLength={2000} defaultValue={item?.description ?? ""} /></label>
      <div className="flex flex-wrap items-center gap-5"><label className="flex items-center gap-2 text-sm">展示顺序<Input className="w-24" name="sort_order" type="number" min={0} max={10000} required defaultValue={item?.sort_order ?? 0} /></label><label className="flex items-center gap-2 text-sm"><input type="checkbox" name="is_active" defaultChecked={item?.is_active ?? true} />启用</label></div>
      <p className="text-xs leading-6 text-muted-foreground">停用后不在浏览页展示。已有下级分类或专业关联的记录不能直接删除。</p>
      {error && <p className="error" role="alert">{error}</p>}
      <div className="flex gap-2"><Button type="submit" disabled={busy}>保存{label}</Button><Button type="button" variant="outline" onClick={cancel} disabled={busy}>取消</Button></div>
    </fieldset>
  </form>;
}

function Taxonomy() {
  const [kind, setKind] = useState<CatalogKind>("schools");
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [setup, setSetup] = useState<{ options: Options; config: CatalogConfig } | null>(null);
  const [result, setResult] = useState<{ key: string; data: Page<CatalogNode> } | null>(null);
  const [editor, setEditor] = useState<{ item: CatalogNode | null } | null>(null);
  const [deleting, setDeleting] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const key = `${kind}:${offset}:${revision}`;
  const page = result?.key === key ? result.data : null;
  const label = catalogKinds.find((k) => k.value === kind)!.label;
  useEffect(() => {
    let active = true;
    Promise.all([catalogOptions(`${endpoint}/schools`), catalogOptions(`${endpoint}/colleges`), catalogOptions(`${endpoint}/majors`), api<CatalogConfig>("/catalog/settings")])
      .then(([schools, colleges, majors, config]) => { if (active) setSetup({ options: { schools, colleges, majors }, config }); })
      .catch((err) => { if (active) setError(errorMessage(err)); });
    return () => { active = false; };
  }, [revision]);
  useEffect(() => {
    let active = true;
    api<Page<CatalogNode>>(`${endpoint}/${kind}?offset=${offset}&limit=24`)
      .then((data) => { if (active) { setResult({ key, data }); if (!data.items.length && offset > 0) setOffset(Math.max(0, offset - 24)); } })
      .catch((err) => { if (active) setError(errorMessage(err)); });
    return () => { active = false; };
  }, [kind, offset, key]);
  function saved() { setEditor(null); setDeleting(null); setError(""); setNotice("已保存，变更已写入审计日志。"); setRevision((r) => r + 1); }
  async function remove(item: CatalogNode) {
    setBusy(true); setError(""); setNotice("");
    try { await api(`${endpoint}/${kind}/${item.id}`, { method: "DELETE" }); saved(); }
    catch (err) { setError(errorMessage(err)); }
    finally { setBusy(false); }
  }
  return <>
    <p className="eyebrow">Campus catalog</p><h1 className="page-title mt-2">校园资料分类</h1><p className="mt-3 mb-6 text-sm leading-7 text-muted-foreground">配置学校、学院、专业与课程。同校多个专业可以共用一门课程。</p>
    {error && <div className="error mb-4" role="alert">{error}<Button variant="ghost" size="sm" onClick={() => { setError(""); setRevision((r) => r + 1); }}>重新加载</Button></div>}
    {notice && <p className="success mb-4" role="status">{notice}</p>}
    {setup && <SettingsForm key={`settings:${revision}:${JSON.stringify(setup.config)}`} config={setup.config} schools={setup.options.schools} saved={saved} />}
    <div className="mt-8 flex flex-wrap gap-2" aria-label="分类类型">{catalogKinds.map((k) => <Button key={k.value} variant={kind === k.value ? "default" : "outline"} disabled={busy} onClick={() => { setKind(k.value); setOffset(0); setEditor(null); setDeleting(null); setError(""); setNotice(""); }}>{k.label}</Button>)}</div>
    <div className="my-5 flex items-center justify-between"><h2 className="font-semibold">{label}列表 <span className="text-sm font-normal text-muted-foreground">{page ? `(${page.total})` : ""}</span></h2><Button disabled={!setup || busy} onClick={() => { setEditor({ item: null }); setNotice(""); }}><Plus size={16} />新增{label}</Button></div>
    {editor && setup && <Editor key={`${kind}:${editor.item?.id ?? "new"}`} kind={kind} item={editor.item} options={setup.options} saved={saved} cancel={() => setEditor(null)} />}
    <div className={cn("panel overflow-x-auto", editor && "mt-6")}><table><thead><tr><th>名称 / 编码</th><th>归属 / 关联</th><th>状态</th><th>操作</th></tr></thead><tbody>{page?.items.map((item) => <tr key={item.id}>
      <td><p className="font-medium">{item.name}</p><p className="mt-1 text-xs text-muted-foreground">{item.code}</p></td>
      <td className="text-xs text-muted-foreground">{kind === "majors" ? `${setup?.options.schools.find((s) => s.id === item.school_id)?.name ?? ""} / ${setup?.options.colleges.find((c) => c.id === item.college_id)?.name ?? ""}` : item.school_id ? setup?.options.schools.find((s) => s.id === item.school_id)?.name : "全站"}{kind === "courses" && <p className="mt-1">{item.major_ids?.length ?? 0} 个关联专业</p>}</td>
      <td><span className="badge">{item.is_active ? "启用" : "停用"}</span></td><td><div className="flex flex-wrap gap-2"><Button variant="ghost" size="sm" disabled={busy} onClick={() => { setEditor({ item }); setNotice(""); }}><Pencil size={13} />编辑</Button>{deleting === item.id ? <><Button variant="destructive" size="sm" disabled={busy} onClick={() => void remove(item)}>确认删除</Button><Button variant="ghost" size="sm" disabled={busy} onClick={() => setDeleting(null)}>取消</Button></> : <Button variant="ghost" size="sm" disabled={busy} onClick={() => setDeleting(item.id)}>删除</Button>}</div></td>
    </tr>)}{!page?.items.length && <tr><td colSpan={4} className="py-12 text-center text-muted-foreground">{page ? `暂无${label}，点击右上方新增。` : "正在加载…"}</td></tr>}</tbody></table></div>
    <div className="mt-5 flex items-center justify-between gap-2 text-xs text-muted-foreground"><span>每页最多 24 条 · 按展示顺序、名称排序</span><div className="flex gap-2"><Button variant="outline" size="sm" disabled={!page || offset === 0 || busy} onClick={() => setOffset(offset - 24)}>上一页</Button><Button variant="outline" size="sm" disabled={!page || offset + 24 >= page.total || busy} onClick={() => setOffset(offset + 24)}>下一页</Button></div></div>
  </>;
}

export default function TaxonomyPage() { return <RequireAuth permission="taxonomy.manage"><Taxonomy /></RequireAuth>; }
