import { Suspense } from "react";
import { SearchLibrary } from "@/components/search-library";
export default function LibraryPage() { return <Suspense fallback={<p>正在加载资料库…</p>}><SearchLibrary /></Suspense>; }
