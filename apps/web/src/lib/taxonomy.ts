import { api } from "@/lib/api";

export type CatalogNode = {
  id: string; code: string; name: string; description: string;
  is_active: boolean; sort_order: number; school_id?: string; college_id?: string;
  major_ids?: string[];
};
export type CatalogConfig = { single_school: boolean; default_school_id: string | null };
export type Page<T> = { items: T[]; total: number };
export type CourseDetail = CatalogNode & { school_name: string; majors: (CatalogNode & { college_name: string })[] };
export type CollegeDetail = CatalogNode & { school_name: string };
export type CatalogKind = "schools" | "colleges" | "majors" | "courses" | "resource-types";
export const catalogKinds: { value: CatalogKind; label: string }[] = [
  { value: "schools", label: "学校" }, { value: "colleges", label: "学院" },
  { value: "majors", label: "专业" }, { value: "courses", label: "课程" },
  { value: "resource-types", label: "资料类型" },
];

export function queryString(values: Record<string, string | number | undefined>) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value !== undefined && value !== "") query.set(key, String(value));
  }
  return query.toString();
}

// Only taxonomy selectors use this; course result lists always use server pagination.
export async function catalogOptions(path: string): Promise<CatalogNode[]> {
  const items: CatalogNode[] = [];
  for (let offset = 0; ; offset += 100) {
    const page = await api<Page<CatalogNode>>(`${path}${path.includes("?") ? "&" : "?"}limit=100&offset=${offset}`);
    items.push(...page.items);
    if (items.length >= page.total || !page.items.length) return items;
  }
}
