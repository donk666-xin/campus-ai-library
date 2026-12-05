export type Resource = {
  id: string; title: string; course_id: string; course_name: string;
  resource_type_id: string; resource_type_name: string; year: number; description: string;
  tags: string[]; uploader_id: string; uploader_name: string; filename: string; file_type: string;
  mime_type: string | null; size_bytes: number; status: string; created_at: string; updated_at:string;
  processing_stage?: string; failed_stage?: string; error_code?: string; error_message?: string;
  attempt?: number; retryable?: boolean; review_reason?: string;
  can_edit?: boolean; can_review?: boolean; can_delete?: boolean;
  star_count: number; keywords: string[];
};
export const stateLabels: Record<string, string> = {
  UPLOADING: "上传中", PROCESSING: "处理中", PENDING_REVIEW: "待审核",
  PUBLISHED: "已发布", REJECTED: "已拒绝", FAILED: "失败",
};
export const stageLabels: Record<string, string> = {
  UPLOAD: "上传", VALIDATE: "文件验证", STORE: "文件存储", PARSE: "解析",
  OCR: "图片文字识别", EXTRACT_TEXT: "提取文本", STRUCTURE: "整理结构", CHUNK: "文本分块", READY: "处理完成",
};
export const managementPermissions = ["document.approve", "document.edit_all", "document.delete_all"];
export function fileSize(bytes: number) { return bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.ceil(bytes / 1024)} KB`; }
