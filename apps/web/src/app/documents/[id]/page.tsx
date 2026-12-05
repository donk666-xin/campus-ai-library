import { Suspense } from "react";
import { ResourceDetail } from "@/components/resource-detail";
export default async function DocumentPage({params}:{params:Promise<{id:string}>}) {const {id}=await params;return <Suspense fallback={<p>正在加载资料…</p>}><ResourceDetail id={id} /></Suspense>;}
