import { Suspense } from "react";
import { CatalogBrowser } from "@/components/catalog-browser";
export default function CollegesPage() {
  return <Suspense fallback={<p className="p-12 text-center">正在加载学院…</p>}><CatalogBrowser kind="colleges" /></Suspense>;
}
