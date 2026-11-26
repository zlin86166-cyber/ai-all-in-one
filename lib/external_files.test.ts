import test from "node:test";
import assert from "node:assert/strict";
import {
  buildDriveQuery,
  getDriveExportMimeType,
  isReadableTextMime,
  isValidDriveFileId,
  sanitizeExternalAttachments,
  summarizeExternalFile,
} from "./external_files";

test("isValidDriveFileId validates safe Drive IDs and rejects traversal or injection", () => {
  assert.equal(isValidDriveFileId("1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms"), true);
  assert.equal(isValidDriveFileId("../etc/passwd"), false);
  assert.equal(isValidDriveFileId("id' or '1'='1"), false);
  assert.equal(isValidDriveFileId("abc"), false);
});

test("getDriveExportMimeType maps Google Workspace docs/sheets/slides to plain text/csv", () => {
  assert.equal(getDriveExportMimeType("application/vnd.google-apps.document"), "text/plain");
  assert.equal(getDriveExportMimeType("application/vnd.google-apps.spreadsheet"), "text/csv");
  assert.equal(getDriveExportMimeType("application/vnd.google-apps.presentation"), "text/plain");
  assert.equal(getDriveExportMimeType("application/pdf"), null);
});

test("buildDriveQuery safely escapes search quotes and constrains folder IDs", () => {
  assert.equal(buildDriveQuery({}), "trashed = false and 'root' in parents");
  assert.equal(
    buildDriveQuery({ folderId: "1Folder_ABC123" }),
    "trashed = false and '1Folder_ABC123' in parents"
  );
  assert.equal(
    buildDriveQuery({ search: "O'Reilly report" }),
    "trashed = false and name contains 'O\\'Reilly report'"
  );
  assert.equal(
    buildDriveQuery({ folderId: "bad/id'inject" }),
    "trashed = false and 'root' in parents"
  );
});

test("sanitizeExternalAttachments normalizes local and Google Drive files and blocks unsafe URLs", () => {
  const sanitized = sanitizeExternalAttachments([
    {
      source: "local",
      name: "notes.md",
      path: "Desktop/notes.md",
      size: 120,
      excerpt: "# Project Notes\nLine 2",
      web_view_link: "javascript:alert(1)",
    },
    {
      source: "google_drive",
      name: "Q4 Plan",
      path: "Google Drive/Q4 Plan",
      drive_file_id: "1AbCdEfGhIjKlMnOpQrStUv",
      mime_type: "application/vnd.google-apps.document",
      excerpt: "Launch checklist",
      web_view_link: "https://docs.google.com/document/d/1AbCdEfGhIjKlMnOpQrStUv/edit",
    },
  ]);

  assert.equal(sanitized.length, 2);
  assert.equal(sanitized[0].web_view_link, undefined);
  assert.equal(sanitized[1].source, "google_drive");
  assert.ok(sanitized[1].web_view_link?.startsWith("https://docs.google.com/"));
  assert.equal(isReadableTextMime("application/octet-stream", "script.ts"), true);
  assert.ok(summarizeExternalFile(sanitized[0]).includes("電腦本機"));
  assert.ok(summarizeExternalFile(sanitized[1]).includes("Google 雲端硬碟"));
});
