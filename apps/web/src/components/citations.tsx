import Link from 'next/link';
import type { Citation } from '@/lib/ai-reading';

export function Citations({items}: {items: Citation[]}) {
  return <ol className="mt-3 space-y-3" aria-label="引用来源">{items.map((item, index) => <li key={`${item.chunk_id}:${index}`} className="rounded border border-border bg-muted/30 p-3 text-sm">
    <Link href={item.href} target="_blank" rel="noopener noreferrer" className="font-medium text-primary underline">[{index + 1}] {item.document_title} · {item.page_number ? `第 ${item.page_number} 页` : item.section || '原文片段'}</Link>
    <blockquote className="mt-2 max-h-36 overflow-auto whitespace-pre-wrap break-words text-xs leading-6">{item.snippet}</blockquote>
    <p className="mt-1 text-xs text-muted-foreground">点击打开原文并定位。模型解读请结合以下原文核对。</p>
  </li>)}</ol>;
}
