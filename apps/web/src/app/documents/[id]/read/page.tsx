import { Suspense } from 'react';
import { ReaderClient } from '@/components/reader/reader-client';
export default async function ReadPage({params}: {params: Promise<{id: string}>}) {
  const {id} = await params;
  return <Suspense fallback={<p className="p-8">正在加载阅读器…</p>}><ReaderClient id={id} /></Suspense>;
}
