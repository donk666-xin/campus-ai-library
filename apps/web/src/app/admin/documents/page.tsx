import { Suspense } from "react";
import { ResourceList } from "@/components/resource-list";
export default function ReviewPage() { return <Suspense fallback={<p>正在加载…</p>}><ResourceList mode="admin" /></Suspense>; }
