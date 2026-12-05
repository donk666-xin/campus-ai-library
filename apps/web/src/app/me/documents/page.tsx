import { Suspense } from "react";
import { ResourceList } from "@/components/resource-list";
export default function MyDocumentsPage() { return <Suspense fallback={<p>正在加载…</p>}><ResourceList mode="mine" /></Suspense>; }
