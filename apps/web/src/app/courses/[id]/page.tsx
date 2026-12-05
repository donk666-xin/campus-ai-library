import { CatalogDetail } from "@/components/catalog-detail";
export default async function CoursePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <CatalogDetail key={id} kind="courses" id={id} />;
}
