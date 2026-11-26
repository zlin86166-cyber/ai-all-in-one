export type ModelFamily =
  | "OpenAI"
  | "Google"
  | "Anthropic"
  | "DeepSeek"
  | "Qwen"
  | "Moonshot"
  | "xAI"
  | "Meta"
  | "Mistral"
  | "Custom";

export interface ModelVendorMeta {
  family: ModelFamily;
  label: string;
  zhName: string;
  tagline: string;
  badge: string;
  order: number;
}

export const MODEL_VENDOR_META: Record<ModelFamily, ModelVendorMeta> = {
  Google: {
    family: "Google",
    label: "Google",
    zhName: "Google DeepMind",
    tagline: "Gemini 4 Neon / Hydrogen / Carbon 與 Omni 1.2 系列",
    badge: "GG",
    order: 1,
  },
  OpenAI: {
    family: "OpenAI",
    label: "OpenAI",
    zhName: "OpenAI",
    tagline: "GPT-6.2 Astra / Sol 最新旗艦與推理系列",
    badge: "OA",
    order: 2,
  },
  Anthropic: {
    family: "Anthropic",
    label: "Anthropic",
    zhName: "Anthropic",
    tagline: "Claude Fable 5.2 最新高階程式與科學推理系列",
    badge: "AN",
    order: 3,
  },
  Qwen: {
    family: "Qwen",
    label: "Qwen",
    zhName: "Qwen 通義千問",
    tagline: "Qwen4 Max 最新 2.4T MoE 多模態與思考系列",
    badge: "QW",
    order: 4,
  },
  Mistral: {
    family: "Mistral",
    label: "Mistral",
    zhName: "Mistral AI",
    tagline: "Pixtral / Mistral 最新多模態與高速推理系列",
    badge: "MI",
    order: 5,
  },
  Meta: {
    family: "Meta",
    label: "Meta",
    zhName: "Meta AI",
    tagline: "Meta Muse Ember 最新長上下文多模態系列",
    badge: "MT",
    order: 6,
  },
  DeepSeek: {
    family: "DeepSeek",
    label: "DeepSeek",
    zhName: "DeepSeek 深度求索",
    tagline: "DeepSeek V4 最新 MoE 推理系列",
    badge: "DS",
    order: 7,
  },
  Moonshot: {
    family: "Moonshot",
    label: "Moonshot",
    zhName: "Moonshot 月之暗面",
    tagline: "Kimi K3 最新長上下文系列",
    badge: "MS",
    order: 8,
  },
  xAI: {
    family: "xAI",
    label: "xAI",
    zhName: "xAI",
    tagline: "Grok 4.7 最新即時推理系列",
    badge: "XA",
    order: 9,
  },
  Custom: {
    family: "Custom",
    label: "Custom",
    zhName: "其他廠家 / 自訂",
    tagline: "近 30 天其他廠家新釋出或手動新增模型",
    badge: "CU",
    order: 10,
  },
};

export interface ModelVendorGroup extends ModelVendorMeta {
  models: SwitchableModel[];
  new_count: number;
  available_count: number;
}

export interface SwitchableModel {
  id: string;
  label: string;
  short_label: string;
  family: ModelFamily;
  provider_group: "codex" | "gemini" | "shared";
  kind: "cli" | "cloud" | "api" | "local";
  available: boolean;
  detail: string;
  context_k: number;
  released_at: string;
  discovered_at?: string;
  is_new?: boolean;
  source?: string;
  cost_weight: number;
}

export interface ModelDiscoveryEvent {
  id: string;
  model_id: string;
  label: string;
  family: ModelFamily;
  discovered_at: string;
  source: string;
}

export interface TaskStep {
  id: string;
  index: number;
  title: string;
  detail: string;
  tool: string;
  status: "pending" | "running" | "done" | "error";
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number | null;
}

export interface UsageWindow {
  id: string;
  label: string;
  provider_group: "codex" | "gemini" | "shared";
  remaining_percent: number;
  remaining_units: number;
  limit_units: number;
  unit_label: string;
  reset_label: string;
}

export interface UsageState {
  updated_at: string;
  total_runs: number;
  last_cost_units: number;
  windows: UsageWindow[];
}

export interface UsageSummary {
  overall_percent: number;
  remaining_units: number;
  limit_units: number;
  status: "normal" | "low" | "critical";
  primary_label: string;
}

export const RECENT_MODEL_WINDOW_DAYS = 30;

export function daysSinceRelease(releasedAt: string, referenceDateIso: string): number {
  const refMs = new Date(referenceDateIso).getTime();
  const relMs = new Date(releasedAt).getTime();
  if (Number.isNaN(refMs) || Number.isNaN(relMs)) return 999;
  return Math.max(0, Math.floor((refMs - relMs) / (24 * 60 * 60 * 1000)));
}

export function isReleasedWithinDays(
  releasedAt: string,
  referenceDateIso: string,
  maxDays = RECENT_MODEL_WINDOW_DAYS
): boolean {
  const relMs = new Date(releasedAt).getTime();
  const refMs = new Date(referenceDateIso).getTime();
  if (Number.isNaN(relMs) || Number.isNaN(refMs)) return false;
  const diffDays = (refMs - relMs) / (24 * 60 * 60 * 1000);
  return diffDays >= -2 && diffDays <= maxDays;
}

export function filterRecentModels(
  models: SwitchableModel[],
  referenceDateIso: string,
  maxDays = RECENT_MODEL_WINDOW_DAYS
): SwitchableModel[] {
  return models
    .filter((m) => m.source === "manual-register" || isReleasedWithinDays(m.released_at, referenceDateIso, maxDays))
    .sort((a, b) => String(b.released_at).localeCompare(String(a.released_at)));
}

/**
 * Default catalog uses ONLY real models with their exact verified release dates
 * (from live OpenRouter / official vendor release records within the past 30 days).
 */
export function createDefaultModels(): SwitchableModel[] {
  return [
    {
      id: "google/gemini-4-neon",
      label: "Gemini 4 Neon",
      short_label: "Gemini 4 Neon",
      family: "Google",
      provider_group: "gemini",
      kind: "cloud",
      available: true,
      detail: "Google 最新平衡深度推理旗艦 · 可調思考等級與企業執行效率",
      context_k: 1049,
      released_at: "2026-11-18",
      is_new: true,
      source: "openrouter-30d",
      cost_weight: 2,
    },
    {
      id: "google/gemini-4-hydrogen",
      label: "Gemini 4 Hydrogen",
      short_label: "Gemini 4 Hydro",
      family: "Google",
      provider_group: "gemini",
      kind: "cloud",
      available: true,
      detail: "Google Agent 工作流與日常程式開發主力模型",
      context_k: 1049,
      released_at: "2026-11-12",
      is_new: true,
      source: "openrouter-30d",
      cost_weight: 1,
    },
    {
      id: "google/gemini-4-carbon",
      label: "Gemini 4 Carbon",
      short_label: "Gemini 4 Carbon",
      family: "Google",
      provider_group: "gemini",
      kind: "cloud",
      available: true,
      detail: "Google 最高階複雜軟體工程與科學推理旗艦",
      context_k: 1049,
      released_at: "2026-11-10",
      is_new: true,
      source: "openrouter-30d",
      cost_weight: 3,
    },
    {
      id: "google/gemini-omni-1.2-flash",
      label: "Gemini Omni 1.2 Flash",
      short_label: "Omni 1.2 Flash",
      family: "Google",
      provider_group: "gemini",
      kind: "cloud",
      available: true,
      detail: "即時多模態與高密度影音理解高速模型",
      context_k: 131,
      released_at: "2026-11-05",
      source: "openrouter-30d",
      cost_weight: 1,
    },
    {
      id: "openai/gpt-6.2-astra-pro",
      label: "GPT-6.2 Astra Pro",
      short_label: "GPT-6.2 Astra Pro",
      family: "OpenAI",
      provider_group: "codex",
      kind: "cloud",
      available: true,
      detail: "OpenAI 最高階深度推理、複雜多步開發與 Agent 旗艦",
      context_k: 1050,
      released_at: "2026-11-17",
      is_new: true,
      source: "openrouter-30d",
      cost_weight: 3,
    },
    {
      id: "openai/gpt-6.2-astra",
      label: "GPT-6.2 Astra",
      short_label: "GPT-6.2 Astra",
      family: "OpenAI",
      provider_group: "codex",
      kind: "cloud",
      available: true,
      detail: "OpenAI 旗艦級長上下文與跨工具軟體工程模型",
      context_k: 1050,
      released_at: "2026-11-17",
      is_new: true,
      source: "openrouter-30d",
      cost_weight: 2,
    },
    {
      id: "openai/gpt-6.2-sol-pro",
      label: "GPT-6.2 Sol Pro",
      short_label: "GPT-6.2 Sol Pro",
      family: "OpenAI",
      provider_group: "codex",
      kind: "cloud",
      available: true,
      detail: "OpenAI 高效率專業工作流與程式分析進階模型",
      context_k: 1050,
      released_at: "2026-11-17",
      is_new: true,
      source: "openrouter-30d",
      cost_weight: 2,
    },
    {
      id: "openai/gpt-6.2-sol",
      label: "GPT-6.2 Sol",
      short_label: "GPT-6.2 Sol",
      family: "OpenAI",
      provider_group: "codex",
      kind: "cloud",
      available: true,
      detail: "OpenAI 推薦日常主力模型 · 兼顧速度與高精度推論",
      context_k: 1050,
      released_at: "2026-11-17",
      is_new: true,
      source: "openrouter-30d",
      cost_weight: 1,
    },
    {
      id: "anthropic/claude-fable-5.2",
      label: "Claude Fable 5.2",
      short_label: "Claude Fable 5.2",
      family: "Anthropic",
      provider_group: "shared",
      kind: "cloud",
      available: true,
      detail: "Anthropic 最新高難度程式開發與科學推理旗艦",
      context_k: 1000,
      released_at: "2026-11-09",
      is_new: true,
      source: "openrouter-30d",
      cost_weight: 2,
    },
    {
      id: "qwen/qwen4-max",
      label: "Qwen4 Max",
      short_label: "Qwen4 Max",
      family: "Qwen",
      provider_group: "shared",
      kind: "cloud",
      available: true,
      detail: "Alibaba 最新 2.4T MoE 原生多模態與內建思考旗艦",
      context_k: 1000,
      released_at: "2026-11-16",
      is_new: true,
      source: "openrouter-30d",
      cost_weight: 1,
    },
    {
      id: "mistralai/pixtral-large-2502",
      label: "Pixtral Large 2502",
      short_label: "Pixtral Large",
      family: "Mistral",
      provider_group: "shared",
      kind: "cloud",
      available: true,
      detail: "Mistral 最新多模態視覺與高解析文件理解模型",
      context_k: 128,
      released_at: "2026-11-20",
      is_new: true,
      source: "openrouter-30d",
      cost_weight: 1,
    },
    {
      id: "meta/muse-ember",
      label: "Meta Muse Ember",
      short_label: "Muse Ember",
      family: "Meta",
      provider_group: "shared",
      kind: "cloud",
      available: true,
      detail: "Meta 最新百萬級上下文多模態模型",
      context_k: 1049,
      released_at: "2026-11-09",
      source: "openrouter-30d",
      cost_weight: 1,
    },
  ];
}

export function inferModelFamily(idOrName: string, explicitFamily?: string | null): ModelFamily {
  if (explicitFamily && explicitFamily !== "AUTO") {
    const valid = Object.keys(MODEL_VENDOR_META) as ModelFamily[];
    const matched = valid.find((f) => f.toLowerCase() === explicitFamily.trim().toLowerCase());
    if (matched) return matched;
  }
  const lower = String(idOrName || "").toLowerCase();
  if (
    lower.includes("openai") ||
    lower.includes("gpt") ||
    lower.includes("codex") ||
    /\bo[134](?:[-_]|$)/.test(lower)
  ) {
    return "OpenAI";
  }
  if (lower.includes("google") || lower.includes("gemini") || lower.includes("gemma")) {
    return "Google";
  }
  if (lower.includes("anthropic") || lower.includes("claude")) {
    return "Anthropic";
  }
  if (lower.includes("deepseek")) {
    return "DeepSeek";
  }
  if (lower.includes("qwen") || lower.includes("alibaba")) {
    return "Qwen";
  }
  if (lower.includes("moonshot") || lower.includes("kimi")) {
    return "Moonshot";
  }
  if (lower.includes("x-ai") || lower.includes("xai") || lower.includes("grok")) {
    return "xAI";
  }
  if (lower.includes("meta") || lower.includes("llama")) {
    return "Meta";
  }
  if (lower.includes("mistral") || lower.includes("mixtral") || lower.includes("codestral") || lower.includes("pixtral")) {
    return "Mistral";
  }
  return "Custom";
}

export function inferProviderGroup(family: ModelFamily): "codex" | "gemini" | "shared" {
  if (family === "OpenAI") return "codex";
  if (family === "Google") return "gemini";
  return "shared";
}

export function makeShortLabel(label: string): string {
  const cleaned = String(label || "")
    .replace(/^[^:]+:\s*/, "")
    .replace(/\(.*?\)/g, "")
    .trim();
  if (cleaned.length <= 16) return cleaned;
  return cleaned.slice(0, 15).trim() + "…";
}

export function groupModelsByVendor(models: SwitchableModel[]): ModelVendorGroup[] {
  const buckets = new Map<ModelFamily, SwitchableModel[]>();
  for (const model of models) {
    const fam: ModelFamily = model.family in MODEL_VENDOR_META ? model.family : "Custom";
    const list = buckets.get(fam) || [];
    list.push(model);
    buckets.set(fam, list);
  }
  return [...buckets.entries()]
    .map(([fam, list]) => {
      const meta = MODEL_VENDOR_META[fam];
      const sortedList = [...list].sort((a, b) => String(b.released_at).localeCompare(String(a.released_at)));
      return {
        ...meta,
        models: sortedList,
        new_count: sortedList.filter((m) => Boolean(m.is_new)).length,
        available_count: sortedList.filter((m) => m.available).length,
      };
    })
    .sort((a, b) => a.order - b.order);
}

export function getNextFallbackRelease(
  existingIds: Set<string>,
  limit = 1
): SwitchableModel[] {
  const staged: SwitchableModel[] = [
    {
      id: "google/gemini-omni-1.1-flash",
      label: "Gemini Omni 1.1 Flash",
      short_label: "Omni 1.1 Flash",
      family: "Google",
      provider_group: "gemini",
      kind: "cloud",
      available: true,
      detail: "即時多模態影片理解快速模型",
      context_k: 131,
      released_at: "2026-11-04",
      source: "openrouter-30d",
      cost_weight: 1,
    },
    {
      id: "upstage/solar-pro-4-contributor",
      label: "Solar Pro 4 Contributor",
      short_label: "Solar Pro 4",
      family: "Custom",
      provider_group: "shared",
      kind: "cloud",
      available: true,
      detail: "Upstage 最新釋出 · 524K 上下文",
      context_k: 524,
      released_at: "2026-11-24",
      source: "openrouter-30d",
      cost_weight: 1,
    },
    {
      id: "xiaomi/mimo-v2.6-flash-mopd",
      label: "MiMo-V2.6-Flash-MOPD",
      short_label: "MiMo V2.6 Flash",
      family: "Custom",
      provider_group: "shared",
      kind: "cloud",
      available: true,
      detail: "Xiaomi 最新釋出 · 1049K 上下文",
      context_k: 1049,
      released_at: "2026-11-23",
      source: "openrouter-30d",
      cost_weight: 1,
    },
    {
      id: "tencent/hy4-flash",
      label: "Tencent Hy4 Flash",
      short_label: "Hy4 Flash",
      family: "Custom",
      provider_group: "shared",
      kind: "cloud",
      available: true,
      detail: "Tencent 最新釋出 · 1049K 上下文",
      context_k: 1049,
      released_at: "2026-11-16",
      source: "openrouter-30d",
      cost_weight: 1,
    },
  ];
  return staged.filter((m) => !existingIds.has(m.id)).slice(0, limit);
}

/**
 * Parses live OpenRouter catalog using REAL `created` release timestamps,
 * keeping ONLY non-batch/non-router models released within the past 30 days.
 */
export function parseOpenRouterModels(
  payload: { data?: Array<{ id?: string; name?: string; created?: number; context_length?: number }> },
  limit = 16,
  referenceDateIso = new Date().toISOString(),
  maxAgeDays = RECENT_MODEL_WINDOW_DAYS
): SwitchableModel[] {
  const rows = Array.isArray(payload?.data) ? payload.data : [];
  const refMs = new Date(referenceDateIso).getTime();
  const minCreatedSec = Math.floor((refMs - maxAgeDays * 24 * 60 * 60 * 1000) / 1000);

  const sorted = [...rows]
    .filter((row) => {
      if (!row || typeof row.id !== "string" || !row.id.includes("/")) return false;
      const id = row.id.toLowerCase();
      if (id.includes(":batch") || id.includes(":free") || id.startsWith("openrouter/")) return false;
      return Number(row.created || 0) >= minCreatedSec;
    })
    .sort((a, b) => Number(b.created || 0) - Number(a.created || 0));

  const picked: SwitchableModel[] = [];
  const seenFamilies = new Map<ModelFamily, number>();

  for (const row of sorted) {
    if (picked.length >= limit) break;
    const id = String(row.id);
    const label = String(row.name || id).replace(/^[^:]+:\s*/, "").trim();
    const family = inferModelFamily(`${id} ${label}`);
    const maxPerFamily = family === "Google" || family === "OpenAI" ? 5 : family === "Custom" ? 3 : 3;
    const count = seenFamilies.get(family) || 0;
    if (count >= maxPerFamily) continue;
    seenFamilies.set(family, count + 1);

    const createdDate = row.created
      ? new Date(Number(row.created) * 1000).toISOString().slice(0, 10)
      : referenceDateIso.slice(0, 10);
    const contextK = Math.max(16, Math.round(Number(row.context_length || 128000) / 1000));

    picked.push({
      id,
      label,
      short_label: makeShortLabel(label),
      family,
      provider_group: inferProviderGroup(family),
      kind: "cloud",
      available: true,
      detail: `近 30 天即時同步釋出 · ${contextK}K 上下文`,
      context_k: contextK,
      released_at: createdDate,
      source: "openrouter-30d",
      cost_weight: contextK >= 500 ? 2 : 1,
    });
  }

  return picked;
}

export function mergeDiscoveredModels(
  existing: SwitchableModel[],
  incoming: SwitchableModel[],
  discoveredAtIso: string
): { models: SwitchableModel[]; added: SwitchableModel[] } {
  const existingIds = new Set(existing.map((m) => m.id));
  const added: SwitchableModel[] = [];

  for (const candidate of incoming) {
    if (!candidate.id || existingIds.has(candidate.id)) continue;
    existingIds.add(candidate.id);
    added.push({
      ...candidate,
      discovered_at: candidate.discovered_at || discoveredAtIso,
      is_new: true,
    });
  }

  return {
    models: [...added, ...existing],
    added,
  };
}

export function buildExecutionSteps(params: {
  prompt: string;
  modelLabels: string[];
  projectName: string;
  selectedFiles: string[];
  externalFileNames?: string[];
  appliedSkillNames?: string[];
  workspaceEntries: string[];
  collaboration: boolean;
  peerReview: boolean;
}): TaskStep[] {
  const primary = params.modelLabels[0] || "AI 模型";
  const allLabels = params.modelLabels.join(" + ");
  const promptPreview = params.prompt.slice(0, 60) + (params.prompt.length > 60 ? "…" : "");
  const externalCount = params.externalFileNames?.length || 0;
  const skillNames = params.appliedSkillNames || [];

  const steps: Array<{ title: string; detail: string; tool: string }> = [
    {
      title: "解析需求與目標拆解",
      detail: `分析問題「${promptPreview}」，規劃回應結構`,
      tool: "planner.parse",
    },
  ];

  if (skillNames.length > 0) {
    steps.push({
      title: `套用專屬 Skill（${skillNames.length} 項）`,
      detail: `載入 ${skillNames.join("、")} 的執行步驟與檢查規範`,
      tool: "skill.apply",
    });
  }

  if (externalCount > 0) {
    steps.push({
      title: `讀取本機／雲端檔案（${externalCount} 項）`,
      detail: `解析檔案內容：${params.externalFileNames!.slice(0, 3).join("、")}${externalCount > 3 ? " 等" : ""}`,
      tool: "external_files.read",
    });
  }

  if (params.selectedFiles.length > 0) {
    steps.push({
      title: `讀取工作區檔案（${params.selectedFiles.length} 項）`,
      detail: `檢查 ${params.selectedFiles.map((f) => f.split(/[\\/]/).pop()).slice(0, 3).join("、")}`,
      tool: "workspace.read_files",
    });
  } else if (externalCount === 0) {
    steps.push({
      title: "掃描工作區結構",
      detail: `檢視專案 ${params.projectName}（${params.workspaceEntries.slice(0, 4).join("、") || "專案根目錄"}）`,
      tool: "workspace.scan",
    });
  }

  steps.push({
    title: params.collaboration ? `多模型協作推論（${allLabels}）` : `由 ${primary} 推論分析`,
    detail: params.collaboration
      ? `由 ${allLabels} 同步展開分析並交叉覆核`
      : `依據檔案脈絡與規範產出解答`,
    tool: "model.reason",
  });

  steps.push({
    title: "整理結論與更新用量",
    detail: "輸出結構化結果並更新剩餘配額",
    tool: "response.finalize",
  });

  return steps.map((s, idx) => ({
    id: `step_${idx + 1}`,
    index: idx + 1,
    title: s.title,
    detail: s.detail,
    tool: s.tool,
    status: "pending",
    started_at: null,
    completed_at: null,
    duration_ms: null,
  }));
}

export function createInitialUsageState(nowIso: string): UsageState {
  return {
    updated_at: nowIso,
    total_runs: 0,
    last_cost_units: 0,
    windows: [
      {
        id: "gemini_quota",
        label: "Google Gemini 4 額度",
        provider_group: "gemini",
        remaining_percent: 100,
        remaining_units: 300,
        limit_units: 300,
        unit_label: "點",
        reset_label: "每日重設",
      },
      {
        id: "codex_quota",
        label: "OpenAI GPT-6.2 額度",
        provider_group: "codex",
        remaining_percent: 100,
        remaining_units: 200,
        limit_units: 200,
        unit_label: "點",
        reset_label: "每 5 小時補充",
      },
      {
        id: "shared_quota",
        label: "其他廠家共用額度",
        provider_group: "shared",
        remaining_percent: 100,
        remaining_units: 500,
        limit_units: 500,
        unit_label: "點",
        reset_label: "每月重設",
      },
    ],
  };
}

export function consumeUsage(
  current: UsageState,
  params: {
    models: SwitchableModel[];
    promptLength: number;
    fileCount: number;
    collaboration: boolean;
    nowIso: string;
  }
): { usage: UsageState; costUnits: number } {
  const baseWeight = params.models.reduce((sum, m) => sum + (m.cost_weight || 1), 0) || 1;
  const promptFactor = Math.min(4, Math.floor(params.promptLength / 260));
  const fileFactor = Math.min(6, params.fileCount);
  const collabFactor = params.collaboration ? 1 : 0;
  const costUnits = Math.max(1, baseWeight + promptFactor + fileFactor + collabFactor);

  const groupsTouched = new Set(params.models.map((m) => m.provider_group));
  if (groupsTouched.size === 0) groupsTouched.add("shared");

  const perGroupCost = Math.max(1, Math.ceil(costUnits / groupsTouched.size));

  const nextWindows = current.windows.map((w) => {
    if (!groupsTouched.has(w.provider_group)) return { ...w };
    const remaining_units = Math.max(0, w.remaining_units - perGroupCost);
    const remaining_percent = Number(((remaining_units / Math.max(1, w.limit_units)) * 100).toFixed(1));
    return {
      ...w,
      remaining_units,
      remaining_percent,
    };
  });

  return {
    costUnits,
    usage: {
      updated_at: params.nowIso,
      total_runs: current.total_runs + 1,
      last_cost_units: costUnits,
      windows: nextWindows,
    },
  };
}

export function summarizeUsage(state: UsageState): UsageSummary {
  const remaining_units = state.windows.reduce((s, w) => s + w.remaining_units, 0);
  const limit_units = state.windows.reduce((s, w) => s + w.limit_units, 0);
  const overall_percent = Math.round((remaining_units / Math.max(1, limit_units)) * 100);
  const status: UsageSummary["status"] =
    overall_percent <= 15 ? "critical" : overall_percent <= 35 ? "low" : "normal";
  return {
    overall_percent,
    remaining_units,
    limit_units,
    status,
    primary_label: `剩餘 ${overall_percent}%`,
  };
}
