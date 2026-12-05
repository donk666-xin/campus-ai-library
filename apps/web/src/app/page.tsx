"use client";
import Link from "next/link";
import { ArrowUpRight, BookOpen, Users, Sparkles, Check, Circle } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";

export default function HomePage() {
  return <div className="mx-auto max-w-7xl px-6 py-14 lg:px-10 lg:py-20">
    <div className="mb-10 inline-flex items-center gap-2 rounded-full border border-border bg-white px-3 py-1.5 text-xs text-muted-foreground"><span className="size-1.5 rounded-full bg-emerald-600" />校园知识库 · 建设中</div>
    <div className="grid items-start gap-14 lg:grid-cols-[1.3fr_1fr]">
      <section>
        <p className="eyebrow mb-5">A library built together</p>
        <h1 className="text-4xl leading-[1.35] font-semibold tracking-tight sm:text-5xl lg:text-6xl">让知识被找到，<br /><span className="text-primary">让学习有同行。</span></h1>
        <p className="mt-7 max-w-lg text-base leading-8 text-muted-foreground">一个由学生共同建设的校园学习资料库。汇集课程知识，用 AI 辅助理解，让有价值的资料持续帮助更多人。</p>
        <form action="/documents" className="mt-8 flex gap-3"><Input name="q" aria-label="搜索校园资料" maxLength={200} placeholder="课程、知识点或资料标题…" /><Button type="submit">搜索资料</Button></form>
        <div className="mt-9 flex flex-wrap gap-3"><Button asChild><Link href="/documents">浏览资料<ArrowUpRight size={16} /></Link></Button><Button variant="outline" asChild><Link href="/courses">按课程浏览</Link></Button></div>
        <div className="mt-10 flex flex-wrap gap-5 text-xs text-muted-foreground"><span>✓ 核心资料能力免费</span><span>✓ 开源共建</span><span>✓ 使用自己的 AI Key</span></div>
      </section>
      <aside className="panel overflow-hidden shadow-[0_16px_60px_-35px_#17645360]">
        <div className="border-b border-border bg-muted/50 p-6"><p className="eyebrow">Development journal</p><h2 className="mt-3 text-xl font-semibold">沿着课程，发现知识</h2><p className="mt-2 text-sm leading-6 text-muted-foreground">按课程浏览已审核资料。获得上传授权后，可以分享自己的学习资料。</p></div>
        <div className="space-y-7 p-6">
          <div className="flex gap-4"><span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-primary text-white"><Check size={16} /></span><div><h3 className="text-sm font-semibold">01 / 账号与权限</h3><p className="mt-1 text-xs leading-6 text-muted-foreground">注册、登录、个人资料与 OWNER 授权。</p></div></div>
          <div className="flex gap-4"><span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-primary text-white"><Check size={16} /></span><div><h3 className="text-sm font-semibold">02 / 校园资料组织</h3><p className="mt-1 text-xs leading-6 text-muted-foreground">按学院、专业浏览课程，建立校园知识脉络。</p></div><span className="ml-auto shrink-0 pt-1 text-xs text-primary">已开放</span></div>
          <div className="flex gap-4"><span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-primary text-white"><Check size={16} /></span><div><h3 className="text-sm font-semibold">03 / 资料上传与审核</h3><p className="mt-1 text-xs leading-6 text-muted-foreground">上传、处理、预览与审核，分享有价值的资料。</p></div></div>
          <div className="flex gap-4"><span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-primary text-white"><Check size={16} /></span><div><h3 className="text-sm font-semibold">04 / 搜索与 Star</h3><p className="mt-1 text-xs leading-6 text-muted-foreground">找到正文知识点，收藏优质资料。</p></div></div>
          <div className="flex gap-4"><span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-primary text-white"><Check size={16} /></span><div><h3 className="text-sm font-semibold">05 / 在线阅读</h3><p className="mt-1 text-xs leading-6 text-muted-foreground">按页阅读 PDF，留下自己的高亮与笔记。</p></div></div>
          <div className="flex gap-4"><span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-primary text-white"><Check size={16} /></span><div><h3 className="text-sm font-semibold">06 / BYOK AI</h3><p className="mt-1 text-xs leading-6 text-muted-foreground">配置自己的 API，解释、概括或翻译选中文字。</p></div></div>
          <div className="flex gap-4 text-muted-foreground"><Circle className="m-2 shrink-0" size={16} /><div><h3 className="text-sm">后续 / 检索与引用</h3><p className="mt-1 text-xs leading-6">跨资料检索和有据可查的 AI 回答。</p></div></div>
        </div>
      </aside>
    </div>
    <div className="mt-20 grid gap-5 border-t border-border pt-9 md:grid-cols-3">
      {[{ Icon: BookOpen, title: "以课程为线索", text: "围绕真实学习场景组织知识。" }, { Icon: Users, title: "由社区共同贡献", text: "每一次分享，都帮助下一位同学。" }, { Icon: Sparkles, title: "把理解带进阅读", text: "让 AI 围绕资料回答，让依据可以追溯。" }].map(({ Icon, title, text }) => <div key={title} className="flex gap-4 p-2"><Icon className="mt-1 text-primary" size={21} /><div><h2 className="text-sm font-semibold">{title}</h2><p className="mt-2 text-xs text-muted-foreground">{text}</p></div></div>)}
    </div>
  </div>;
}
