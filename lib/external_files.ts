export type ExternalFileSource = "local" | "google_drive";

export interface ExternalFileAttachment {
  id: string;
  source: ExternalFileSource;
  name: string;
  path: string;
  mime_type: string;
  size: number;
  excerpt: string;
  drive_file_id?: string;
  web_view_link?: string;
}

const DRIVE_FILE_ID_RE = /^[a-zA-Z0-9_-]{4,128}$/;
const MAX_ATTACHMENTS = 16;
const MAX_EXCERPT_CHARS = 16_000;

export function isValidDriveFileId(fileId: string): boolean {
  return DRIVE_FILE_ID_RE.test(String(fileId || "").trim());
}

export function getDriveExportMimeType(googleMimeType: string): string | null {
  const mime = String(googleMimeType || "").trim().toLowerCase();
  if (mime === "application/vnd.google-apps.document") return "text/plain";
  if (mime === "application/vnd.google-apps.spreadsheet") return "text/csv";
  if (mime === "application/vnd.google-apps.presentation") return "text/plain";
  if (mime === "application/vnd.google-apps.script") return "application/vnd.google-apps.script+json";
  return null;
}

export function isGoogleFolderMime(mimeType: string): boolean {
  return String(mimeType || "").trim().toLowerCase() === "application/vnd.google-apps.folder";
}

export function isReadableTextMime(mimeType: string, fileName = ""): boolean {
  const mime = String(mimeType || "").toLowerCase();
  if (
    mime.startsWith("text/") ||
    mime.includes("json") ||
    mime.includes("xml") ||
    mime.includes("javascript") ||
    mime.includes("typescript") ||
    mime.includes("yaml") ||
    mime.includes("csv") ||
    mime.includes("markdown") ||
    getDriveExportMimeType(mime) !== null
  ) {
    return true;
  }
  return /\.(txt|md|markdown|json|ts|tsx|js|jsx|mjs|cjs|py|css|html|htm|xml|yml|yaml|csv|tsv|sql|sh|ps1|cmd|bat|env|ini|toml|log|java|go|rs|c|cpp|h|hpp|rb|php|swift|kt)$/i.test(
    fileName
  );
}

export function buildDriveQuery(params: { folderId?: string | null; search?: string | null }): string {
  const clauses: string[] = ["trashed = false"];
  const rawSearch = String(params.search || "").trim();
  const rawFolder = String(params.folderId || "").trim();

  if (rawSearch) {
    const escaped = rawSearch.replace(/\\/g, "\\\\").replace(/'/g, "\\'").slice(0, 100);
    clauses.push(`name contains '${escaped}'`);
  } else if (rawFolder && isValidDriveFileId(rawFolder)) {
    clauses.push(`'${rawFolder}' in parents`);
  } else {
    clauses.push("'root' in parents");
  }
  return clauses.join(" and ");
}

export function sanitizeExternalAttachments(rawList: unknown): ExternalFileAttachment[] {
  if (!Array.isArray(rawList)) return [];
  const results: ExternalFileAttachment[] = [];

  for (const item of rawList.slice(0, MAX_ATTACHMENTS)) {
    if (!item || typeof item !== "object") continue;
    const obj = item as Record<string, unknown>;
    const source: ExternalFileSource = obj.source === "google_drive" ? "google_drive" : "local";
    const name = String(obj.name || "未命名檔案").trim().slice(0, 180) || "未命名檔案";
    const rawPath = String(obj.path || name).trim().slice(0, 320);
    const mimeType = String(obj.mime_type || obj.mimeType || "text/plain").trim().slice(0, 120);
    const size = Math.max(0, Math.min(200_000_000, Number(obj.size || 0) || 0));
    const excerpt = String(obj.excerpt || obj.content || "").slice(0, MAX_EXCERPT_CHARS);
    const rawDriveId = obj.drive_file_id ? String(obj.drive_file_id).trim() : undefined;
    const driveFileId = rawDriveId && isValidDriveFileId(rawDriveId) ? rawDriveId : undefined;

    let webViewLink: string | undefined;
    if (typeof obj.web_view_link === "string" && /^https:\/\/docs\.google\.com\/|^https:\/\/drive\.google\.com\//i.test(obj.web_view_link)) {
      webViewLink = obj.web_view_link.slice(0, 400);
    }

    results.push({
      id: String(obj.id || `${source}:${driveFileId || rawPath}`).slice(0, 160),
      source,
      name,
      path: rawPath,
      mime_type: mimeType,
      size,
      excerpt,
      drive_file_id: driveFileId,
      web_view_link: webViewLink,
    });
  }

  return results;
}

export function summarizeExternalFile(file: ExternalFileAttachment): string {
  const sourceTag = file.source === "google_drive" ? "Google 雲端硬碟" : "電腦本機";
  const excerpt = file.excerpt.trim();
  if (!excerpt) {
    return `- [${sourceTag}] \`${file.path || file.name}\`（${file.size} bytes，二進位或無純文字預覽）`;
  }
  const lines = excerpt.split(/\r?\n/);
  const previewLine = lines.find((l) => l.trim().length > 0)?.trim().slice(0, 90) || "";
  return `- [${sourceTag}] \`${file.path || file.name}\`（${lines.length} 行，${file.size || Buffer.byteLength(excerpt, "utf-8")} bytes）${previewLine ? ` — 節錄：「${previewLine}」` : ""}`;
}
