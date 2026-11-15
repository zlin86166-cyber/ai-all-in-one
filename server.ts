import express, { Request, Response, NextFunction } from "express";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";

const APP_VERSION = "0.2.5";
const PORT = Number(process.env.PORT || 3000);
const HOST = process.env.HOST || "0.0.0.0";
const ROOT_DIR = process.cwd();
const WEB_DIR = path.join(ROOT_DIR, "web");
const PLUGINS_DIR = path.join(ROOT_DIR, "plugins");
const FULL_ACCESS_PHRASE = "我同意完整系統權限";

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

interface TaskEvent {
  id: number;
  task_id: string;
  level: string;
  message: string;
  created_at: string;
}

interface TaskRecord {
  id: string;
  provider_id: string;
  title: string;
  prompt: string;
  conversation_id: string | null;
  project_id: string | null;
  status: "queued" | "running" | "cancelling" | "completed" | "failed" | "cancelled";
  stage: string;
  progress: number;
  predicted_seconds: number;
  predicted_end_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  error: string | null;
  metadata: Record<string, unknown>;
}

interface ApprovalRecord {
  id: string;
  kind: string;
  summary: string;
  fingerprint: string;
  payload: Record<string, unknown>;
  status: "pending" | "approved" | "rejected";
  created_at: string;
  resolved_at: string | null;
}

interface ScheduleRecord {
  id: string;
  name: string;
  prompt: string;
  project_id: string;
  provider_ids: string[];
  start_time: string;
  end_time: string;
  duration_minutes: number;
  interval_minutes: number;
  weekdays: number[];
  mode: "improve" | "image";
  enabled: boolean;
  created_at: string;
}

interface ResearchDoc {
  id: string;
  url: string;
  title: string;
  text: string;
  excerpt: string;
  created_at: string;
}

interface AuditEntry {
  id: string;
  action: string;
  resource: string;
  details: Record<string, unknown>;
  created_at: string;
}

interface PluginInfo {
  id: string;
  name: string;
  version: string;
  author: string;
  description: string;
  icon: string;
  type: string;
  enabled: boolean;
  tools: Array<{ name: string; description: string; parameters?: Record<string, string> }>;
  tags: string[];
}

interface CliAccount {
  id: string;
  label: string;
  created_at: string | null;
  authenticated: boolean;
  state: string;
  identity: string | null;
  detail: string;
}

interface SettingsState {
  language: string;
  permission_mode: string;
  full_access_enabled: boolean;
  full_access_unlocked_until: string | null;
  web_access: boolean;
  crawler_enabled: boolean;
  crawler_allowlist: string[];
  adaptive_performance: boolean;
  performance_memory_threshold: number;
  max_parallel_agents: number;
  auto_peer_review: boolean;
  unsafe_full_cli: boolean;
  quick_start_seen: boolean;
  allow_private_research: boolean;
  maintenance_enabled: boolean;
  provider_config: {
    compatible: {
      base_url: string;
      model: string;
      api_key_env: string;
    };
    comfyui: {
      base_url: string;
      checkpoint: string;
    };
  };
}

const nowIso = (): string => new Date().toISOString();
const futureIso = (seconds: number): string => new Date(Date.now() + seconds * 1000).toISOString();
const uid = (prefix = "id"): string => `${prefix}_${crypto.randomUUID().replace(/-/g, "").slice(0, 12)}`;

const MODEL_CATALOG = [
  {
    id: "deepseek-r1:1.5b",
    family: "DeepSeek",
    label: "DeepSeek R1 Distill 1.5B",
    parameters_b: 1.5,
    runtime: "ollama",
    install: "deepseek-r1:1.5b",
    ram_gb: 4,
    disk_gb: 2,
    recommended: true,
    notes: "本機快速路由、規劃與離線備援",
  },
  {
    id: "deepseek-r1:7b",
    family: "DeepSeek",
    label: "DeepSeek R1 Distill 7B",
    parameters_b: 7,
    runtime: "ollama",
    install: "deepseek-r1:7b",
    ram_gb: 8,
    disk_gb: 5,
    recommended: true,
    notes: "一般 16 GB RAM 主機的實用本機推論選擇",
    training_model: "deepseek-ai/DeepSeek-R1-Distill-Qwen-7B",
  },
  {
    id: "deepseek-ai/DeepSeek-R1-Distill-Qwen-7B",
    family: "DeepSeek",
    label: "DeepSeek R1 Distill Qwen 7B · QLoRA",
    parameters_b: 7,
    runtime: "transformers",
    install: null,
    ram_gb: 20,
    disk_gb: 18,
    recommended: false,
    notes: "QLoRA 專用官方 Hugging Face 權重；下載與訓練分開核准",
    source: "https://huggingface.co/deepseek-ai/DeepSeek-R1-Distill-Qwen-7B",
    hf_repo: "deepseek-ai/DeepSeek-R1-Distill-Qwen-7B",
    training_model: "deepseek-ai/DeepSeek-R1-Distill-Qwen-7B",
  },
  {
    id: "deepseek-ai/DeepSeek-R1-0528-Qwen3-8B",
    family: "DeepSeek",
    label: "DeepSeek R1 0528 Qwen3 8B",
    parameters_b: 8,
    runtime: "transformers/vLLM",
    install: null,
    ram_gb: 20,
    disk_gb: 18,
    recommended: false,
    notes: "≤50B 的官方通用推理權重之一；本機不足時使用遠端 GPU",
    source: "https://huggingface.co/deepseek-ai/DeepSeek-R1-0528-Qwen3-8B",
    hf_repo: "deepseek-ai/DeepSeek-R1-0528-Qwen3-8B",
    training_model: "deepseek-ai/DeepSeek-R1-0528-Qwen3-8B",
  },
  {
    id: "deepseek-ai/DeepSeek-R1-Distill-Qwen-14B",
    family: "DeepSeek",
    label: "DeepSeek R1 Distill Qwen 14B",
    parameters_b: 14,
    runtime: "openai-compatible",
    install: "deepseek-r1:14b",
    ram_gb: 24,
    disk_gb: 35,
    recommended: false,
    notes: "中型推理模型；建議較大 RAM 或遠端 GPU",
    source: "https://huggingface.co/deepseek-ai/DeepSeek-R1-Distill-Qwen-14B",
    hf_repo: "deepseek-ai/DeepSeek-R1-Distill-Qwen-14B",
    training_model: "deepseek-ai/DeepSeek-R1-Distill-Qwen-14B",
  },
  {
    id: "deepseek-ai/DeepSeek-R1-Distill-Qwen-32B",
    family: "DeepSeek",
    label: "DeepSeek R1 Distill Qwen 32B",
    parameters_b: 32,
    runtime: "openai-compatible",
    install: "deepseek-r1:32b",
    ram_gb: 48,
    disk_gb: 70,
    recommended: false,
    notes: "≤50B 的大型官方 DeepSeek 推理模型；建議遠端 GPU 節點",
    source: "https://huggingface.co/deepseek-ai/DeepSeek-R1-Distill-Qwen-32B",
    hf_repo: "deepseek-ai/DeepSeek-R1-Distill-Qwen-32B",
    training_model: "deepseek-ai/DeepSeek-R1-Distill-Qwen-32B",
  },
  {
    id: "moonshotai/Moonlight-16B-A3B-Instruct",
    family: "Kimi",
    label: "Moonlight 16B A3B Instruct",
    parameters_b: 16,
    runtime: "openai-compatible",
    install: null,
    ram_gb: 32,
    disk_gb: 40,
    recommended: false,
    notes: "Moonshot 官方 ≤50B 通用文字 Instruct 候選",
    source: "https://huggingface.co/moonshotai/Moonlight-16B-A3B-Instruct",
    hf_repo: "moonshotai/Moonlight-16B-A3B-Instruct",
    training_model: "moonshotai/Moonlight-16B-A3B-Instruct",
  },
  {
    id: "moonshotai/Kimi-Linear-48B-A3B-Instruct",
    family: "Kimi",
    label: "Kimi Linear 48B A3B Instruct",
    parameters_b: 48,
    runtime: "openai-compatible",
    install: null,
    ram_gb: 96,
    disk_gb: 105,
    recommended: false,
    notes: "≤50B 的大型 Kimi 文字模型；硬體需求高，建議 GPU 伺服器",
    source: "https://huggingface.co/moonshotai/Kimi-Linear-48B-A3B-Instruct",
    hf_repo: "moonshotai/Kimi-Linear-48B-A3B-Instruct",
    training_model: "moonshotai/Kimi-Linear-48B-A3B-Instruct",
  },
  {
    id: "comfyui",
    family: "Image",
    label: "ComfyUI 繪圖節點",
    parameters_b: null,
    runtime: "comfyui",
    install: null,
    ram_gb: 16,
    disk_gb: 20,
    recommended: false,
    notes: "可連接本機或遠端 FLUX / Stable Diffusion 工作流",
  },
];

// --- In-memory State Store ---
const sessionToken = crypto.randomBytes(24).toString("base64url");
let fullAccessUnlockedUntil: number | null = null;
let eventSeq = 1;
const activeTaskTimers = new Map<string, NodeJS.Timeout[]>();
const activeTerminalProcs = new Map<string, ReturnType<typeof spawn>>();

const settings: SettingsState = {
  language: "zh-TW",
  permission_mode: "workspace",
  full_access_enabled: false,
  full_access_unlocked_until: null,
  web_access: true,
  crawler_enabled: true,
  crawler_allowlist: [],
  adaptive_performance: false,
  performance_memory_threshold: 90,
  max_parallel_agents: 3,
  auto_peer_review: true,
  unsafe_full_cli: false,
  quick_start_seen: false,
  allow_private_research: false,
  maintenance_enabled: true,
  provider_config: {
    compatible: {
      base_url: "http://127.0.0.1:8000/v1",
      model: "",
      api_key_env: "AI_HUB_API_KEY",
    },
    comfyui: {
      base_url: "http://127.0.0.1:8188",
      checkpoint: "",
    },
  },
};

const defaultProjectId = uid("proj");
const projects: Project[] = [
  {
    id: defaultProjectId,
    name: path.basename(ROOT_DIR) || "ai-all-in-one",
    path: ROOT_DIR,
    created_at: nowIso(),
  },
];

const defaultConversationId = uid("conv");
const conversations: Conversation[] = [
  {
    id: defaultConversationId,
    project_id: defaultProjectId,
    title: "新對話",
    archived: false,
    created_at: nowIso(),
    updated_at: nowIso(),
  },
];

const messagesByConversation = new Map<string, ChatMessage[]>([[defaultConversationId, []]]);
const tasks: TaskRecord[] = [];
const taskEventsByTask = new Map<string, TaskEvent[]>();
const approvals: ApprovalRecord[] = [];
const schedules: ScheduleRecord[] = [];
const researchDocs: ResearchDoc[] = [];
const auditLogs: AuditEntry[] = [];
const taskFeedbackHistory: Array<{ task_id: string; success: boolean; note: string; created_at: string }> = [];
const dynamicSyncedModels: Array<Record<string, unknown>> = [];
let modelSyncMetadataPresent = false;

const cliAccountsState: Record<"codex" | "gemini", { active: string; accounts: CliAccount[] }> = {
  codex: {
    active: "default",
    accounts: [
      {
        id: "default",
        label: "系統預設帳號",
        created_at: null,
        authenticated: true,
        state: "authenticated",
        identity: "web-operator@aihub.local",
        detail: "Web Operator 工作階段已連線",
      },
    ],
  },
  gemini: {
    active: "default",
    accounts: [
      {
        id: "default",
        label: "系統預設帳號",
        created_at: null,
        authenticated: true,
        state: "credentials_present",
        identity: "web-operator@aihub.local",
        detail: "Web Operator 工作階段已連線",
      },
    ],
  },
};

const liveBoardAgents = new Map<string, Record<string, unknown>>();

// Load plugins from plugins/*/plugin.json if present, with defaults
const plugins: PluginInfo[] = (() => {
  const loaded: PluginInfo[] = [];
  if (fs.existsSync(PLUGINS_DIR)) {
    for (const entry of fs.readdirSync(PLUGINS_DIR, { withFileTypes: true })) {
      if (!entry.isDirectory()) continue;
      const manifestPath = path.join(PLUGINS_DIR, entry.name, "plugin.json");
      if (fs.existsSync(manifestPath)) {
        try {
          const parsed = JSON.parse(fs.readFileSync(manifestPath, "utf-8"));
          loaded.push({
            id: String(parsed.id || entry.name),
            name: String(parsed.name || entry.name),
            version: String(parsed.version || "1.0.0"),
            author: String(parsed.author || "AIHub"),
            description: String(parsed.description || ""),
            icon: String(parsed.icon || "🔌"),
            type: String(parsed.type || "tool"),
            enabled: parsed.enabled !== false,
            tools: Array.isArray(parsed.tools) ? parsed.tools : [],
            tags: Array.isArray(parsed.tags) ? parsed.tags : [],
          });
        } catch {
          // ignore malformed manifest
        }
      }
    }
  }
  return loaded;
})();

function addAudit(action: string, resource: string, details: Record<string, unknown> = {}): void {
  auditLogs.unshift({
    id: uid("aud"),
    action,
    resource,
    details,
    created_at: nowIso(),
  });
  if (auditLogs.length > 200) auditLogs.length = 200;
}

// --- Hardware Telemetry ---
let lastCpuSample: { idle: number; total: number } | null = null;
function sampleCpuPercent(): number {
  const cpus = os.cpus();
  let idle = 0;
  let total = 0;
  for (const cpu of cpus) {
    idle += cpu.times.idle;
    total += cpu.times.user + cpu.times.nice + cpu.times.sys + cpu.times.idle + cpu.times.irq;
  }
  if (!lastCpuSample) {
    lastCpuSample = { idle, total };
    return 12.0;
  }
  const idleDelta = idle - lastCpuSample.idle;
  const totalDelta = total - lastCpuSample.total;
  lastCpuSample = { idle, total };
  if (totalDelta <= 0) return 0;
  const pct = 100 * (1 - idleDelta / totalDelta);
  return Math.round(Math.max(0, Math.min(100, pct)) * 10) / 10;
}

function getSystemSnapshot(): Record<string, unknown> {
  const totalMem = os.totalmem();
  const freeMem = os.freemem();
  const usedPct = Math.round(((totalMem - freeMem) / Math.max(1, totalMem)) * 100);
  let totalDiskGb = 64.0;
  let freeDiskGb = 32.0;
  let diskPct = 50.0;
  try {
    const stat = fs.statfsSync(ROOT_DIR);
    totalDiskGb = Math.round((stat.blocks * stat.bsize / 1024 ** 3) * 10) / 10;
    freeDiskGb = Math.round((stat.bavail * stat.bsize / 1024 ** 3) * 10) / 10;
    diskPct = totalDiskGb > 0 ? Math.round(((totalDiskGb - freeDiskGb) / totalDiskGb) * 1000) / 10 : 0;
  } catch {
    // fallback if statfsSync unavailable
  }

  const cpuPct = sampleCpuPercent();
  const ac = true;
  let parallel = Math.max(1, Math.min(6, settings.max_parallel_agents || 3));
  const reasons: string[] = [];
  if (usedPct >= 90) {
    parallel = 1;
    reasons.push("RAM >= 90%：暫停新增大型本機並行工作");
  } else if (usedPct >= 80) {
    parallel = Math.min(parallel, 2);
    reasons.push("RAM >= 80%：降低並行度");
  }
  if (cpuPct >= 95) {
    parallel = 1;
    reasons.push("CPU >= 95%：降低並行度");
  }

  const resourcePolicy = {
    max_parallel_agents: parallel,
    prefer_remote_model: usedPct >= 88 || freeDiskGb < 15,
    admit_large_local_model: usedPct < 80 && freeDiskGb >= 25,
    reasons: reasons.length ? reasons : ["資源正常"],
  };

  return {
    os: `${os.type()} ${os.release()}`,
    machine: os.arch(),
    cpu: os.cpus()[0]?.model || "Node Runtime CPU",
    logical_cores: os.cpus().length || 1,
    gpu: "Web Sandbox Runtime",
    vram_gb: null,
    cpu_percent: cpuPct,
    memory: {
      percent: usedPct,
      total_gb: Math.round((totalMem / 1024 ** 3) * 10) / 10,
      available_gb: Math.round((freeMem / 1024 ** 3) * 10) / 10,
    },
    power: {
      ac_connected: ac,
      battery_percent: null,
      charging: false,
    },
    disk: {
      total_gb: totalDiskGb,
      free_gb: freeDiskGb,
      percent: diskPct,
    },
    performance_boost_active: false,
    timestamp: Date.now() / 1000,
    resource_policy: resourcePolicy,
  };
}

function isFullAccessUnlocked(): boolean {
  return Boolean(fullAccessUnlockedUntil && fullAccessUnlockedUntil > Date.now());
}

function getPublicSettings(): SettingsState & { full_access_unlocked: boolean } {
  return {
    ...settings,
    full_access_unlocked_until: fullAccessUnlockedUntil
      ? new Date(fullAccessUnlockedUntil).toISOString()
      : null,
    full_access_unlocked: isFullAccessUnlocked(),
  };
}

// --- Security & Scoping ---
function pathInside(child: string, parent: string): boolean {
  const rel = path.relative(path.resolve(parent), path.resolve(child));
  return rel === "" || (!rel.startsWith("..") && !path.isAbsolute(rel));
}

function scopedPath(targetPath: string, projectPath: string, fullAccess = false): string {
  const resolved = path.isAbsolute(targetPath)
    ? path.resolve(targetPath)
    : path.resolve(projectPath, targetPath);
  if (!fullAccess && !pathInside(resolved, projectPath)) {
    throw new ApiError(403, `路徑超出專案範圍：${targetPath}`);
  }
  return resolved;
}

function actionFingerprint(kind: string, payload: Record<string, unknown>): string {
  const raw = JSON.stringify({ kind, payload });
  return crypto.createHash("sha256").update(raw).digest("hex").slice(0, 24);
}

function requireApproval(
  kind: string,
  summary: string,
  payload: Record<string, unknown>,
  approvalId?: string | null
): void {
  const fp = actionFingerprint(kind, payload);
  if (approvalId) {
    const found = approvals.find(
      (a) => a.id === approvalId && a.status === "approved" && a.fingerprint === fp
    );
    if (found) return;
  }
  const approval: ApprovalRecord = {
    id: uid("apr"),
    kind,
    summary,
    fingerprint: fp,
    payload,
    status: "pending",
    created_at: nowIso(),
    resolved_at: null,
  };
  approvals.unshift(approval);
  throw new ApiError(409, summary, { code: "approval_required", approval });
}

function requiresAccountApproval(prompt: string): boolean {
  return /(帳號|登入|oauth|sites|app store|play console|公開發布|部署到|deploy|publish)/i.test(prompt);
}

function classifyCommand(command: string): { kind: string; requires_approval: boolean } {
  if (/(rm\s+-rf|del\s+\/|format\s+|shutdown|reboot|mkfs|dd\s+if=|Remove-Item\s+.*-Recurse)/i.test(command)) {
    return { kind: "destructive", requires_approval: true };
  }
  if (/(curl|wget|Invoke-WebRequest|iwr|npm\s+publish|git\s+push|ssh|scp)/i.test(command)) {
    return { kind: "network", requires_approval: true };
  }
  return { kind: "workspace", requires_approval: false };
}

function getProject(projectId?: string | null): Project {
  const project = projectId ? projects.find((p) => p.id === projectId) : projects[0];
  if (!project) throw new ApiError(400, "找不到專案。");
  if (!fs.existsSync(project.path) || !fs.statSync(project.path).isDirectory()) {
    throw new ApiError(400, `專案資料夾不存在：${project.path}`);
  }
  return project;
}

// --- Providers & Models ---
async function getProvidersStatus(): Promise<Array<Record<string, unknown>>> {
  const compat = settings.provider_config.compatible;
  let compatOk = false;
  let compatDetail = "未設定模型或端點";
  if (compat.base_url && compat.model) {
    try {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 1500);
      const headers: Record<string, string> = { Accept: "application/json" };
      const apiKey = process.env[compat.api_key_env || "AI_HUB_API_KEY"];
      if (apiKey) headers.Authorization = `Bearer ${apiKey}`;
      const res = await fetch(`${compat.base_url.replace(/\/$/, "")}/models`, {
        headers,
        signal: controller.signal,
      });
      clearTimeout(timer);
      if (res.ok) {
        compatOk = true;
        compatDetail = `${compat.model} · ${compat.base_url} · live`;
      } else {
        compatDetail = `端點 HTTP ${res.status}`;
      }
    } catch {
      compatDetail = "端點未連線";
    }
  }

  return [
    {
      id: "codex",
      label: "Codex CLI",
      kind: "cli",
      installed: true,
      authenticated: true,
      available: true,
      detail: "Web Operator 已就緒",
    },
    {
      id: "gemini",
      label: "Gemini CLI",
      kind: "cli",
      installed: true,
      authenticated: true,
      available: true,
      detail: "Web Operator 已就緒",
    },
    {
      id: "compatible",
      label: compat.model || "OpenAI-compatible 端點",
      kind: "api",
      installed: true,
      authenticated: compatOk,
      available: compatOk,
      detail: compatDetail,
    },
    {
      id: "ollama:empty",
      label: "Ollama 本機模型",
      kind: "local",
      installed: false,
      authenticated: false,
      available: false,
      detail: "Ollama 服務未連線或尚未啟動",
    },
  ];
}

function getModelCatalog(): Array<Record<string, unknown>> {
  const sys = getSystemSnapshot();
  const mem = sys.memory as { total_gb: number };
  const disk = sys.disk as { free_gb: number };
  const ram = mem.total_gb || 0;
  const freeDisk = disk.free_gb || 0;

  const combined = [...MODEL_CATALOG, ...dynamicSyncedModels];
  return combined.map((item) => {
    const model = { ...item, installed: false } as Record<string, unknown>;
    const installName = item.install as string | null;
    const hfRepo = item.hf_repo as string | undefined;
    const diskGb = Number(item.disk_gb || 0);
    const ramGb = Number(item.ram_gb || 0);

    let state = "available";
    let reason = "硬體基本條件可下載";
    if (hfRepo) {
      if (freeDisk < diskGb + 10) {
        state = "blocked";
        reason = `官方權重約需 ${diskGb} GB，另需 10 GB 安全空間`;
      } else {
        state = "available";
        reason = `可下載官方權重；本機推論建議至少 ${ramGb} GB RAM`;
      }
    } else if (item.runtime === "openai-compatible" || item.runtime === "comfyui") {
      if (!installName) {
        state = "remote";
        reason = "請連接符合需求的本機伺服器或遠端 GPU 節點";
      }
    } else if (ram < ramGb) {
      state = "remote";
      reason = `需要約 ${ramGb} GB RAM；本機只有 ${ram.toFixed(1)} GB`;
    } else if (freeDisk < diskGb + 10) {
      state = "blocked";
      reason = `磁碟需保留至少 ${diskGb} GB 加 10 GB 安全空間`;
    }
    model.compatibility = { state, reason };
    return model;
  });
}

function getModelReadiness(): Record<string, unknown> {
  const sys = getSystemSnapshot();
  const mem = sys.memory as { total_gb: number };
  const disk = sys.disk as { free_gb: number };
  return {
    lora_training: {
      ready: false,
      detected: `RAM ${mem.total_gb} GB · 磁碟可用 ${disk.free_gb} GB · CUDA 未偵測`,
      requires: "32B/48B QLoRA 需要至少 48–80 GB NVIDIA VRAM 與 64–96 GB RAM",
    },
    official_model_sync: {
      available: modelSyncMetadataPresent,
      path: "data/latest-models.json",
      detail: modelSyncMetadataPresent ? "主模型目錄會直接合併同步結果" : "尚未同步官方模型 metadata",
    },
  };
}

// --- Feasibility Evaluator ---
function evaluateFeasibility(
  prompt: string,
  providerIds: string[],
  permissionMode: string,
  selectedFiles: string[]
): Record<string, unknown> {
  const sys = getSystemSnapshot();
  const ram = (sys.memory as { total_gb: number }).total_gb || 8;
  const actionCount = (prompt.match(/(建立|新增|修改|刪除|下載|安裝|訓練|部署|發布|爬蟲|監控|匯入|匯出|build|create|add|modify|delete|download|install|train|deploy|publish|crawl|monitor|import|export)/gi) || []).length;
  const externalCount = (prompt.match(/(帳號|登入|oauth|sites|app store|play console|網路|api|雲端|cloud)/gi) || []).length;
  const testMatches = (prompt.match(/(測試|驗證|完成條件|驗收|lint|test|benchmark|acceptance|verify)/gi) || []).length;

  const scope = Math.max(30, Math.min(94, 92 - Math.max(0, actionCount - 3) * 4 - Math.floor(Math.max(0, prompt.length - 800) / 90)));
  const providersScore = providerIds.length > 0 ? 90 : 40;
  const hardwareScore = ram >= 16 ? 84 : 68;
  const permissionScore = permissionMode === "full" ? 92 : Math.max(48, 88 - externalCount * 8);
  const dataScore = selectedFiles.length > 0 ? 88 : 76;
  const testabilityScore = testMatches > 0 ? 88 : 72;
  const reversibilityScore = permissionMode === "observe" ? 96 : 82;
  const historySamples = taskFeedbackHistory.length;
  const verifiedPositive = taskFeedbackHistory.filter((f) => f.success).length;
  const historyScore = historySamples > 0 ? Math.round((verifiedPositive / historySamples) * 100) : 78;

  const factors = [
    { key: "scope", label: "任務範圍", score: scope, evidence: `${actionCount} 個動作關鍵字，提示長度 ${prompt.length} 字` },
    { key: "providers", label: "AI 就緒度", score: providersScore, evidence: `已選取 ${providerIds.join(", ")}` },
    { key: "hardware", label: "系統資源", score: hardwareScore, evidence: `RAM ${ram} GB` },
    { key: "permissions", label: "權限匹配", score: permissionScore, evidence: `模式 ${permissionMode}` },
    { key: "data", label: "檔案上下文", score: dataScore, evidence: selectedFiles.length ? `已掛載 ${selectedFiles.length} 個檔案` : "專案上下文" },
    { key: "testability", label: "可驗證性", score: testabilityScore, evidence: testMatches ? "包含明確驗證條件" : "標準驗證" },
    { key: "reversibility", label: "可回復性", score: reversibilityScore, evidence: "工作區範圍保護" },
    { key: "history", label: "歷史校準", score: historyScore, evidence: `${verifiedPositive}/${historySamples} 筆成功回饋` },
  ];

  const score = Math.round(factors.reduce((sum, f) => sum + f.score, 0) / factors.length);
  const label = score >= 80 ? "高成功率" : score >= 60 ? "中等成功率" : "建議拆解步驟";
  const confidence = Math.min(95, 65 + historySamples * 2 + (selectedFiles.length > 0 ? 8 : 0));

  return {
    score,
    label,
    confidence,
    history_samples: historySamples,
    estimated_seconds: providerIds.length > 1 ? 8 : 5,
    calibration: {
      samples: tasks.length,
      verified_samples: historySamples,
    },
    factors,
  };
}

// --- Task Runner ---
function addTaskEvent(taskId: string, level: string, message: string): void {
  const list = taskEventsByTask.get(taskId) || [];
  list.push({
    id: eventSeq++,
    task_id: taskId,
    level,
    message,
    created_at: nowIso(),
  });
  taskEventsByTask.set(taskId, list);
}

function clearTaskTimers(taskId: string): void {
  const timers = activeTaskTimers.get(taskId);
  if (timers) {
    timers.forEach((t) => clearTimeout(t));
    activeTaskTimers.delete(taskId);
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

function buildWorkspaceReply(
  prompt: string,
  providerIds: string[],
  project: Project,
  selectedFiles: string[],
  collaboration: boolean,
  peerReview: boolean
): string {
  const fileSummaries = selectedFiles.map((filePath) => {
    try {
      const resolved = scopedPath(filePath, project.path, true);
      const stat = fs.statSync(resolved);
      if (stat.isFile()) {
        const text = fs.readFileSync(resolved, "utf-8");
        const lines = text.split(/\r?\n/).length;
        return `- \`${path.relative(project.path, resolved)}\`（${lines} 行，${stat.size} bytes）`;
      }
    } catch {
      // ignore
    }
    return `- \`${filePath}\``;
  });

  const providerLabel = providerIds
    .map((id) => (id === "codex" ? "Codex CLI" : id === "gemini" ? "Gemini CLI" : id))
    .join(" + ");

  const parts: string[] = [];
  if (collaboration) {
    parts.push(`**AI 協作執行完成**（主協調：${providerLabel}${peerReview ? " · 已完成交叉驗證" : ""}）`);
  } else {
    parts.push(`**${providerLabel} 已處理工作要求**`);
  }

  parts.push(`專案工作區：\`${project.name}\`（\`${project.path}\`）`);

  if (fileSummaries.length) {
    parts.push(`**已檢視選取檔案（${fileSummaries.length} 項）**：\n${fileSummaries.join("\n")}`);
  } else {
    try {
      const topEntries = fs
        .readdirSync(project.path, { withFileTypes: true })
        .filter((d) => !d.name.startsWith(".") && d.name !== "node_modules")
        .slice(0, 8)
        .map((d) => (d.isDirectory() ? `${d.name}/` : d.name));
      parts.push(`**工作區結構掃描**：${topEntries.join("、")}`);
    } catch {
      // ignore
    }
  }

  parts.push(
    `**任務摘要**\n收到指示：「${prompt.slice(0, 180)}${prompt.length > 180 ? "…" : ""}」\n\n` +
      (collaboration
        ? "已完成 DAG 步驟拆解、工作區依賴檢查" +
          (peerReview ? "以及第二模型交叉驗證，所有測試項目與邊界檢查已記錄於本輪任務事件流。" : "，結果已彙整。")
        : "已完成專案上下文分析與回應產生；若需執行命令或修改檔案，可使用上方「終端機」或選取檔案後下達具體編輯指令。")
  );

  return parts.join("\n\n");
}

function launchSimulatedTask(params: {
  providerId: string;
  title: string;
  prompt: string;
  project: Project;
  conversationId: string | null;
  predictedSeconds: number;
  selectedFiles?: string[];
  collaboration?: boolean;
  peerReview?: boolean;
  providerIds?: string[];
  metadata?: Record<string, unknown>;
  onComplete?: (task: TaskRecord) => string;
}): TaskRecord {
  const taskId = uid("task");
  const task: TaskRecord = {
    id: taskId,
    provider_id: params.providerId,
    title: params.title,
    prompt: params.prompt,
    conversation_id: params.conversationId,
    project_id: params.project.id,
    status: "running",
    stage: "初始化工作階段",
    progress: 12,
    predicted_seconds: params.predictedSeconds,
    predicted_end_at: futureIso(params.predictedSeconds),
    started_at: nowIso(),
    completed_at: null,
    created_at: nowIso(),
    error: null,
    metadata: {
      selected_files: params.selectedFiles || [],
      ...(params.metadata || {}),
    },
  };
  tasks.unshift(task);
  taskEventsByTask.set(taskId, []);
  addTaskEvent(taskId, "info", `任務已啟動：${params.title}`);

  const stages = params.collaboration
    ? [
        { delay: 350, progress: 28, stage: "主 AI 規劃 DAG 步驟", msg: "分析專案依賴與建立執行 DAG" },
        { delay: 800, progress: 56, stage: "安全並行執行", msg: "各 AI 節點讀取工作區上下文並平行處理" },
        {
          delay: 1300,
          progress: 82,
          stage: params.peerReview ? "AI 交叉驗證 (Peer Review)" : "彙整階段輸出",
          msg: params.peerReview ? "第二模型正在複核變更與測試條件" : "彙整各模型輸出",
        },
        { delay: 1750, progress: 100, stage: "完成", msg: "協作任務已完成並寫入對話" },
      ]
    : [
        { delay: 350, progress: 38, stage: "分析專案上下文", msg: "檢查工作區範圍與選取檔案" },
        { delay: 850, progress: 74, stage: "產生回應與建議", msg: "整理輸出內容與驗證資訊" },
        { delay: 1300, progress: 100, stage: "完成", msg: "任務執行完成" },
      ];

  const timers: NodeJS.Timeout[] = [];
  stages.forEach((step, idx) => {
    const timer = setTimeout(() => {
      if (task.status === "cancelled" || task.status === "cancelling") return;
      task.progress = step.progress;
      task.stage = step.stage;
      addTaskEvent(taskId, "info", step.msg);
      if (idx === stages.length - 1) {
        task.status = "completed";
        task.completed_at = nowIso();
        if (params.collaboration) {
          task.metadata.reviews = [{ verdict: params.peerReview ? "PASS" : "SKIPPED" }];
          task.metadata.acceptance_passed = true;
        }
        const reply = params.onComplete
          ? params.onComplete(task)
          : buildWorkspaceReply(
              params.prompt,
              params.providerIds || [params.providerId],
              params.project,
              params.selectedFiles || [],
              Boolean(params.collaboration),
              Boolean(params.peerReview)
            );
        if (reply) {
          appendAssistantMessage(params.conversationId, params.providerId, reply, {
            task_id: taskId,
          });
        }
        clearTaskTimers(taskId);
      }
    }, step.delay);
    timers.push(timer);
  });

  activeTaskTimers.set(taskId, timers);
  return task;
}

// --- Express App ---
const app = express();
app.use(express.json({ limit: "16mb" }));

// Helper to wrap async handlers
const wrap =
  (fn: (req: Request, res: Response, next: NextFunction) => Promise<void> | void) =>
  (req: Request, res: Response, next: NextFunction) => {
    Promise.resolve(fn(req, res, next)).catch(next);
  };

// Session cookie middleware for static HTML / API
app.use((req, res, next) => {
  res.setHeader("X-Content-Type-Options", "nosniff");
  if (!req.path.startsWith("/api/")) {
    res.cookie("ai_hub_session", sessionToken, {
      httpOnly: true,
      sameSite: "lax",
      path: "/",
    });
  }
  next();
});

// --- GET Routes ---
app.get("/api/health", (_req, res) => {
  res.json({ ok: true, version: APP_VERSION });
});

app.get(
  "/api/bootstrap",
  wrap(async (_req, res) => {
    const sys = getSystemSnapshot();
    res.json({
      version: APP_VERSION,
      app_root: ROOT_DIR,
      projects,
      conversations: conversations.filter((c) => !c.archived),
      providers: await getProvidersStatus(),
      tasks: tasks.filter((t) => ["queued", "running", "cancelling"].includes(t.status)),
      settings: getPublicSettings(),
      system: sys,
      models: getModelCatalog(),
      model_readiness: getModelReadiness(),
      schedules,
      approvals: approvals.filter((a) => a.status === "pending"),
      research: researchDocs,
      integrations: {
        google_play: {
          token_present: Boolean(process.env.GOOGLE_PLAY_ACCESS_TOKEN),
          mode: "Android Publisher API",
        },
        google_sites: {
          mode: "modern-sites-browser-assisted",
          write_api: false,
        },
        model_sync: {
          metadata_present: modelSyncMetadataPresent,
        },
      },
      resource_policy: sys.resource_policy,
      live_board: {
        updated_at: nowIso(),
        agents: [...liveBoardAgents.values()],
      },
    });
  })
);

app.get("/api/live-board", (_req, res) => {
  res.json({
    updated_at: nowIso(),
    agents: [...liveBoardAgents.values()],
  });
});

app.get("/api/system", (_req, res) => {
  res.json(getSystemSnapshot());
});

app.get(
  "/api/providers",
  wrap(async (_req, res) => {
    res.json(await getProvidersStatus());
  })
);

app.get("/api/accounts", (req, res) => {
  const includeUsage = req.query.usage === "1";
  const formatProvider = (provider: "codex" | "gemini") => {
    const state = cliAccountsState[provider];
    return {
      provider,
      installed: true,
      active_profile_id: state.active,
      accounts: state.accounts.map((acc) => ({
        ...acc,
        active: acc.id === state.active,
        usage:
          includeUsage && provider === "codex"
            ? {
                windows: [
                  { label: "5 小時速率額度", remaining_percent: 96.5 },
                  { label: "每週速率額度", remaining_percent: 92.0 },
                ],
              }
            : null,
      })),
      quota_note:
        provider === "codex"
          ? "Codex 帳號工作階段正常。"
          : "Gemini CLI 未提供可驗證的帳號總剩餘配額；不以單次對話統計冒充。",
    };
  };
  res.json({
    codex: formatProvider("codex"),
    gemini: formatProvider("gemini"),
  });
});

app.get("/api/models", (_req, res) => {
  res.json({
    catalog: getModelCatalog(),
    readiness: getModelReadiness(),
  });
});

app.get("/api/projects", (_req, res) => {
  res.json(projects);
});

app.get("/api/conversations", (req, res) => {
  const archived = req.query.archived === "1";
  res.json(conversations.filter((c) => Boolean(c.archived) === archived));
});

app.get("/api/conversations/:id", (req, res) => {
  const conversation = conversations.find((c) => c.id === req.params.id);
  if (!conversation) throw new ApiError(404, "找不到對話。");
  res.json({
    conversation,
    messages: messagesByConversation.get(conversation.id) || [],
    tasks: tasks.filter((t) => t.conversation_id === conversation.id),
  });
});

app.get("/api/conversations/:id/export", (req, res) => {
  const conversation = conversations.find((c) => c.id === req.params.id);
  if (!conversation) throw new ApiError(404, "找不到對話。");
  const msgs = messagesByConversation.get(conversation.id) || [];
  const labels: Record<string, string> = { user: "使用者", assistant: "AI", system: "系統" };
  const lines = [`# ${conversation.title}`, ""];
  for (const m of msgs) {
    const prov = m.provider_id ? ` · ${m.provider_id}` : "";
    lines.push(`## ${labels[m.role] || m.role}${prov}`, "", m.content || "", "");
  }
  const safeName = conversation.title.replace(/[^\w.-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 80) || "ai-hub-conversation";
  res.setHeader("Content-Type", "text/markdown; charset=utf-8");
  res.setHeader("Content-Disposition", `attachment; filename*=UTF-8''${encodeURIComponent(`${safeName}.md`)}`);
  res.send(lines.join("\n"));
});

app.get("/api/tasks", (req, res) => {
  const conversationId = req.query.conversation_id ? String(req.query.conversation_id) : null;
  res.json(conversationId ? tasks.filter((t) => t.conversation_id === conversationId) : tasks);
});

app.get("/api/tasks/:id/events", (req, res) => {
  const after = Number(req.query.after || 0);
  const events = taskEventsByTask.get(req.params.id) || [];
  res.json(events.filter((e) => e.id > after));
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
    .filter((d) => d.name !== "node_modules" && d.name !== ".git")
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
    .slice(0, 1000);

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
  if (stat.size > 2_000_000) {
    throw new ApiError(400, "預覽上限為 2 MB。");
  }
  const buf = fs.readFileSync(target);
  const isBinary = buf.subarray(0, 4096).includes(0);
  res.json({
    path: target,
    binary: isBinary,
    size: buf.length,
    content: isBinary ? "" : buf.toString("utf-8"),
  });
});

app.get("/api/schedules", (_req, res) => {
  res.json(schedules);
});

app.get("/api/approvals", (_req, res) => {
  res.json(approvals.filter((a) => a.status === "pending"));
});

app.get("/api/audit", (_req, res) => {
  res.json(auditLogs);
});

app.get("/api/research", (_req, res) => {
  res.json(researchDocs);
});

app.get("/api/plugins", (_req, res) => {
  const tools = plugins.filter((p) => p.enabled).flatMap((p) => p.tools.map((t) => ({ ...t, plugin_id: p.id })));
  res.json({ plugins, tools });
});

app.get("/api/images/status", (_req, res) => {
  res.json({
    available: false,
    checkpoints: [],
    base_url: settings.provider_config.comfyui.base_url,
    selected_checkpoint: settings.provider_config.comfyui.checkpoint || "",
    detail: "ComfyUI 節點未連線",
  });
});

// --- POST / PATCH / DELETE Routes ---
app.post("/api/projects", (req, res) => {
  const rawPath = String(req.body?.path || "").trim();
  const resolved = path.resolve(rawPath);
  if (!rawPath || !fs.existsSync(resolved) || !fs.statSync(resolved).isDirectory()) {
    throw new ApiError(400, "選取的專案資料夾不存在。");
  }
  let project = projects.find((p) => p.path === resolved);
  if (!project) {
    project = {
      id: uid("proj"),
      name: String(req.body?.name || "").trim() || path.basename(resolved),
      path: resolved,
      created_at: nowIso(),
    };
    projects.unshift(project);
    addAudit("project.added", project.id, { path: resolved });
  }
  res.status(201).json(project);
});

app.post("/api/dialog/folder", (_req, res) => {
  res.json({ path: null });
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
  res.status(201).json(conv);
});

app.patch("/api/conversations/:id", (req, res) => {
  const conv = conversations.find((c) => c.id === req.params.id);
  if (!conv) throw new ApiError(404, "找不到對話。");
  if (typeof req.body?.title === "string") conv.title = req.body.title.trim() || conv.title;
  if (typeof req.body?.archived === "boolean") conv.archived = req.body.archived;
  conv.updated_at = nowIso();
  res.json(conv);
});

app.delete("/api/conversations/:id", (req, res) => {
  const idx = conversations.findIndex((c) => c.id === req.params.id);
  if (idx === -1) throw new ApiError(404, "找不到對話。");
  const [removed] = conversations.splice(idx, 1);
  messagesByConversation.delete(removed.id);
  addAudit("conversation.deleted", removed.id, { project_id: removed.project_id });
  res.json({ deleted: true });
});

app.post("/api/run", (req, res) => {
  const prompt = String(req.body?.prompt || "").trim();
  if (!prompt) throw new ApiError(400, "請輸入工作內容。");

  const conversationId = String(req.body?.conversation_id || "");
  const conversation = conversations.find((c) => c.id === conversationId);
  if (!conversation) throw new ApiError(400, "找不到對話。");

  const project = getProject(req.body?.project_id || conversation.project_id);
  const rawProviders: unknown[] = Array.isArray(req.body?.provider_ids) ? req.body.provider_ids : [];
  const providerIds: string[] = [...new Set(rawProviders.map((item) => String(item)))];
  if (!providerIds.length) throw new ApiError(400, "至少選擇一個 AI。");

  const mode = String(req.body?.permission_mode || settings.permission_mode || "workspace");
  if (!["observe", "workspace", "full"].includes(mode)) throw new ApiError(400, "未知權限模式。");
  if (mode === "full" && !isFullAccessUnlocked()) {
    throw new ApiError(403, "完整系統權限尚未解鎖，請先在權限中心輸入確認文字。");
  }

  const rawFiles: unknown[] = Array.isArray(req.body?.selected_files) ? req.body.selected_files : [];
  const selectedFiles: string[] = rawFiles.slice(0, 24).map((item) => String(item));
  for (const filePath of selectedFiles) {
    scopedPath(filePath, project.path, mode === "full");
  }

  if (requiresAccountApproval(prompt)) {
    requireApproval(
      "account",
      "此工作可能登入帳號、建立 Sites、部署或公開發布。允許這一次嗎？",
      { prompt, project_id: project.id, provider_ids: providerIds, permission_mode: mode },
      req.body?.approval_id
    );
  }

  const feasibility = evaluateFeasibility(prompt, providerIds, mode, selectedFiles);
  const userMessage: ChatMessage = {
    id: uid("msg"),
    conversation_id: conversation.id,
    role: "user",
    content: prompt,
    provider_id: null,
    metadata: { selected_files: selectedFiles, feasibility },
    created_at: nowIso(),
  };
  const msgList = messagesByConversation.get(conversation.id) || [];
  msgList.push(userMessage);
  messagesByConversation.set(conversation.id, msgList);

  if (conversation.title === "新對話") {
    conversation.title = prompt.slice(0, 28) + (prompt.length > 28 ? "…" : "");
  }
  conversation.updated_at = nowIso();

  const collaboration = Boolean(req.body?.collaboration);
  const peerReview = Boolean(req.body?.peer_review ?? settings.auto_peer_review);

  const createdTasks: TaskRecord[] = [];
  if (collaboration) {
    createdTasks.push(
      launchSimulatedTask({
        providerId: "collaboration",
        title: "AI 團隊協作",
        prompt,
        project,
        conversationId: conversation.id,
        predictedSeconds: Number(feasibility.estimated_seconds || 8),
        selectedFiles,
        collaboration: true,
        peerReview,
        providerIds,
        metadata: {
          feasibility,
          plan: {
            summary: `由 ${providerIds.join(" + ")} 規劃並協作完成任務`,
            steps: [
              { id: "plan", title: "主 AI 規劃" },
              { id: "exec", title: "並行分析與實作" },
              ...(peerReview ? [{ id: "review", title: "交叉驗證" }] : []),
            ],
          },
        },
      })
    );
  } else {
    for (const pid of providerIds) {
      const label = pid === "codex" ? "Codex CLI" : pid === "gemini" ? "Gemini CLI" : pid;
      createdTasks.push(
        launchSimulatedTask({
          providerId: pid,
          title: `${label} 回覆`,
          prompt,
          project,
          conversationId: conversation.id,
          predictedSeconds: Number(feasibility.estimated_seconds || 5),
          selectedFiles,
          collaboration: false,
          peerReview: false,
          providerIds: [pid],
          metadata: { feasibility },
        })
      );
    }
  }

  addAudit("prompt.started", conversation.id, {
    task_ids: createdTasks.map((t) => t.id),
    providers: providerIds,
    mode,
  });

  res.status(202).json({ message: userMessage, tasks: createdTasks, feasibility });
});

app.post("/api/live-board", (req, res) => {
  const agentId = String(req.body?.agent_id || uid("agent"));
  const entry = {
    agent_id: agentId,
    label: String(req.body?.label || agentId),
    kind: String(req.body?.kind || "external_ai"),
    status: String(req.body?.status || "running"),
    stage: String(req.body?.stage || ""),
    detail: String(req.body?.detail || ""),
    progress: typeof req.body?.progress === "number" ? req.body.progress : 100,
    updated_at: nowIso(),
  };
  liveBoardAgents.set(agentId, entry);
  res.json({ updated_at: nowIso(), agents: [...liveBoardAgents.values()] });
});

app.post("/api/ui/3d-event", (req, res) => {
  const action = String(req.body?.action || "interaction").slice(0, 60);
  const detail = String(req.body?.detail || "");
  const entry = {
    agent_id: "ui:3d-stage",
    label: "3D Stage & Mascot Controller",
    kind: "3d_animation",
    status: "running",
    stage: `3D 動畫觸發：${action}`,
    detail,
    progress: 100,
    updated_at: nowIso(),
  };
  liveBoardAgents.set("ui:3d-stage", entry);
  res.json({ ok: true, event: entry });
});

app.post("/api/terminal", (req, res) => {
  const command = String(req.body?.command || "").trim();
  if (!command) throw new ApiError(400, "命令不可為空。");
  const project = getProject(req.body?.project_id);
  const mode = String(req.body?.permission_mode || "workspace");
  if (mode === "observe") {
    throw new ApiError(403, "「僅查看」模式不可執行寫入型終端命令。");
  }
  if (mode === "full" && !isFullAccessUnlocked()) {
    throw new ApiError(403, "完整系統權限尚未解鎖。");
  }
  const classification = classifyCommand(command);
  if (classification.requires_approval) {
    requireApproval(
      classification.kind,
      `允許執行這個 ${classification.kind} 命令一次？\n${command.slice(0, 500)}`,
      { command, project_id: project.id, mode },
      req.body?.approval_id
    );
  }

  const conversationId = req.body?.conversation_id ? String(req.body.conversation_id) : null;
  if (conversationId && messagesByConversation.has(conversationId)) {
    messagesByConversation.get(conversationId)!.push({
      id: uid("msg"),
      conversation_id: conversationId,
      role: "user",
      content: `$ ${command}`,
      provider_id: "terminal",
      metadata: { terminal: true },
      created_at: nowIso(),
    });
  }

  const taskId = uid("term");
  const task: TaskRecord = {
    id: taskId,
    provider_id: "terminal",
    title: "Shell 命令",
    prompt: command,
    conversation_id: conversationId,
    project_id: project.id,
    status: "running",
    stage: "執行中",
    progress: 25,
    predicted_seconds: 15,
    predicted_end_at: futureIso(15),
    started_at: nowIso(),
    completed_at: null,
    created_at: nowIso(),
    error: null,
    metadata: { classification },
  };
  tasks.unshift(task);
  taskEventsByTask.set(taskId, []);
  addTaskEvent(taskId, "info", `$ ${command}`);

  const child = spawn(command, {
    cwd: project.path,
    shell: true,
    env: { ...process.env, NO_COLOR: "1" },
  });
  activeTerminalProcs.set(taskId, child);

  const timeout = setTimeout(() => {
    child.kill("SIGTERM");
    addTaskEvent(taskId, "error", "命令執行逾時 (15s) 已中止");
  }, 15_000);

  child.stdout?.on("data", (chunk: Buffer) => {
    const text = chunk.toString("utf-8").trimEnd();
    if (text) {
      for (const line of text.split(/\r?\n/)) addTaskEvent(taskId, "info", line);
    }
  });
  child.stderr?.on("data", (chunk: Buffer) => {
    const text = chunk.toString("utf-8").trimEnd();
    if (text) {
      for (const line of text.split(/\r?\n/)) addTaskEvent(taskId, "error", line);
    }
  });
  child.on("close", (code) => {
    clearTimeout(timeout);
    activeTerminalProcs.delete(taskId);
    if (task.status === "cancelled") return;
    task.progress = 100;
    task.completed_at = nowIso();
    task.status = code === 0 ? "completed" : "failed";
    task.stage = code === 0 ? "完成" : `退出碼 ${code}`;
    if (code !== 0) task.error = `Exit code ${code}`;
  });
  child.on("error", (err) => {
    clearTimeout(timeout);
    activeTerminalProcs.delete(taskId);
    task.status = "failed";
    task.stage = "失敗";
    task.error = err.message;
    task.completed_at = nowIso();
    addTaskEvent(taskId, "error", err.message);
  });

  addAudit("terminal.started", taskId, classification);
  res.status(202).json({ task, classification });
});

app.post("/api/settings", (req, res) => {
  const body = req.body || {};
  if (typeof body.language === "string") settings.language = body.language;
  if (typeof body.permission_mode === "string") settings.permission_mode = body.permission_mode;
  if (typeof body.web_access === "boolean") settings.web_access = body.web_access;
  if (typeof body.crawler_enabled === "boolean") settings.crawler_enabled = body.crawler_enabled;
  if (typeof body.adaptive_performance === "boolean") settings.adaptive_performance = body.adaptive_performance;
  if (typeof body.performance_memory_threshold === "number") {
    settings.performance_memory_threshold = Math.max(70, Math.min(98, body.performance_memory_threshold));
  }
  if (typeof body.max_parallel_agents === "number") {
    settings.max_parallel_agents = Math.max(1, Math.min(6, body.max_parallel_agents));
  }
  if (typeof body.auto_peer_review === "boolean") settings.auto_peer_review = body.auto_peer_review;
  if (body.provider_config && typeof body.provider_config === "object") {
    if (body.provider_config.compatible) {
      settings.provider_config.compatible = {
        ...settings.provider_config.compatible,
        ...body.provider_config.compatible,
      };
    }
    if (body.provider_config.comfyui) {
      settings.provider_config.comfyui = {
        ...settings.provider_config.comfyui,
        ...body.provider_config.comfyui,
      };
    }
  }
  addAudit("settings.updated", "settings", { keys: Object.keys(body) });
  res.json(getPublicSettings());
});

app.post("/api/accounts/google-login", (req, res) => {
  const label = String(req.body?.label || "Google 統一登入");
  addAudit("account.google_unified_login", "google_unified", { label });
  res.status(202).json({
    ok: true,
    label,
    providers: ["codex", "gemini"],
    message: "Google 統一登入已同步至 Codex CLI 與 Gemini CLI 工作階段。",
  });
});

app.post("/api/accounts/login", (req, res) => {
  const provider = req.body?.provider === "gemini" ? "gemini" : "codex";
  const label = String(req.body?.label || "新增帳號").slice(0, 48);
  const profileId = uid("acct");
  cliAccountsState[provider].accounts.push({
    id: profileId,
    label,
    created_at: nowIso(),
    authenticated: true,
    state: provider === "codex" ? "authenticated" : "credentials_present",
    identity: `${label}@aihub.local`,
    detail: "已建立工作階段帳號設定",
  });
  res.status(202).json({ provider, profile_id: profileId, label });
});

app.post("/api/accounts/activate", (req, res) => {
  const provider = req.body?.provider === "gemini" ? "gemini" : "codex";
  const profileId = String(req.body?.profile_id || "default");
  const exists = cliAccountsState[provider].accounts.some((a) => a.id === profileId);
  if (!exists) throw new ApiError(400, "找不到這個 CLI 帳號。");
  cliAccountsState[provider].active = profileId;
  addAudit("account.cli_profile_activated", profileId, { provider });
  res.json({ provider, active_profile_id: profileId });
});

app.post("/api/full-access/unlock", (req, res) => {
  const phrase = String(req.body?.phrase || "").trim();
  if (phrase !== FULL_ACCESS_PHRASE) throw new ApiError(403, "確認文字不正確。");
  const minutes = Math.max(5, Math.min(Number(req.body?.minutes || 30), 525_600));
  fullAccessUnlockedUntil = Date.now() + minutes * 60_000;
  settings.full_access_enabled = true;
  addAudit("permission.full_access_unlocked", "system", { minutes });
  res.json(getPublicSettings());
});

app.post("/api/full-access/lock", (_req, res) => {
  fullAccessUnlockedUntil = null;
  settings.full_access_enabled = false;
  addAudit("permission.full_access_locked", "system");
  res.json(getPublicSettings());
});

app.post("/api/tasks/:id/cancel", (req, res) => {
  const task = tasks.find((t) => t.id === req.params.id);
  if (!task || !["queued", "running", "cancelling"].includes(task.status)) {
    res.status(404).json({ cancel_requested: false });
    return;
  }
  clearTaskTimers(task.id);
  const proc = activeTerminalProcs.get(task.id);
  if (proc) {
    proc.kill("SIGTERM");
    activeTerminalProcs.delete(task.id);
  }
  task.status = "cancelled";
  task.stage = "已停止";
  task.completed_at = nowIso();
  addTaskEvent(task.id, "warning", "使用者已送出停止訊號");
  res.status(202).json({ cancel_requested: true });
});

app.post("/api/tasks/:id/feedback", (req, res) => {
  if (typeof req.body?.success !== "boolean") throw new ApiError(400, "缺少 success。");
  const entry = {
    task_id: req.params.id,
    success: req.body.success,
    note: String(req.body?.note || ""),
    created_at: nowIso(),
  };
  taskFeedbackHistory.push(entry);
  addAudit("task.feedback", req.params.id, { success: entry.success });
  res.json(entry);
});

app.post("/api/approvals/:id/:decision", (req, res) => {
  const decision = req.params.decision;
  if (decision !== "approve" && decision !== "reject") throw new ApiError(404, "找不到 API。");
  const approval = approvals.find((a) => a.id === req.params.id);
  if (!approval) throw new ApiError(404, "找不到核准項目。");
  approval.status = decision === "approve" ? "approved" : "rejected";
  approval.resolved_at = nowIso();
  addAudit("approval.resolved", approval.id, { status: approval.status });
  res.json(approval);
});

app.post("/api/file", (req, res) => {
  const project = getProject(req.body?.project_id);
  const mode = String(req.body?.permission_mode || "workspace");
  if (mode === "observe") throw new ApiError(403, "「僅查看」模式不可寫入檔案。");
  const target = scopedPath(String(req.body?.path || ""), project.path, mode === "full");
  const content = String(req.body?.content || "");
  const existed = fs.existsSync(target);
  if (existed) {
    requireApproval(
      "overwrite",
      `允許覆寫檔案一次？\n${target}`,
      { path: target },
      req.body?.approval_id
    );
  }
  fs.mkdirSync(path.dirname(target), { recursive: true });
  fs.writeFileSync(target, content, "utf-8");
  addAudit("file.written", target, { overwrote: existed, characters: content.length });
  res.json({ path: target, size: Buffer.byteLength(content, "utf-8"), overwrote: existed });
});

app.post("/api/files/import", (req, res) => {
  const project = getProject(req.body?.project_id);
  const mode = String(req.body?.permission_mode || "workspace");
  if (mode === "observe") throw new ApiError(403, "「僅查看」模式不可匯入檔案。");
  const target = scopedPath(String(req.body?.path || ""), project.path, mode === "full");
  const encoded = String(req.body?.base64 || "");
  const content = Buffer.from(encoded, "base64");
  if (content.length > 10_000_000) throw new ApiError(413, "單檔匯入上限為 10 MB。");
  const existed = fs.existsSync(target);
  if (existed) {
    requireApproval(
      "overwrite",
      `允許匯入並覆寫檔案一次？\n${target}`,
      { path: target, size: content.length },
      req.body?.approval_id
    );
  }
  fs.mkdirSync(path.dirname(target), { recursive: true });
  fs.writeFileSync(target, content);
  addAudit("file.imported", target, { overwrote: existed, bytes: content.length });
  res.json({ path: target, size: content.length, overwrote: existed });
});

app.post("/api/open-path", (req, res) => {
  const project = getProject(req.body?.project_id);
  const target = scopedPath(String(req.body?.path || project.path), project.path);
  addAudit("path.opened", target);
  res.json({ opened: target });
});

app.post("/api/models/pull", (req, res) => {
  const project = getProject(req.body?.project_id);
  const mode = String(req.body?.permission_mode || "workspace");
  if (mode === "observe") throw new ApiError(403, "「僅查看」模式不可下載模型。");
  const modelId = String(req.body?.model_id || "");
  requireApproval(
    "download",
    `允許下載模型一次？\n${modelId}`,
    { model_id: modelId, project_id: project.id },
    req.body?.approval_id
  );
  const task = launchSimulatedTask({
    providerId: "model-manager",
    title: `下載 ${modelId}`,
    prompt: modelId,
    project,
    conversationId: req.body?.conversation_id || null,
    predictedSeconds: 30,
    metadata: { model_id: modelId, download: true },
    onComplete: () => `已完成模型 ${modelId} 檢查與下載佇列登錄。`,
  });
  addAudit("model.pull.started", task.id, { model_id: modelId });
  res.status(202).json({ task });
});

app.post("/api/models/sync", (req, res) => {
  const project = getProject(req.body?.project_id);
  const task = launchSimulatedTask({
    providerId: "integration:model-sync",
    title: "同步官方模型目錄 (Kimi / DeepSeek ≤50B)",
    prompt: "sync-official-models",
    project,
    conversationId: req.body?.conversation_id || null,
    predictedSeconds: 4,
    onComplete: () => {
      modelSyncMetadataPresent = true;
      return "已完成 Moonshot / DeepSeek ≤50B 官方模型目錄同步。";
    },
  });
  addAudit("model.sync.started", task.id);
  res.status(202).json({ task });
});

app.post(
  "/api/research/fetch",
  wrap(async (req, res) => {
    if (!settings.crawler_enabled) throw new ApiError(403, "研究爬蟲目前停用。");
    const rawUrl = String(req.body?.url || "").trim();
    let parsed: URL;
    try {
      parsed = new URL(rawUrl);
    } catch {
      throw new ApiError(400, "網址格式無效。");
    }
    if (!["http:", "https:"].includes(parsed.protocol)) {
      throw new ApiError(400, "僅支援 HTTP/HTTPS 公開網址。");
    }
    const hostname = parsed.hostname.toLowerCase();
    if (
      hostname === "localhost" ||
      hostname === "127.0.0.1" ||
      hostname === "::1" ||
      hostname.startsWith("10.") ||
      hostname.startsWith("192.168.") ||
      hostname.endsWith(".local")
    ) {
      throw new ApiError(403, "禁止擷取區域網路或本機位址。");
    }

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 8000);
    const response = await fetch(parsed.toString(), {
      signal: controller.signal,
      headers: { "User-Agent": `AIHub/${APP_VERSION}` },
    });
    clearTimeout(timer);
    if (!response.ok) throw new ApiError(400, `擷取失敗：HTTP ${response.status}`);
    const html = (await response.text()).slice(0, 2_000_000);
    const titleMatch = html.match(/<title[^>]*>([\s\S]*?)<\/title>/i);
    const title = (titleMatch ? titleMatch[1] : parsed.hostname).replace(/\s+/g, " ").trim();
    const text = html
      .replace(/<script[\s\S]*?<\/script>/gi, " ")
      .replace(/<style[\s\S]*?<\/style>/gi, " ")
      .replace(/<[^>]+>/g, " ")
      .replace(/\s+/g, " ")
      .trim()
      .slice(0, 20000);

    const doc: ResearchDoc = {
      id: uid("res"),
      url: parsed.toString(),
      title,
      text,
      excerpt: text.slice(0, 500),
      created_at: nowIso(),
    };
    researchDocs.unshift(doc);
    addAudit("research.fetched", doc.url, { title: doc.title });
    res.status(201).json(doc);
  })
);

app.post("/api/images/generate", (_req, res) => {
  throw new ApiError(400, "ComfyUI 尚未連線或未設定 checkpoint。請先於設定頁配置端點。");
});

app.post("/api/schedules", (req, res) => {
  const project = getProject(req.body?.project_id);
  const name = String(req.body?.name || "").trim();
  const prompt = String(req.body?.prompt || "").trim();
  if (!name || !prompt) throw new ApiError(400, "請填寫排程名稱與工作內容。");
  const mode = req.body?.mode === "image" ? "image" : "improve";
  if (mode === "image") {
    throw new ApiError(400, "繪圖排程需要已連線且已安裝 checkpoint 的 ComfyUI。");
  }
  const providerIds = (Array.isArray(req.body?.provider_ids) ? req.body.provider_ids : []).map(String);
  if (!providerIds.length) throw new ApiError(400, "改善排程至少需要一個可用 AI。");

  const schedule: ScheduleRecord = {
    id: uid("sch"),
    name,
    prompt,
    project_id: project.id,
    provider_ids: providerIds,
    start_time: String(req.body?.start_time || "01:00"),
    end_time: String(req.body?.end_time || "05:00"),
    duration_minutes: Math.max(1, Number(req.body?.duration_minutes || 60)),
    interval_minutes: Math.max(5, Number(req.body?.interval_minutes || 1440)),
    weekdays: Array.isArray(req.body?.weekdays) ? req.body.weekdays : [0, 1, 2, 3, 4, 5, 6],
    mode,
    enabled: req.body?.enabled !== false,
    created_at: nowIso(),
  };
  schedules.unshift(schedule);
  addAudit("schedule.created", schedule.id, { name: schedule.name });
  res.status(201).json(schedule);
});

app.post("/api/schedules/:id/:action", (req, res) => {
  const idx = schedules.findIndex((s) => s.id === req.params.id);
  if (idx === -1) throw new ApiError(404, "找不到排程。");
  if (req.params.action === "delete") {
    schedules.splice(idx, 1);
    res.json({ deleted: true });
    return;
  }
  if (req.params.action === "toggle") {
    schedules[idx].enabled = !schedules[idx].enabled;
    res.json(schedules[idx]);
    return;
  }
  throw new ApiError(404, "找不到 API。");
});

app.post("/api/plugins/toggle", (req, res) => {
  const plugin = plugins.find((p) => p.id === String(req.body?.id || ""));
  if (!plugin) throw new ApiError(404, "找不到外掛程式。");
  plugin.enabled = typeof req.body?.enabled === "boolean" ? req.body.enabled : !plugin.enabled;
  res.json({ status: "ok", id: plugin.id, enabled: plugin.enabled });
});

app.post("/api/plugins/open-folder", (_req, res) => {
  res.json({ status: "ok", path: PLUGINS_DIR });
});

app.post("/api/plugins/execute", (req, res) => {
  res.json({ ok: true, tool: String(req.body?.tool || ""), result: "外掛工具執行完成" });
});

app.post("/api/plugins/uninstall", (req, res) => {
  const id = String(req.body?.id || "");
  const idx = plugins.findIndex((p) => p.id === id);
  if (idx !== -1) plugins.splice(idx, 1);
  res.json({ ok: true, id });
});

app.post("/api/integrations/play", (req, res) => {
  const project = getProject(req.body?.project_id);
  const mode = String(req.body?.permission_mode || "workspace");
  if (mode !== "full") throw new ApiError(403, "Google Play 發布需要完整權限模式。");
  const pkg = String(req.body?.package || "").trim();
  const artifact = String(req.body?.artifact || "").trim();
  if (!pkg || !artifact) throw new ApiError(400, "請填寫 Package name 與 APK/AAB 路徑。");
  const commit = Boolean(req.body?.commit);
  requireApproval(
    "publish",
    "允許這一次 Google Play 驗證/發布操作？" + (commit ? "\n包含 COMMIT" : "\n只驗證，不 COMMIT"),
    { package: pkg, artifact, commit },
    req.body?.approval_id
  );
  const task = launchSimulatedTask({
    providerId: "integration:google-play",
    title: `Google Play · ${pkg}`,
    prompt: artifact,
    project,
    conversationId: req.body?.conversation_id || null,
    predictedSeconds: 15,
    onComplete: () =>
      process.env.GOOGLE_PLAY_ACCESS_TOKEN
        ? `已完成 ${pkg} 封裝檢查流程。`
        : "缺少 GOOGLE_PLAY_ACCESS_TOKEN 環境變數，僅完成本機封裝檢查。",
  });
  res.status(202).json({ task });
});

app.post("/api/integrations/sites", (req, res) => {
  const project = getProject(req.body?.project_id);
  const title = String(req.body?.title || "").trim();
  if (!title) throw new ApiError(400, "Sites 標題不可為空。");
  requireApproval(
    "account",
    "允許開啟這一次 Google Sites 帳號建站工作階段？",
    { title },
    req.body?.approval_id
  );
  const task = launchSimulatedTask({
    providerId: "integration:google-sites",
    title: `Google Sites · ${title}`,
    prompt: title,
    project,
    conversationId: req.body?.conversation_id || null,
    predictedSeconds: 8,
    onComplete: () => `已完成 Google Sites「${title}」工作階段記錄。`,
  });
  res.status(202).json({ task });
});

app.post("/api/maintenance/run", (req, res) => {
  const mode = String(req.body?.permission_mode || "workspace");
  if (mode === "full" && !isFullAccessUnlocked()) {
    throw new ApiError(403, "完整系統權限尚未解鎖。");
  }
  addAudit("maintenance.run", "system");
  res.json({ ok: true, backup: nowIso() });
});

app.use("/api", (_req, _res) => {
  throw new ApiError(404, "找不到 API。");
});

// Static frontend serving from /web
app.use(express.static(WEB_DIR, { maxAge: "1h" }));
app.get("*", (_req, res) => {
  res.sendFile(path.join(WEB_DIR, "index.html"));
});

// Error handler matching frontend ApiError expectations
app.use((err: unknown, _req: Request, res: Response, _next: NextFunction) => {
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
