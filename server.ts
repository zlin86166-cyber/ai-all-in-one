import express, { Request, Response, NextFunction } from "express";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { loadLocalState, saveLocalState } from "./lib/local_state.js";
import { chatWithOllama, listOllamaModels } from "./lib/ollama_local.js";
import {
  buildExecutionSteps,
  consumeUsage,
  createDefaultModels,
  createInitialUsageState,
  filterRecentModels,
  getNextFallbackRelease,
  groupModelsByVendor,
  inferModelFamily,
  inferProviderGroup,
  makeShortLabel,
  mergeDiscoveredModels,
  MODEL_VENDOR_META,
  ModelDiscoveryEvent,
  parseOpenRouterModels,
  RECENT_MODEL_WINDOW_DAYS,
  summarizeUsage,
  SwitchableModel,
  TaskStep,
  UsageState,
} from "./lib/workflow.js";
import {
  NormalizedVisualEvent,
  normalizeVisualEvent,
  ProjectGraphLink,
  ProjectGraphNode,
  VisualEventInput,
} from "./lib/network_events.js";
import {
  buildSkillCreationSteps,
  createSeedSkills,
  detectSkillCreationIntent,
  ensureUniqueSlug,
  matchSkillsForPrompt,
  normalizeSkillCategory,
  parseSkillMarkdown,
  resolveSafeSkillFilePath,
  sanitizeSkillSlug,
  serializeSkillMarkdown,
  SKILL_CATEGORIES,
  SkillDefinition,
  synthesizeSkillFromGoal,
  validateSkillContentSize,
} from "./lib/skills.js";
import {
  buildDriveQuery,
  ExternalFileAttachment,
  getDriveExportMimeType,
  isGoogleFolderMime,
  isValidDriveFileId,
  sanitizeExternalAttachments,
  summarizeExternalFile,
} from "./lib/external_files.js";

const APP_VERSION = JSON.parse(fs.readFileSync(path.join(process.cwd(), "package.json"), "utf-8")).version as string;
const PORT = Number(process.env.PORT || 3000);
const HOST = process.env.HOST || "127.0.0.1";
const ROOT_DIR = process.cwd();
const WEB_DIR = path.join(ROOT_DIR, "web");
const STATE_FILE = path.join(path.resolve(process.env.AIHUB_DATA_DIR || path.join(ROOT_DIR, "data")), "workspace-state.json");

class ApiError extends Error {
  status: number;
  details: Record<string, unknown>;
  constructor(status: number, message: string, details: Record<string, unknown> = {}) {
    super(message);
    this.status = status;
    this.details = details;
  }
}

interface Project {
  id: string;
  name: string;
  path: string;
  created_at: string;
}

interface Conversation {
  id: string;
  project_id: string;
  title: string;
  archived: boolean;
  created_at: string;
  updated_at: string;
}

interface ChatMessage {
  id: string;
  conversation_id: string;
  role: "user" | "assistant" | "system";
  content: string;
  provider_id: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
}

interface TaskRecord {
  id: string;
  provider_id: string;
  model_ids: string[];
  model_labels: string[];
  title: string;
  prompt: string;
  conversation_id: string | null;
  project_id: string | null;
  status: "queued" | "running" | "cancelling" | "completed" | "failed" | "cancelled";
  stage: string;
  progress: number;
  steps: TaskStep[];
  usage_cost: number;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  error: string | null;
  metadata: Record<string, unknown>;
}

const nowIso = (): string => new Date().toISOString();
const uid = (prefix = "id"): string => `${prefix}_${crypto.randomUUID().replace(/-/g, "").slice(0, 12)}`;

// --- In-memory State Store ---
const activeTaskTimers = new Map<string, NodeJS.Timeout[]>();
const activeOllamaRequests = new Map<string, AbortController>();
let discoveredOllamaModels = new Set<string>();

let switchableModels: SwitchableModel[] = filterRecentModels(createDefaultModels(), nowIso(), RECENT_MODEL_WINDOW_DAYS);
const demoModel: SwitchableModel = {
  id: "local/workspace-demo",
  label: "本機工作區示範",
  short_label: "本機示範",
  family: "Custom",
  provider_group: "shared",
  kind: "local",
  available: true,
  detail: "僅供流程測試，不執行模型推論",
  context_k: 16,
  released_at: nowIso().slice(0, 10),
  cost_weight: 1,
};
const visibleModels = () => [...switchableModels, demoModel];
const modelDiscoveryLog: ModelDiscoveryEvent[] = [];
const modelTracker = {
  last_checked_at: nowIso(),
  last_source: "recent-30d",
  last_added_count: 0,
  syncing: false,
  check_count: 0,
  window_days: RECENT_MODEL_WINDOW_DAYS,
};

let usageState: UsageState = createInitialUsageState(nowIso());

type StoredState = {
  version: 1;
  projectId: string;
  conversations: Conversation[];
  messages: [string, ChatMessage[]][];
  tasks: TaskRecord[];
  usage: UsageState;
  feedback: { task_id: string; success: boolean; note: string; created_at: string }[];
};

const savedState = loadLocalState<StoredState>(STATE_FILE, (value) => {
  const state = value as Partial<StoredState> | null;
  if (state?.version !== 1 || typeof state.projectId !== "string" ||
      !Array.isArray(state.conversations) || !Array.isArray(state.messages) ||
      !Array.isArray(state.tasks) || !Array.isArray(state.feedback) ||
      !state.usage || !Array.isArray(state.usage.windows)) {
    throw new Error("不支援的本機資料格式");
  }
  return state as StoredState;
});
const defaultProjectId = savedState?.projectId ?? uid("proj");
const projects: Project[] = [{
  id: defaultProjectId,
  name: path.basename(ROOT_DIR) || "ai-hub",
  path: ROOT_DIR,
  created_at: nowIso(),
}];
const defaultConversationId = uid("conv");
const conversations: Conversation[] = savedState?.conversations ?? [{
  id: defaultConversationId,
  project_id: defaultProjectId,
  title: "新對話",
  archived: false,
  created_at: nowIso(),
  updated_at: nowIso(),
}];
const messagesByConversation = new Map<string, ChatMessage[]>(
  savedState?.messages ?? [[defaultConversationId, []]]
);
const activeStatuses = ["queued", "running", "cancelling"];
const tasks: TaskRecord[] = savedState?.tasks ?? [];
const taskFeedbackHistory: StoredState["feedback"] = savedState?.feedback ?? [];
if (savedState) usageState = savedState.usage;

function finishStoppedTask(task: TaskRecord, status: "cancelled" | "failed", reason: string) {
  stopTaskWork(task.id);
  task.status = status;
  task.stage = reason;
  task.error = status === "failed" ? reason : null;
  task.completed_at = nowIso();
  for (const step of task.steps) {
    if (step.status === "running") {
      step.status = "error";
      step.completed_at = task.completed_at;
    }
  }
}

function persistWorkspace() {
  saveLocalState(STATE_FILE, {
    version: 1,
    projectId: defaultProjectId,
    conversations,
    messages: [...messagesByConversation.entries()],
    tasks,
    usage: usageState,
    feedback: taskFeedbackHistory,
  } satisfies StoredState);
}

for (const task of tasks) {
  if (activeStatuses.includes(task.status)) finishStoppedTask(task, "failed", "程式重啟，任務已中斷");
}
persistWorkspace();

// --- Security & Path Confinement Helpers ---
function pathInside(candidate: string, baseDir: string): boolean {
  const resolvedBase = path.resolve(baseDir);
  const resolvedCandidate = path.resolve(candidate);
  return resolvedCandidate === resolvedBase || resolvedCandidate.startsWith(resolvedBase + path.sep);
}

function scopedPath(rawPath: string, baseDir: string): string {
  const resolvedBase = path.resolve(baseDir);
  const trimmed = String(rawPath || "").trim();
  const resolved = trimmed ? path.resolve(resolvedBase, trimmed) : resolvedBase;
  const stateName = path.basename(STATE_FILE);
  const reserved = path.basename(resolved) === stateName || path.basename(resolved).startsWith(stateName + ".");
  if (reserved || !pathInside(resolved, resolvedBase)) {
    throw new ApiError(403, "存取路徑超出目前專案工作區範圍。");
  }
  return resolved;
}

function getProject(projectId?: string | null): Project {
  if (projectId) {
    const found = projects.find((p) => p.id === projectId);
    if (found) return found;
  }
  return projects[0];
}

function getUsagePayload() {
  return {
    ...usageState,
    summary: summarizeUsage(usageState),
  };
}

// --- Real-Time Visual Event Stream (SSE) & Project Graph ---
const visualStreamClients = new Set<Response>();
const recentVisualEvents: NormalizedVisualEvent[] = [];

function broadcastVisualEvent(input: VisualEventInput): NormalizedVisualEvent {
  const normalized = normalizeVisualEvent(input, uid("ve"), nowIso());
  recentVisualEvents.unshift(normalized);
  if (recentVisualEvents.length > 60) recentVisualEvents.length = 60;

  const payload = `event: visual\ndata: ${JSON.stringify(normalized)}\n\n`;
  for (const client of visualStreamClients) {
    try {
      client.write(payload);
    } catch {
      visualStreamClients.delete(client);
    }
  }
  return normalized;
}

const IGNORED_GRAPH_DIRS = new Set([
  "node_modules",
  ".git",
  "dist",
  ".playwright-cli",
  ".next",
  "__pycache__",
  "assets",
  "download-site",
  "data",
]);

const CODE_EXT_RE = /\.(ts|tsx|js|jsx|py|css|html|json|md|yml|yaml)$/i;

function buildProjectGraph(projectPath: string, maxNodes = 36): {
  nodes: ProjectGraphNode[];
  links: ProjectGraphLink[];
} {
  const nodes: ProjectGraphNode[] = [];
  const fileContents = new Map<string, string>();

  function addFileNode(fullPath: string, groupOverride?: string): void {
    if (nodes.length >= maxNodes) return;
    const rel = path.relative(projectPath, fullPath).replace(/\\/g, "/");
    if (nodes.some((n) => n.path === rel)) return;
    try {
      const stat = fs.statSync(fullPath);
      if (!stat.isFile() || stat.size > 400_000) return;
      const content = fs.readFileSync(fullPath, "utf-8");
      const lines = content.split(/\r?\n/).length;
      const group = groupOverride || (rel.includes("/") ? rel.split("/")[0] : "root");
      nodes.push({
        id: rel,
        path: rel,
        label: rel.startsWith(".aihub/skills/") ? `skill:${rel.split("/")[2]}` : path.basename(rel),
        group,
        size: stat.size,
        lines,
      });
      fileContents.set(rel, content.slice(0, 12_000));
    } catch {
      // ignore unreadable
    }
  }

  function walk(dir: string, depth: number): void {
    if (depth > 2 || nodes.length >= maxNodes) return;
    let entries: fs.Dirent[] = [];
    try {
      entries = fs.readdirSync(dir, { withFileTypes: true });
    } catch {
      return;
    }
    for (const entry of entries) {
      if (nodes.length >= maxNodes) break;
      if (entry.name.startsWith(".") || IGNORED_GRAPH_DIRS.has(entry.name)) continue;
      const fullPath = path.join(dir, entry.name);
      if (entry.isDirectory()) {
        walk(fullPath, depth + 1);
      } else if (entry.isFile() && CODE_EXT_RE.test(entry.name)) {
        addFileNode(fullPath);
      }
    }
  }

  walk(projectPath, 0);

  // Include persisted skills from .aihub/skills/*/SKILL.md
  const skillsRoot = path.resolve(projectPath, ".aihub", "skills");
  if (fs.existsSync(skillsRoot)) {
    try {
      for (const entry of fs.readdirSync(skillsRoot, { withFileTypes: true })) {
        if (!entry.isDirectory()) continue;
        const skillFile = path.join(skillsRoot, entry.name, "SKILL.md");
        if (fs.existsSync(skillFile)) {
          addFileNode(skillFile, "skills");
        }
      }
    } catch {
      // ignore
    }
  }

  const links: ProjectGraphLink[] = [];
  const seenLink = new Set<string>();
  const nodePaths = new Set(nodes.map((n) => n.path));

  for (const node of nodes) {
    const text = fileContents.get(node.path) || "";
    for (const target of nodes) {
      if (target.path === node.path) continue;
      const base = path.basename(target.path, path.extname(target.path));
      if (base.length < 3) continue;
      if (text.includes(target.path) || text.includes(`/${base}`) || text.includes(`"${base}"`)) {
        const key = [node.path, target.path].sort().join("<>");
        if (!seenLink.has(key) && nodePaths.has(target.path)) {
          seenLink.add(key);
          links.push({ source: node.path, target: target.path, weight: 1 });
        }
      }
    }
  }

  // Ensure visual chord connectivity even in small workspaces
  if (links.length < Math.min(8, nodes.length) && nodes.length >= 3) {
    for (let i = 0; i < nodes.length; i++) {
      const a = nodes[i].path;
      const b = nodes[(i + 2) % nodes.length].path;
      const key = [a, b].sort().join("<>");
      if (!seenLink.has(key)) {
        seenLink.add(key);
        links.push({ source: a, target: b, weight: 0.6 });
      }
    }
  }

  return { nodes, links };
}

function getKnownProjectFiles(projectPath: string): string[] {
  return buildProjectGraph(projectPath, 40).nodes.map((n) => n.path);
}

// --- Persistent Skill Storage (.aihub/skills/<slug>/SKILL.md) ---
function ensureProjectSeedSkills(project: Project): void {
  const skillsRoot = path.resolve(project.path, ".aihub", "skills");
  try {
    if (fs.existsSync(skillsRoot)) return;
    fs.mkdirSync(skillsRoot, { recursive: true });
    const seeds = createSeedSkills(project.name, nowIso());
    for (const seed of seeds) {
      const safe = resolveSafeSkillFilePath(project.path, seed.slug);
      fs.mkdirSync(safe.skillDir, { recursive: true });
      fs.writeFileSync(safe.filePath, seed.content, "utf-8");
    }
  } catch (err) {
    console.warn("[Skills] Failed to seed default skills:", err);
  }
}

function listProjectSkills(project: Project): SkillDefinition[] {
  ensureProjectSeedSkills(project);
  const skillsRoot = path.resolve(project.path, ".aihub", "skills");
  if (!fs.existsSync(skillsRoot)) return [];

  const skills: SkillDefinition[] = [];
  try {
    const entries = fs.readdirSync(skillsRoot, { withFileTypes: true });
    for (const entry of entries) {
      if (!entry.isDirectory()) continue;
      let safe;
      try {
        safe = resolveSafeSkillFilePath(project.path, entry.name);
      } catch {
        continue;
      }
      if (!fs.existsSync(safe.filePath)) continue;
      try {
        const stat = fs.statSync(safe.filePath);
        if (!stat.isFile() || stat.size > 128_000) continue;
        const raw = fs.readFileSync(safe.filePath, "utf-8");
        skills.push(parseSkillMarkdown(raw, safe.slug, safe.relativePath, stat.mtime.toISOString()));
      } catch {
        // skip unreadable skill
      }
    }
  } catch {
    return [];
  }

  return skills.sort((a, b) => {
    // AI-built and user-built skills first, newest first
    const originRank = (o: string) => (o === "ai" ? 0 : o === "user" ? 1 : 2);
    const rankDiff = originRank(a.origin) - originRank(b.origin);
    if (rankDiff !== 0) return rankDiff;
    return b.updated_at.localeCompare(a.updated_at);
  });
}

function persistProjectSkill(project: Project, slug: string, content: string): SkillDefinition {
  const safe = resolveSafeSkillFilePath(project.path, slug);
  const validated = validateSkillContentSize(content);
  fs.mkdirSync(safe.skillDir, { recursive: true });
  fs.writeFileSync(safe.filePath, validated, "utf-8");
  const stat = fs.statSync(safe.filePath);
  return parseSkillMarkdown(validated, safe.slug, safe.relativePath, stat.mtime.toISOString());
}

function deleteProjectSkill(project: Project, slug: string): boolean {
  const safe = resolveSafeSkillFilePath(project.path, slug);
  if (!fs.existsSync(safe.filePath)) return false;
  fs.rmSync(safe.skillDir, { recursive: true, force: true });
  return true;
}

// Seed skills on startup
ensureProjectSeedSkills(projects[0]);

// --- Upstream 30-Day Fresh Model Discovery ---
async function fetchJsonWithTimeout(url: string, headers: Record<string, string>, timeoutMs: number): Promise<unknown> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(url, { headers, signal: controller.signal });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

async function discoverAndFollowNewModels(options: { manual: boolean; includeFallback: boolean }) {
  if (modelTracker.syncing) {
    return {
      added: [] as SwitchableModel[],
      models: switchableModels,
      tracker: { ...modelTracker },
      discovery_log: modelDiscoveryLog.slice(0, 20),
    };
  }
  modelTracker.syncing = true;
  const checkedAt = nowIso();
  try {
    let sourceUsed = "recent-30d";
    const candidates: SwitchableModel[] = [];

    const upstream = (await fetchJsonWithTimeout(
      "https://openrouter.ai/api/v1/models",
      { Accept: "application/json", "User-Agent": `AIHub/${APP_VERSION}` },
      3200
    )) as { data?: Array<{ id?: string; name?: string; created?: number; context_length?: number }> } | null;

    if (upstream && Array.isArray(upstream.data) && upstream.data.length > 0) {
      const parsed = parseOpenRouterModels(upstream, 16, checkedAt, RECENT_MODEL_WINDOW_DAYS);
      if (parsed.length > 0) {
        sourceUsed = "openrouter-live-30d";
        candidates.push(...parsed);
      }
    }

    let merged = mergeDiscoveredModels(switchableModels, candidates, checkedAt);

    if (merged.added.length === 0 && options.includeFallback) {
      const existingIds = new Set(merged.models.map((m) => m.id));
      const nextRelease = getNextFallbackRelease(existingIds, 1);
      if (nextRelease.length > 0) {
        sourceUsed = "recent-30d-verified";
        merged = mergeDiscoveredModels(merged.models, nextRelease, checkedAt);
      }
    }

    switchableModels = filterRecentModels(merged.models, checkedAt, RECENT_MODEL_WINDOW_DAYS);
    for (const addedModel of merged.added) {
      modelDiscoveryLog.unshift({
        id: uid("disc"),
        model_id: addedModel.id,
        label: addedModel.label,
        family: addedModel.family,
        discovered_at: addedModel.discovered_at || checkedAt,
        source: addedModel.source || sourceUsed,
      });
    }
    if (modelDiscoveryLog.length > 30) modelDiscoveryLog.length = 30;

    modelTracker.last_checked_at = checkedAt;
    modelTracker.last_source = sourceUsed;
    modelTracker.last_added_count = merged.added.length;
    modelTracker.check_count += 1;

    return {
      added: merged.added,
      models: switchableModels,
      tracker: { ...modelTracker },
      discovery_log: modelDiscoveryLog.slice(0, 20),
    };
  } finally {
    modelTracker.syncing = false;
  }
}

// Automatically sync real live 30-day releases on startup and every 10 minutes
if (process.env.AIHUB_AUTO_MODEL_SYNC === "1") {
  const sync = () => discoverAndFollowNewModels({ manual: false, includeFallback: false }).catch(() => {});
  sync();
  setInterval(sync, 10 * 60 * 1000).unref();
}

function findModel(id: string): SwitchableModel | undefined {
  return visibleModels().find((m) => m.id === id);
}

// --- Task Runner with Autonomous Skill Creation + Local/Drive File Reading ---
function clearTaskTimers(taskId: string): void {
  const timers = activeTaskTimers.get(taskId);
  if (timers) {
    timers.forEach((t) => clearTimeout(t));
    activeTaskTimers.delete(taskId);
  }
}

function stopTaskWork(taskId: string) {
  clearTaskTimers(taskId);
  activeOllamaRequests.get(taskId)?.abort();
  activeOllamaRequests.delete(taskId);
}

function listWorkspaceTopEntries(projectPath: string): string[] {
  try {
    return fs
      .readdirSync(projectPath, { withFileTypes: true })
      .filter((d) => !d.name.startsWith(".") && d.name !== "node_modules" && d.name !== "dist")
      .slice(0, 8)
      .map((d) => (d.isDirectory() ? `${d.name}/` : d.name));
  } catch {
    return [];
  }
}

function appendAssistantMessage(
  conversationId: string | null,
  providerId: string,
  content: string,
  metadata: Record<string, unknown> = {}
): void {
  if (!conversationId) return;
  const list = messagesByConversation.get(conversationId);
  if (!list) return;
  list.push({
    id: uid("msg"),
    conversation_id: conversationId,
    role: "assistant",
    content,
    provider_id: providerId,
    metadata,
    created_at: nowIso(),
  });
  const conv = conversations.find((c) => c.id === conversationId);
  if (conv) conv.updated_at = nowIso();
}

function buildWorkspaceReply(params: {
  prompt: string;
  modelLabels: string[];
  project: Project;
  selectedFiles: string[];
  externalFiles: ExternalFileAttachment[];
  appliedSkills: SkillDefinition[];
  workspaceEntries: string[];
  collaboration: boolean;
  usageCost: number;
}): string {
  const fileSummaries = params.selectedFiles.map((filePath) => {
    try {
      const resolved = scopedPath(filePath, params.project.path);
      const stat = fs.statSync(resolved);
      if (stat.isFile() && stat.size <= 2_000_000) {
        const text = fs.readFileSync(resolved, "utf-8");
        const lines = text.split(/\r?\n/).length;
        return `- [專案工作區] \`${path.relative(params.project.path, resolved)}\`（${lines} 行，${stat.size} bytes）`;
      }
    } catch {
      // ignore
    }
    return `- [專案工作區] \`${filePath}\``;
  });

  const externalSummaries = params.externalFiles.map((f) => summarizeExternalFile(f));
  const providerLabel = params.modelLabels.join(" + ");
  const parts: string[] = [];

  parts.push(
    params.collaboration
      ? `**多模型流程示範**（${providerLabel}）`
      : `**本機流程示範**（${providerLabel}）`
  );

  if (params.appliedSkills.length > 0) {
    parts.push(
      `**已選取 Skill（${params.appliedSkills.length} 項）**：${params.appliedSkills
        .map((s) => `\`${s.name}\``)
        .join("、")}`
    );
  }

  const allFileLines = [...externalSummaries, ...fileSummaries];
  if (allFileLines.length > 0) {
    parts.push(`**檔案摘要（${allFileLines.length} 項）**：\n${allFileLines.join("\n")}`);
  } else if (params.workspaceEntries.length > 0) {
    parts.push(`**工作區結構**：${params.workspaceEntries.join("、")}`);
  }

  parts.push(
    `**處理結論**\n針對「${params.prompt.slice(0, 160)}${params.prompt.length > 160 ? "…" : ""}」，以上是本機整理結果；並未呼叫模型或修改你的工作檔案。扣除的是 **${params.usageCost} 點示範額度**，不代表 API 用量。`
  );

  return parts.join("\n\n");
}

function launchStepTask(params: {
  providerId: string;
  modelIds: string[];
  modelLabels: string[];
  title: string;
  prompt: string;
  project: Project;
  conversationId: string | null;
  selectedFiles: string[];
  externalFiles: ExternalFileAttachment[];
  appliedSkills: SkillDefinition[];
  collaboration: boolean;
  usageCost: number;
}): TaskRecord {
  const taskId = uid("task");
  const workspaceEntries = listWorkspaceTopEntries(params.project.path);
  const intent = detectSkillCreationIntent(params.prompt);
  const primaryModelLabel = params.modelLabels[0] || "AI CORE";

  // Pre-synthesize skill if this chat prompt asks AI to build a skill
  let plannedSkill: SkillDefinition | null = null;
  if (intent.isSkillCreation) {
    const existingSlugs = listProjectSkills(params.project).map((s) => s.slug);
    plannedSkill = synthesizeSkillFromGoal({
      goal: intent.goal,
      name: intent.requestedName,
      category: intent.category,
      modelLabel: primaryModelLabel,
      projectName: params.project.name,
      existingSlugs,
      nowIso: nowIso(),
    });
  }

  const steps = plannedSkill
    ? buildSkillCreationSteps({
        goal: intent.goal,
        skill: plannedSkill,
        modelLabels: params.modelLabels,
        projectName: params.project.name,
      })
    : buildExecutionSteps({
        prompt: params.prompt,
        modelLabels: params.modelLabels,
        projectName: params.project.name,
        selectedFiles: params.selectedFiles,
        externalFileNames: params.externalFiles.map((f) => f.name),
        appliedSkillNames: params.appliedSkills.map((s) => s.name),
        workspaceEntries,
        collaboration: params.collaboration,
        peerReview: params.collaboration,
      });

  const stepIntervalMs = 420;
  const startedAt = nowIso();
  if (steps.length > 0) {
    steps[0].status = "running";
    steps[0].started_at = startedAt;
  }

  const task: TaskRecord = {
    id: taskId,
    provider_id: params.providerId,
    model_ids: params.modelIds,
    model_labels: params.modelLabels,
    title: plannedSkill ? `自建 Skill · ${plannedSkill.name}` : params.title,
    prompt: params.prompt,
    conversation_id: params.conversationId,
    project_id: params.project.id,
    status: "running",
    stage: "示範中",
    progress: Math.round(100 / Math.max(1, steps.length + 1)),
    steps,
    usage_cost: params.usageCost,
    started_at: startedAt,
    completed_at: null,
    created_at: startedAt,
    error: null,
    metadata: {
      execution_mode: "local_demo",
      selected_files: params.selectedFiles,
      external_files: params.externalFiles.map((f) => ({ name: f.name, source: f.source })),
      applied_skills: params.appliedSkills.map((s) => s.slug),
      skill_creation: Boolean(plannedSkill),
    },
  };

  const timers: NodeJS.Timeout[] = [];
  const startMs = Date.now();
  steps.forEach((step, idx) => {
    const finishAtMs = (idx + 1) * stepIntervalMs;
    const timer = setTimeout(() => {
      if (task.status !== "running") return;
      try {
        const now = nowIso();
        const stepStartMs = step.started_at ? new Date(step.started_at).getTime() : startMs + idx * stepIntervalMs;
        step.status = "done";
        step.completed_at = now;
        step.duration_ms = Math.max(120, Date.now() - stepStartMs);

        const nextStep = steps[idx + 1];
        if (nextStep) {
          nextStep.status = "running";
          nextStep.started_at = now;
          task.stage = "示範中";
          task.progress = Math.min(95, Math.round(((idx + 1) / steps.length) * 100));
        } else {
          task.progress = 100;
          task.stage = "示範完成";
          task.status = "completed";
          task.completed_at = now;
          const totalDurationMs = Math.max(400, Date.now() - startMs);

          if (plannedSkill) {
            const { filePath } = resolveSafeSkillFilePath(params.project.path, plannedSkill.slug);
            if (fs.existsSync(filePath)) throw new Error("同名 Skill 已存在，未覆寫。");
            const saved = persistProjectSkill(params.project, plannedSkill.slug, plannedSkill.content);
            broadcastVisualEvent({ type: "add", filePath: saved.relative_path, charCount: saved.content.length, source: "skill-write" });
            const reply = [
              `**已用本機範本建立 Skill：「${saved.name}」**`,
              `- 檔案位置：\`${saved.relative_path}\``,
              `- 技能分類：**${SKILL_CATEGORIES[saved.category].label}** · 觸發詞：${saved.triggers.map((t) => `\`${t}\``).join("、")}`,
              `- 摘要說明：${saved.description}`,
              `你可以在下方直接點選 **「在技能庫編輯」** 檢視完整 \`SKILL.md\` 內容，或點擊 **「立即掛載到對話」** 開始套用此技能。`,
            ].join("\n\n");

            appendAssistantMessage(params.conversationId, params.providerId, reply, {
              task_id: taskId,
              model_ids: params.modelIds,
              model_labels: params.modelLabels,
              usage_cost: params.usageCost,
              execution_mode: "local_demo",
              created_skill: {
                slug: saved.slug,
                name: saved.name,
                category: saved.category,
                relative_path: saved.relative_path,
                triggers: saved.triggers,
              },
              thinking: {
                task_id: taskId,
                steps: steps.map((s) => ({ ...s })),
                total_duration_ms: totalDurationMs,
                model_labels: params.modelLabels,
                usage_cost: params.usageCost,
              },
            });
          } else {
            const reply = buildWorkspaceReply({
              prompt: params.prompt,
              modelLabels: params.modelLabels,
              project: params.project,
              selectedFiles: params.selectedFiles,
              externalFiles: params.externalFiles,
              appliedSkills: params.appliedSkills,
              workspaceEntries,
              collaboration: params.collaboration,
              usageCost: params.usageCost,
            });

            appendAssistantMessage(params.conversationId, params.providerId, reply, {
              task_id: taskId,
              model_ids: params.modelIds,
              model_labels: params.modelLabels,
              usage_cost: params.usageCost,
              execution_mode: "local_demo",
              applied_skills: params.appliedSkills.map((s) => ({ slug: s.slug, name: s.name })),
              thinking: {
                task_id: taskId,
                steps: steps.map((s) => ({ ...s })),
                total_duration_ms: totalDurationMs,
                model_labels: params.modelLabels,
                usage_cost: params.usageCost,
              },
            });
          }

          clearTaskTimers(taskId);
          persistWorkspace();
        }
      } catch (error) {
        console.error("[AI Hub task]", error);
        finishStoppedTask(task, "failed", error instanceof Error ? error.message : "本機任務失敗");
        try { persistWorkspace(); } catch (saveError) { console.error("[AI Hub save]", saveError); }
      }
    }, finishAtMs);
    timers.push(timer);
  });

  tasks.unshift(task);
  activeTaskTimers.set(taskId, timers);
  return task;
}

// --- Express App ---
const app = express();
app.use(express.json({ limit: "16mb" }));

const wrap =
  (fn: (req: Request, res: Response, next: NextFunction) => Promise<void> | void) =>
  (req: Request, res: Response, next: NextFunction) => {
    Promise.resolve(fn(req, res, next)).catch(next);
  };

app.use((_req, res, next) => {
  res.setHeader("X-Content-Type-Options", "nosniff");
  next();
});

// --- Health & Public Firebase Config ---
app.get("/api/health", (_req, res) => {
  res.json({ ok: true, version: APP_VERSION });
});

app.get("/api/firebase-config", (_req, res) => {
  const cfgPath = path.join(ROOT_DIR, "firebase-applet-config.json");
  if (!fs.existsSync(cfgPath)) {
    res.status(404).json({ error: "Google Drive 尚未完成設定。" });
    return;
  }
  try {
    const raw = JSON.parse(fs.readFileSync(cfgPath, "utf-8"));
    res.json({
      projectId: raw.projectId || "",
      appId: raw.appId || "",
      apiKey: raw.apiKey || "",
      authDomain: raw.authDomain || "",
      storageBucket: raw.storageBucket || "",
      messagingSenderId: raw.messagingSenderId || "",
      oAuthClientId: raw.oAuthClientId || "",
    });
  } catch {
    res.status(500).json({ error: "無法讀取 Firebase 設定檔。" });
  }
});

// --- Bootstrap ---
app.get("/api/bootstrap", (_req, res) => {
  const project = projects[0];
  res.json({
    version: APP_VERSION,
    execution_mode: "local_demo",
    projects,
    conversations: conversations.filter((c) => !c.archived),
    models: visibleModels(),
    vendor_groups: groupModelsByVendor(visibleModels()),
    vendor_catalog: MODEL_VENDOR_META,
    model_tracker: { ...modelTracker },
    discovery_log: modelDiscoveryLog.slice(0, 15),
    usage: getUsagePayload(),
    skills: listProjectSkills(project),
    ollama_supported: true,
    skill_categories: SKILL_CATEGORIES,
    tasks: tasks.filter((t) => ["queued", "running", "cancelling"].includes(t.status)),
  });
});

// --- Models & Quota ---
app.get("/api/usage", (_req, res) => {
  res.json(getUsagePayload());
});

app.post("/api/usage/reset", (_req, res) => {
  usageState = createInitialUsageState(nowIso());
  persistWorkspace();
  res.json(getUsagePayload());
});

app.get("/api/models", (_req, res) => {
  res.json({
    models: visibleModels(),
    vendor_groups: groupModelsByVendor(visibleModels()),
    vendor_catalog: MODEL_VENDOR_META,
    tracker: { ...modelTracker },
    discovery_log: modelDiscoveryLog.slice(0, 15),
  });
});

app.post(
  "/api/models/sync",
  wrap(async (_req, res) => {
    const result = await discoverAndFollowNewModels({ manual: true, includeFallback: false });
    res.json({
      ...result,
      models: visibleModels(),
      vendor_groups: groupModelsByVendor(visibleModels()),
    });
  })
);

app.post("/api/models/register", (req, res) => {
  const rawId = String(req.body?.id || "").trim();
  const rawLabel = String(req.body?.label || rawId).trim() || rawId;
  const rawFamily = req.body?.family ? String(req.body.family).trim() : null;
  if (!rawId) throw new ApiError(400, "請輸入模型 ID（例如 google/gemini-4-neon 或 openai/gpt-6.2-astra-pro）。");
  if (rawId === demoModel.id) throw new ApiError(400, "這個 ID 保留給本機示範。");
  const context = Number(req.body?.context_k ?? 256);
  if (!Number.isFinite(context)) throw new ApiError(400, "上下文長度必須是數字。");
  const family = inferModelFamily(`${rawId} ${rawLabel}`, rawFamily);
  const incoming: SwitchableModel = {
    id: rawId,
    label: rawLabel,
    short_label: makeShortLabel(rawLabel),
    family,
    provider_group: inferProviderGroup(family),
    kind: "cloud",
    available: true,
    detail: "手動加入的目錄項目 · 不代表模型已連線",
    context_k: Math.max(16, Math.min(2000, context)),
    released_at: nowIso().slice(0, 10),
    source: "manual-register",
    cost_weight: 1,
  };
  const checkedAt = nowIso();
  const merged = mergeDiscoveredModels(switchableModels, [incoming], checkedAt);
  switchableModels = merged.models;
  res.status(201).json({
    added: merged.added,
    models: visibleModels(),
    vendor_groups: groupModelsByVendor(visibleModels()),
    tracker: { ...modelTracker },
    discovery_log: modelDiscoveryLog.slice(0, 15),
  });
});

// --- Skills Studio API (.aihub/skills/<slug>/SKILL.md) ---
app.get("/api/skills", (req, res) => {
  const project = getProject(req.query.project_id ? String(req.query.project_id) : null);
  res.json({
    skills: listProjectSkills(project),
    categories: SKILL_CATEGORIES,
    skills_root: ".aihub/skills",
  });
});

app.post("/api/skills/generate", (req, res) => {
  const project = getProject(req.body?.project_id);
  const goal = String(req.body?.goal || "").trim();
  if (!goal) throw new ApiError(400, "請輸入想讓 AI 建立的 Skill 用途或目標。");
  const name = req.body?.name ? String(req.body.name).trim() : undefined;
  const category = req.body?.category && req.body.category !== "AUTO" ? normalizeSkillCategory(req.body.category) : undefined;
  const modelLabel = req.body?.model_label ? String(req.body.model_label).trim() : "Gemini 4 Neon";

  const existingSlugs = listProjectSkills(project).map((s) => s.slug);
  const generated = synthesizeSkillFromGoal({
    goal,
    name,
    category,
    modelLabel,
    projectName: project.name,
    existingSlugs,
    nowIso: nowIso(),
  });

  const saved = persistProjectSkill(project, generated.slug, generated.content);
  broadcastVisualEvent({
    type: "add",
    filePath: saved.relative_path,
    charCount: saved.content.length,
    source: "skill-studio",
    modelLabel,
  });

  res.status(201).json({
    skill: saved,
    skills: listProjectSkills(project),
  });
});

app.post("/api/skills", (req, res) => {
  const project = getProject(req.body?.project_id);
  const name = String(req.body?.name || "").trim();
  const contentInput = req.body?.content ? String(req.body.content) : "";
  if (!name && !contentInput) throw new ApiError(400, "請填寫 Skill 名稱或內容。");

  const existingSlugs = listProjectSkills(project).map((s) => s.slug);
  const slug = ensureUniqueSlug(sanitizeSkillSlug(String(req.body?.slug || name || "custom-skill")), existingSlugs);
  const category = normalizeSkillCategory(req.body?.category);
  const triggers = Array.isArray(req.body?.triggers)
    ? req.body.triggers.map((t: unknown) => String(t).trim()).filter(Boolean)
    : String(req.body?.triggers || "")
        .split(/[,、\n]/)
        .map((s) => s.trim())
        .filter(Boolean);

  const finalContent = contentInput.trim()
    ? contentInput
    : serializeSkillMarkdown({
        name: name || slug,
        description: String(req.body?.description || "自訂技能規範").trim(),
        category,
        triggers,
        origin: "user",
        enabled: req.body?.enabled !== false,
        body: String(req.body?.body || `# ${name || slug}\n\n## 執行步驟\n1. 依此規範完成任務。`),
      });

  const saved = persistProjectSkill(project, slug, finalContent);
  broadcastVisualEvent({
    type: "add",
    filePath: saved.relative_path,
    charCount: saved.content.length,
    source: "skill-manual",
  });
  res.status(201).json({ skill: saved, skills: listProjectSkills(project) });
});

app.put("/api/skills/:slug", (req, res) => {
  const project = getProject(req.body?.project_id);
  const slug = String(req.params.slug || "").trim();
  let safe;
  try {
    safe = resolveSafeSkillFilePath(project.path, slug);
  } catch (err) {
    throw new ApiError(400, err instanceof Error ? err.message : "無效的 Skill 代碼。");
  }
  if (!fs.existsSync(safe.filePath)) {
    throw new ApiError(404, "找不到指定的 Skill。");
  }

  let nextContent = typeof req.body?.content === "string" ? req.body.content : fs.readFileSync(safe.filePath, "utf-8");
  if (typeof req.body?.enabled === "boolean" && typeof req.body?.content !== "string") {
    if (/^enabled:\s*(?:true|false)/im.test(nextContent)) {
      nextContent = nextContent.replace(/^enabled:\s*(?:true|false)/im, `enabled: ${req.body.enabled ? "true" : "false"}`);
    } else if (nextContent.startsWith("---\n")) {
      nextContent = nextContent.replace(/^---\n/, `---\nenabled: ${req.body.enabled ? "true" : "false"}\n`);
    }
  }

  const saved = persistProjectSkill(project, slug, nextContent);
  broadcastVisualEvent({
    type: "add",
    filePath: saved.relative_path,
    charCount: Math.max(100, saved.content.length),
    source: "skill-edit",
  });
  res.json({ skill: saved, skills: listProjectSkills(project) });
});

app.delete("/api/skills/:slug", (req, res) => {
  const project = getProject(req.query.project_id ? String(req.query.project_id) : null);
  const slug = String(req.params.slug || "").trim();
  let safe;
  try {
    safe = resolveSafeSkillFilePath(project.path, slug);
  } catch (err) {
    throw new ApiError(400, err instanceof Error ? err.message : "無效的 Skill 代碼。");
  }
  const deleted = deleteProjectSkill(project, slug);
  if (!deleted) throw new ApiError(404, "找不到指定的 Skill。");
  broadcastVisualEvent({
    type: "delete",
    filePath: safe.relativePath,
    charCount: 200,
    source: "skill-delete",
  });
  res.json({ deleted: true, skills: listProjectSkills(project) });
});

// --- Google Drive Read-Only Proxy (Client-Side Bearer Token) ---
function extractBearerToken(req: Request): string {
  const header = String(req.headers.authorization || "").trim();
  if (!header.startsWith("Bearer ") || header.length < 20) {
    throw new ApiError(401, "請先使用 Google 帳號登入以讀取雲端硬碟檔案。");
  }
  return header;
}

app.get(
  "/api/drive/files",
  wrap(async (req, res) => {
    const authHeader = extractBearerToken(req);
    const folderId = req.query.folder_id ? String(req.query.folder_id) : null;
    const search = req.query.q ? String(req.query.q) : null;
    const query = buildDriveQuery({ folderId, search });

    const url = new URL("https://www.googleapis.com/drive/v3/files");
    url.searchParams.set("q", query);
    url.searchParams.set("pageSize", "40");
    url.searchParams.set("orderBy", "folder,modifiedTime desc");
    url.searchParams.set("fields", "files(id,name,mimeType,size,modifiedTime,webViewLink,iconLink)");

    const driveRes = await fetch(url.toString(), {
      headers: { Authorization: authHeader, Accept: "application/json" },
    });

    if (driveRes.status === 401 || driveRes.status === 403) {
      throw new ApiError(401, "Google 雲端硬碟憑證已過期或權限不足，請重新登入。");
    }
    if (!driveRes.ok) {
      throw new ApiError(502, `無法讀取 Google 雲端硬碟清單（HTTP ${driveRes.status}）。`);
    }

    const data = (await driveRes.json()) as { files?: Array<Record<string, unknown>> };
    res.json({
      files: Array.isArray(data.files) ? data.files : [],
    });
  })
);

app.get(
  "/api/drive/files/:id/content",
  wrap(async (req, res) => {
    const authHeader = extractBearerToken(req);
    const fileId = String(req.params.id || "").trim();
    if (!isValidDriveFileId(fileId)) {
      throw new ApiError(400, "無效的 Google 雲端硬碟檔案 ID。");
    }

    const metaUrl = `https://www.googleapis.com/drive/v3/files/${encodeURIComponent(
      fileId
    )}?fields=id,name,mimeType,size,modifiedTime,webViewLink`;
    const metaRes = await fetch(metaUrl, {
      headers: { Authorization: authHeader, Accept: "application/json" },
    });
    if (metaRes.status === 401 || metaRes.status === 403) {
      throw new ApiError(401, "Google 雲端硬碟憑證已過期，請重新登入。");
    }
    if (!metaRes.ok) {
      throw new ApiError(404, "找不到指定的 Google 雲端硬碟檔案。");
    }

    const meta = (await metaRes.json()) as {
      id: string;
      name: string;
      mimeType: string;
      size?: string;
      webViewLink?: string;
    };

    if (isGoogleFolderMime(meta.mimeType)) {
      throw new ApiError(400, "所選項目是資料夾，請進入資料夾後選取檔案。");
    }

    const exportMime = getDriveExportMimeType(meta.mimeType);
    const contentUrl = exportMime
      ? `https://www.googleapis.com/drive/v3/files/${encodeURIComponent(fileId)}/export?mimeType=${encodeURIComponent(exportMime)}`
      : `https://www.googleapis.com/drive/v3/files/${encodeURIComponent(fileId)}?alt=media`;

    const contentRes = await fetch(contentUrl, {
      headers: { Authorization: authHeader },
    });
    if (!contentRes.ok) {
      throw new ApiError(502, "無法下載此雲端檔案內容（可能為不支援匯出的格式）。");
    }

    const arrayBuf = await contentRes.arrayBuffer();
    const buf = Buffer.from(arrayBuf).subarray(0, 512_000);
    const isBinary = !exportMime && buf.subarray(0, 4096).includes(0);
    const text = isBinary ? "" : buf.toString("utf-8").slice(0, 16_000);

    broadcastVisualEvent({
      type: "read",
      filePath: `drive/${meta.name}`,
      charCount: 0,
      source: "google-drive",
    });

    res.json({
      id: meta.id,
      name: meta.name,
      mimeType: meta.mimeType,
      size: Number(meta.size || buf.length),
      webViewLink: meta.webViewLink || "",
      binary: isBinary,
      content: text,
    });
  })
);

// --- Visual Network Stream & Project Graph ---
app.get("/api/project-graph", (req, res) => {
  const project = getProject(req.query.project_id ? String(req.query.project_id) : null);
  const graph = buildProjectGraph(project.path, 36);
  res.json({
    project_id: project.id,
    project_name: project.name,
    ...graph,
    recent_events: recentVisualEvents.slice(0, 20),
  });
});

app.get("/api/visual-events/stream", (req, res) => {
  res.setHeader("Content-Type", "text/event-stream; charset=utf-8");
  res.setHeader("Cache-Control", "no-cache, no-transform");
  res.setHeader("Connection", "keep-alive");
  res.setHeader("X-Accel-Buffering", "no");
  res.flushHeaders?.();

  visualStreamClients.add(res);
  res.write(`event: ready\ndata: ${JSON.stringify({ ok: true, connected_at: nowIso() })}\n\n`);

  const keepAlive = setInterval(() => {
    try {
      res.write(": ping\n\n");
    } catch {
      clearInterval(keepAlive);
      visualStreamClients.delete(res);
    }
  }, 20_000);

  req.on("close", () => {
    clearInterval(keepAlive);
    visualStreamClients.delete(res);
  });
});

app.post("/api/visual-events/emit", (req, res) => {
  const type = req.body?.type;
  const filePath = String(req.body?.filePath || req.body?.file_path || "server.ts");
  const charCount = Number(req.body?.charCount ?? req.body?.char_count ?? 0);
  const source = String(req.body?.source || "api");
  const modelLabel = req.body?.modelLabel ? String(req.body.modelLabel) : undefined;
  const event = broadcastVisualEvent({ type, filePath, charCount, source, modelLabel });
  res.status(201).json(event);
});

// --- Conversations & Workspace Files ---
app.get("/api/conversations", (_req, res) => {
  res.json(conversations.filter((c) => !c.archived));
});

app.get("/api/conversations/:id", (req, res) => {
  const conversation = conversations.find((c) => c.id === req.params.id);
  if (!conversation) throw new ApiError(404, "找不到對話。");
  const project = getProject(conversation.project_id);
  res.json({
    conversation,
    messages: messagesByConversation.get(conversation.id) || [],
    tasks: tasks.filter((t) => t.conversation_id === conversation.id),
    usage: getUsagePayload(),
    skills: listProjectSkills(project),
  });
});

app.post("/api/conversations", (req, res) => {
  const project = getProject(req.body?.project_id);
  const title = String(req.body?.title || "新對話").trim() || "新對話";
  const conv: Conversation = {
    id: uid("conv"),
    project_id: project.id,
    title,
    archived: false,
    created_at: nowIso(),
    updated_at: nowIso(),
  };
  conversations.unshift(conv);
  messagesByConversation.set(conv.id, []);
  persistWorkspace();
  res.status(201).json(conv);
});

app.delete("/api/conversations/:id", (req, res) => {
  const idx = conversations.findIndex((c) => c.id === req.params.id);
  if (idx === -1) throw new ApiError(404, "找不到對話。");
  const [removed] = conversations.splice(idx, 1);
  messagesByConversation.delete(removed.id);
  for (let taskIndex = tasks.length - 1; taskIndex >= 0; taskIndex--) {
    if (tasks[taskIndex].conversation_id === removed.id) {
      const task = tasks[taskIndex];
      finishStoppedTask(task, "cancelled", "對話已刪除");
      tasks.splice(taskIndex, 1);
    }
  }
  const taskIds = new Set(tasks.map(task => task.id));
  for (let index = taskFeedbackHistory.length - 1; index >= 0; index--) {
    if (!taskIds.has(taskFeedbackHistory[index].task_id)) taskFeedbackHistory.splice(index, 1);
  }
  persistWorkspace();
  res.json({ deleted: true });
});

app.get("/api/files", (req, res) => {
  const project = getProject(req.query.project_id ? String(req.query.project_id) : null);
  const rawPath = req.query.path ? String(req.query.path) : project.path;
  const target = scopedPath(rawPath, project.path);
  if (!fs.existsSync(target) || !fs.statSync(target).isDirectory()) {
    throw new ApiError(400, "路徑不是資料夾。");
  }
  const entries = fs
    .readdirSync(target, { withFileTypes: true })
    .filter((d) => !["node_modules", ".git", "dist", "data", "runtime"].includes(d.name) && !d.name.startsWith(path.basename(STATE_FILE)))
    .map((d) => {
      const fullPath = path.join(target, d.name);
      try {
        const stat = fs.statSync(fullPath);
        return {
          name: d.name,
          path: fullPath,
          is_dir: d.isDirectory(),
          size: stat.size,
          modified_at: stat.mtime.toISOString(),
        };
      } catch {
        return null;
      }
    })
    .filter((item): item is NonNullable<typeof item> => item !== null)
    .sort((a, b) => Number(b.is_dir) - Number(a.is_dir) || a.name.localeCompare(b.name))
    .slice(0, 500);

  const parentDir = path.dirname(target);
  res.json({
    project,
    path: target,
    parent: target !== project.path && pathInside(parentDir, project.path) ? parentDir : null,
    entries,
  });
});

app.get("/api/file", (req, res) => {
  const project = getProject(req.query.project_id ? String(req.query.project_id) : null);
  const target = scopedPath(String(req.query.path || ""), project.path);
  if (!fs.existsSync(target) || !fs.statSync(target).isFile()) {
    throw new ApiError(400, "檔案不存在。");
  }
  const stat = fs.statSync(target);
  if (stat.size > 2_000_000) throw new ApiError(400, "預覽上限為 2 MB。");
  const buf = fs.readFileSync(target);
  const isBinary = buf.subarray(0, 4096).includes(0);
  const relPath = path.relative(project.path, target).replace(/\\/g, "/");
  broadcastVisualEvent({ type: "read", filePath: relPath, charCount: 0, source: "file-preview" });
  res.json({
    path: target,
    binary: isBinary,
    size: buf.length,
    content: isBinary ? "" : buf.toString("utf-8"),
  });
});

// Local provider is opt-in. Only chat text from this conversation is sent.
app.get("/api/ollama/models", wrap(async (_req, res) => {
  try {
    discoveredOllamaModels = new Set(await listOllamaModels());
    res.json({ models: [...discoveredOllamaModels] });
  } catch {
    discoveredOllamaModels.clear();
    throw new ApiError(503, "找不到本機 Ollama。請先啟動 Ollama，再重新整理模型清單。");
  }
}));

function startOllamaTask(conversation: Conversation, model: string, prompt: string) {
  if (!discoveredOllamaModels.has(model)) throw new ApiError(400, "請先連線並選擇已安裝的 Ollama 模型。");
  if (tasks.some(task => task.conversation_id === conversation.id && task.metadata.execution_mode === "ollama_local" && activeStatuses.includes(task.status))) {
    throw new ApiError(409, "此對話已有 Ollama 任務，請等它完成或先停止。");
  }
  const startedAt = nowIso();
  const task: TaskRecord = {
    id: uid("task"), provider_id: model, model_ids: [model], model_labels: [`Ollama · ${model}`],
    title: model, prompt, conversation_id: conversation.id, project_id: conversation.project_id,
    status: "running", stage: "等待本機 Ollama 回覆", progress: 0, steps: [], usage_cost: 0,
    started_at: startedAt, completed_at: null, created_at: startedAt, error: null,
    metadata: { execution_mode: "ollama_local" },
  };
  const message: ChatMessage = {
    id: uid("msg"), conversation_id: conversation.id, role: "user", content: prompt, provider_id: model,
    created_at: startedAt, metadata: { execution_mode: "ollama_local", task_id: task.id },
  };
  const list = messagesByConversation.get(conversation.id) ?? [];
  const completed = new Set(tasks.filter(item => item.conversation_id === conversation.id && item.status === "completed").map(item => item.id));
  const candidates = list
    .filter(turn => turn.provider_id === model && turn.metadata.execution_mode === "ollama_local" &&
      (turn.role === "user" || turn.role === "assistant") && completed.has(String(turn.metadata.task_id)))
    .slice(-10);
  const history: Array<{ role: "user" | "assistant"; content: string }> = [];
  let budget = 24_000;
  for (const turn of candidates.reverse()) {
    if (turn.content.length > budget) break;
    history.unshift({ role: turn.role as "user" | "assistant", content: turn.content });
    budget -= turn.content.length;
  }
  if (history[0]?.role === "assistant") history.shift();
  history.push({ role: "user", content: prompt });
  const previous = { title: conversation.title, updated_at: conversation.updated_at };
  list.push(message);
  messagesByConversation.set(conversation.id, list);
  if (conversation.title === "新對話") conversation.title = prompt.slice(0, 24) + (prompt.length > 24 ? "…" : "");
  conversation.updated_at = startedAt;
  tasks.unshift(task);
  try {
    persistWorkspace();
  } catch (error) {
    tasks.shift();
    list.pop();
    Object.assign(conversation, previous);
    throw error;
  }
  const controller = new AbortController();
  activeOllamaRequests.set(task.id, controller);
  void (async () => {
    try {
      const reply = await chatWithOllama(model, history, controller.signal);
      if (task.status !== "running") return;
      appendAssistantMessage(conversation.id, model, reply, {
        task_id: task.id, execution_mode: "ollama_local", model_labels: [`Ollama · ${model}`],
      });
      task.status = "completed";
      task.stage = "本機推論完成";
      task.progress = 100;
      task.completed_at = nowIso();
      persistWorkspace();
    } catch (error) {
      if (task.status !== "running" && task.status !== "completed") return;
      const reason = error instanceof Error && error.name === "TimeoutError"
        ? "Ollama 回覆逾時。"
        : error instanceof Error && error.message.startsWith("Ollama")
          ? error.message : "無法完成本機 Ollama 任務，請確認服務仍在執行。";
      finishStoppedTask(task, "failed", reason);
      try { persistWorkspace(); } catch (saveError) { console.error("[AI Hub save]", saveError); }
    } finally {
      activeOllamaRequests.delete(task.id);
    }
  })();
  return { message, tasks: [task], usage: getUsagePayload(), usage_cost: 0 };
}

// --- Chat Execution Route ---
app.post("/api/run", (req, res) => {
  const prompt = String(req.body?.prompt || "").trim();
  if (!prompt) throw new ApiError(400, "請輸入訊息。");
  if (prompt.length > 16000) throw new ApiError(400, "訊息長度上限為 16,000 字元。");

  const conversationId = String(req.body?.conversation_id || "");
  const conversation = conversations.find((c) => c.id === conversationId);
  if (!conversation) throw new ApiError(400, "找不到對話。");
  if (req.body?.execution_mode === "ollama_local") {
    if (["selected_files", "external_files", "skill_slugs"].some(key => Array.isArray(req.body?.[key]) && req.body[key].length)) {
      throw new ApiError(400, "Ollama 模式只傳送對話文字，請先移除檔案與 Skill。");
    }
    res.status(202).json(startOllamaTask(conversation, String(req.body?.ollama_model ?? ""), prompt));
    return;
  }

  const project = getProject(req.body?.project_id || conversation.project_id);
  const rawProviders: unknown[] = Array.isArray(req.body?.provider_ids) ? req.body.provider_ids : [];
  const providerIds: string[] = [...new Set(rawProviders.map((item) => String(item)).filter(Boolean))];
  if (!providerIds.length) throw new ApiError(400, "請至少選擇一個模型。");

  const resolvedModels = providerIds.map((id) => {
    const model = findModel(id);
    if (!model) throw new ApiError(400, "模型不在目前清單，請重新選擇。");
    return model;
  });

  const rawFiles: unknown[] = Array.isArray(req.body?.selected_files) ? req.body.selected_files : [];
  const selectedFiles: string[] = rawFiles.slice(0, 16).map((item) => String(item));
  for (const filePath of selectedFiles) {
    scopedPath(filePath, project.path);
  }

  const externalFiles = sanitizeExternalAttachments(req.body?.external_files);
  const explicitSkillSlugs: string[] = Array.isArray(req.body?.skill_slugs)
    ? req.body.skill_slugs.map((s: unknown) => String(s).trim()).filter(Boolean)
    : [];
  const projectSkills = listProjectSkills(project);
  const appliedSkills = matchSkillsForPrompt(prompt, projectSkills, explicitSkillSlugs);

  const collaboration = Boolean(req.body?.collaboration) || resolvedModels.length > 1;
  const consumed = consumeUsage(usageState, {
    models: resolvedModels,
    promptLength: prompt.length,
    fileCount: selectedFiles.length + externalFiles.length,
    collaboration,
    nowIso: nowIso(),
  });
  usageState = consumed.usage;

  const userMessage: ChatMessage = {
    id: uid("msg"),
    conversation_id: conversation.id,
    role: "user",
    content: prompt,
    provider_id: null,
    metadata: {
      selected_files: selectedFiles,
      external_files: externalFiles.map((f) => ({ name: f.name, source: f.source })),
      applied_skills: appliedSkills.map((s) => ({ slug: s.slug, name: s.name })),
      model_ids: providerIds,
    },
    created_at: nowIso(),
  };
  const msgList = messagesByConversation.get(conversation.id) || [];
  msgList.push(userMessage);
  messagesByConversation.set(conversation.id, msgList);

  if (conversation.title === "新對話") {
    conversation.title = prompt.slice(0, 24) + (prompt.length > 24 ? "…" : "");
  }
  conversation.updated_at = nowIso();

  const modelLabels = resolvedModels.map((m) => m.label);
  const createdTask = launchStepTask({
    providerId: collaboration ? "collaboration" : resolvedModels[0].id,
    modelIds: resolvedModels.map((m) => m.id),
    modelLabels,
    title: collaboration ? `多模型協作 (${resolvedModels.length})` : `${resolvedModels[0].short_label}`,
    prompt,
    project,
    conversationId: conversation.id,
    selectedFiles,
    externalFiles,
    appliedSkills,
    collaboration,
    usageCost: consumed.costUnits,
  });

  try {
    persistWorkspace();
  } catch (error) {
    finishStoppedTask(createdTask, "failed", "無法儲存本機資料");
    throw error;
  }
  res.status(202).json({
    message: userMessage,
    tasks: [createdTask],
    usage: getUsagePayload(),
    usage_cost: consumed.costUnits,
  });
});

app.post("/api/tasks/:id/cancel", (req, res) => {
  const task = tasks.find((t) => t.id === req.params.id);
  if (!task || !["queued", "running", "cancelling"].includes(task.status)) {
    res.status(404).json({ cancel_requested: false });
    return;
  }
  finishStoppedTask(task, "cancelled", "已停止");
  persistWorkspace();
  res.status(202).json({ cancel_requested: true });
});

app.post("/api/tasks/:id/feedback", (req, res) => {
  if (!tasks.some(task => task.id === req.params.id)) throw new ApiError(404, "找不到任務。");
  if (typeof req.body?.success !== "boolean") throw new ApiError(400, "缺少 success。");
  const entry = {
    task_id: req.params.id,
    success: req.body.success,
    note: String(req.body?.note || ""),
    created_at: nowIso(),
  };
  taskFeedbackHistory.push(entry);
  persistWorkspace();
  res.json(entry);
});

app.use("/api", (_req, _res) => {
  throw new ApiError(404, "找不到 API。");
});

// Static frontend serving from /web
app.use(express.static(WEB_DIR, { maxAge: 0 }));
app.get("*", (req, res) => {
  if (/\.[a-z0-9]+$/i.test(req.path)) {
    res.status(404).end();
    return;
  }
  res.sendFile(path.join(WEB_DIR, "index.html"));
});

app.use((err: unknown, _req: Request, res: Response, _next: NextFunction) => {
  if (err instanceof SyntaxError && (err as { status?: number }).status === 400) {
    res.status(400).json({ error: "請提供有效的 JSON。" });
    return;
  }
  if (err instanceof ApiError) {
    res.status(err.status).json({ error: err.message, ...err.details });
    return;
  }
  const message = err instanceof Error ? err.message : String(err);
  console.error("[AI Hub Server Error]", err);
  res.status(500).json({ error: `伺服器錯誤：${message}` });
});

app.listen(PORT, HOST, () => {
  console.log(`AI Hub running at http://${HOST}:${PORT}/`);
});
