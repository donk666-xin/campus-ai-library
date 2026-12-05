import { Suspense } from "react";
import { CatalogBrowser } from "@/components/catalog-browser";
export default function CoursesPage() {
  return <Suspense fallback={<p className="p-12 text-center">正在加载课程…</p>}><CatalogBrowser kind="courses" /></Suspense>;
}
