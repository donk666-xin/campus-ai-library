import { CatalogDetail } from "@/components/catalog-detail";
export default async function CollegePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <CatalogDetail key={id} kind="colleges" id={id} />;
}
