export type VisualEventType = "read" | "add" | "delete";

export interface VisualEventInput {
  type: VisualEventType;
  filePath: string;
  charCount?: number;
  source?: string;
  modelLabel?: string;
}

export interface NormalizedVisualEvent {
  id: string;
  type: VisualEventType;
  filePath: string;
  charCount: number;
  beamCount: number;
  color: string;
  source: string;
  modelLabel?: string;
  timestamp: string;
}

export interface ProjectGraphNode {
  id: string;
  path: string;
  label: string;
  group: string;
  size: number;
  lines: number;
}

export interface ProjectGraphLink {
  source: string;
  target: string;
  weight: number;
}

export const EVENT_COLORS: Record<VisualEventType, string> = {
  read: "#FFFFFF",
  add: "#34C759",
  delete: "#FF3B30",
};

export function calculateBeamCount(type: VisualEventType, charCount = 0): number {
  if (type === "read") return 1;
  const chars = Math.max(0, Number(charCount || 0));
  if (chars <= 0) return 1;
  return Math.max(1, Math.min(8, Math.round(chars / 100)));
}

export function normalizeVisualEvent(
  input: VisualEventInput,
  id: string,
  timestamp: string
): NormalizedVisualEvent {
  const type: VisualEventType =
    input.type === "add" || input.type === "delete" ? input.type : "read";
  const filePath = String(input.filePath || "server.ts")
    .replace(/\\/g, "/")
    .replace(/^\.\//, "")
    .trim();
  const charCount = type === "read" ? 0 : Math.max(0, Math.round(Number(input.charCount || 0)));
  return {
    id,
    type,
    filePath: filePath || "server.ts",
    charCount,
    beamCount: calculateBeamCount(type, charCount),
    color: EVENT_COLORS[type],
    source: String(input.source || "cli"),
    modelLabel: input.modelLabel,
    timestamp,
  };
}

function resolveFilePath(candidate: string, knownFiles: string[]): string {
  const cleaned = candidate.replace(/[`'"()[\],:;]/g, "").replace(/\\/g, "/").replace(/^\.\//, "").trim();
  if (!cleaned) return knownFiles[0] || "server.ts";
  const exact = knownFiles.find((f) => f === cleaned);
  if (exact) return exact;
  const suffix = knownFiles.find((f) => f.endsWith(`/${cleaned}`) || f.split("/").pop() === cleaned);
  return suffix || cleaned;
}

export function parseCliLineToVisualEvents(line: string, knownFiles: string[] = []): VisualEventInput[] {
  const text = String(line || "").trim();
  if (!text) return [];
  const events: VisualEventInput[] = [];

  // Structured tags: [READ] server.ts, [ADD +250] web/app.js, [DEL -120] lib/workflow.ts
  const structured = text.match(/^\[(READ|ADD|DELETE|DEL)\s*(?:([+-]?\d+))?\]\s+([^\s]+)/i);
  if (structured) {
    const rawType = structured[1].toUpperCase();
    const type: VisualEventType = rawType === "ADD" ? "add" : rawType.startsWith("DEL") ? "delete" : "read";
    const chars = structured[2] ? Math.abs(Number(structured[2])) : type === "read" ? 0 : 120;
    events.push({
      type,
      filePath: resolveFilePath(structured[3], knownFiles),
      charCount: chars,
      source: "cli-tag",
    });
    return events;
  }

  // Git diff --stat line: server.ts | 18 ++++++----
  const diffStat = text.match(/^([^\s|]+?\.[a-z0-9]{1,8})\s+\|\s+\d+\s+([+-]+)$/i);
  if (diffStat) {
    const target = resolveFilePath(diffStat[1], knownFiles);
    const plusCount = (diffStat[2].match(/\+/g) || []).length;
    const minusCount = (diffStat[2].match(/-/g) || []).length;
    if (plusCount > 0) events.push({ type: "add", filePath: target, charCount: plusCount * 45, source: "git-diff" });
    if (minusCount > 0) events.push({ type: "delete", filePath: target, charCount: minusCount * 45, source: "git-diff" });
    return events;
  }

  // Natural shell commands / read logs: cat/grep/head/read/open <file>
  const fileTokenMatch = text.match(/\b([a-zA-Z0-9_./-]+\.(?:ts|tsx|js|jsx|py|css|html|json|md|yml|yaml|sql|txt))\b/);
  if (fileTokenMatch) {
    const target = resolveFilePath(fileTokenMatch[1], knownFiles);
    if (/\b(delete|removed|rm|del)\b/i.test(text)) {
      events.push({ type: "delete", filePath: target, charCount: 150, source: "cli-line" });
    } else if (/\b(write|added|created|update|edit|patch)\b/i.test(text)) {
      events.push({ type: "add", filePath: target, charCount: 180, source: "cli-line" });
    } else {
      events.push({ type: "read", filePath: target, charCount: 0, source: "cli-line" });
    }
  }

  return events;
}

export function computeRingLayout(
  nodes: ProjectGraphNode[],
  cx: number,
  cy: number,
  radius: number
): Array<ProjectGraphNode & { angle: number; x: number; y: number }> {
  if (!nodes.length) return [];
  const sorted = [...nodes].sort((a, b) => a.group.localeCompare(b.group) || a.path.localeCompare(b.path));
  const step = (Math.PI * 2) / sorted.length;
  return sorted.map((node, i) => {
    const angle = -Math.PI / 2 + i * step;
    return {
      ...node,
      angle,
      x: cx + Math.cos(angle) * radius,
      y: cy + Math.sin(angle) * radius,
    };
  });
}
