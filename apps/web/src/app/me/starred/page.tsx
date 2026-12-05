import { Suspense } from "react";
import { SearchLibrary } from "@/components/search-library";
export default function StarredPage() { return <Suspense fallback={<p className="p-8">正在加载收藏…</p>}><SearchLibrary mode="starred" /></Suspense>; }
