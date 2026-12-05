import { Suspense } from "react";
import { SearchLibrary } from "@/components/search-library";
export default function PopularPage() { return <Suspense fallback={<p className="p-8">正在加载热门资料…</p>}><SearchLibrary mode="popular" /></Suspense>; }
