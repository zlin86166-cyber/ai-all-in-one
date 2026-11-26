import crypto from "node:crypto";
import path from "node:path";
import type { TaskStep } from "./workflow.js";

export type SkillCategory =
  | "engineering"
  | "review"
  | "testing"
  | "docs"
  | "research"
  | "workflow";

export type SkillOrigin = "ai" | "user" | "builtin";

export interface SkillCategoryMeta {
  id: SkillCategory;
  label: string;
  badge: string;
}

export const SKILL_CATEGORIES: Record<SkillCategory, SkillCategoryMeta> = {
  engineering: { id: "engineering", label: "開發工程", badge: "ENG" },
  review: { id: "review", label: "程式審查", badge: "REV" },
  testing: { id: "testing", label: "測試驗證", badge: "TST" },
  docs: { id: "docs", label: "文件整理", badge: "DOC" },
  research: { id: "research", label: "研究分析", badge: "RES" },
  workflow: { id: "workflow", label: "工作流自動化", badge: "OPS" },
};

export interface SkillDefinition {
  slug: string;
  name: string;
  description: string;
  category: SkillCategory;
  triggers: string[];
  origin: SkillOrigin;
  enabled: boolean;
  relative_path: string;
  content: string;
  updated_at: string;
}

export interface SkillCreationIntent {
  isSkillCreation: boolean;
  goal: string;
  requestedName?: string;
  category?: SkillCategory;
}

const MAX_SKILL_CONTENT_BYTES = 64 * 1024;
const SAFE_SLUG_RE = /^[a-z0-9][a-z0-9-]{0,62}$/;

const ZH_KEYWORD_SLUG_MAP: Array<[RegExp, string]> = [
  [/資安|安全|漏洞|權限|security/i, "security"],
  [/審查|檢視|code\s*review|review/i, "review"],
  [/測試|單元|驗證|qa|test/i, "testing"],
  [/效能|優化|速度|perf/i, "perf"],
  [/重構|清理|架構|refactor/i, "refactor"],
  [/文件|說明|摘要|筆記|readme|doc/i, "docs"],
  [/前端|介面|排版|ui|css|design/i, "frontend"],
  [/後端|api|route|server/i, "api"],
  [/資料庫|sql|schema|query/i, "sql"],
  [/除錯|修bug|錯誤|debug|fix/i, "debug"],
  [/部署|發佈|ci|cd|deploy|release/i, "release"],
  [/翻譯|多語|i18n|translate/i, "i18n"],
  [/研究|分析|比較|報告|research/i, "research"],
  [/自動化|流程|排程|腳本|workflow|auto/i, "workflow"],
  [/型別|typescript|ts\b/i, "ts"],
  [/python|py\b/i, "python"],
];

export function normalizeSkillCategory(raw?: string | null): SkillCategory {
  const lower = String(raw || "").trim().toLowerCase();
  if (lower in SKILL_CATEGORIES) return lower as SkillCategory;
  if (/review|審查|資安|安全|檢查/.test(lower)) return "review";
  if (/test|測試|驗證|qa/.test(lower)) return "testing";
  if (/doc|文件|說明|摘要|翻譯/.test(lower)) return "docs";
  if (/research|研究|分析|比較/.test(lower)) return "research";
  if (/workflow|自動|部署|發佈|ci|ops/.test(lower)) return "workflow";
  return "engineering";
}

export function sanitizeSkillSlug(raw: string, fallbackPrefix = "custom-skill"): string {
  const input = String(raw || "").trim();
  const asciiCleaned = input
    .replace(/\.\./g, " ")
    .replace(/[\\/:*?"<>|]/g, " ")
    .toLowerCase()
    .replace(/[^a-z0-9\s-]/g, " ")
    .replace(/\s+/g, "-")
    .replace(/-+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 48);

  if (asciiCleaned && asciiCleaned.length >= 3 && SAFE_SLUG_RE.test(asciiCleaned)) {
    return asciiCleaned;
  }

  const mappedTokens: string[] = [];
  for (const [pattern, token] of ZH_KEYWORD_SLUG_MAP) {
    if (pattern.test(input) && !mappedTokens.includes(token)) {
      mappedTokens.push(token);
      if (mappedTokens.length >= 3) break;
    }
  }
  if (asciiCleaned && !mappedTokens.includes(asciiCleaned)) {
    mappedTokens.unshift(asciiCleaned);
  }

  const hashSuffix = crypto.createHash("sha256").update(input || fallbackPrefix).digest("hex").slice(0, 4);
  const base = mappedTokens.length
    ? `${mappedTokens.join("-")}-skill`
    : `${fallbackPrefix.replace(/[^a-z0-9-]/gi, "-").toLowerCase()}-${hashSuffix}`;

  const finalSlug = base
    .replace(/-+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 60);

  return SAFE_SLUG_RE.test(finalSlug) ? finalSlug : `skill-${hashSuffix}`;
}

export function ensureUniqueSlug(desiredSlug: string, existingSlugs: Iterable<string>): string {
  const existing = new Set(existingSlugs);
  const base = sanitizeSkillSlug(desiredSlug);
  if (!existing.has(base)) return base;
  for (let i = 2; i < 100; i++) {
    const candidate = `${base.slice(0, 56)}-${i}`;
    if (!existing.has(candidate)) return candidate;
  }
  return `${base.slice(0, 52)}-${crypto.randomBytes(2).toString("hex")}`;
}

export function resolveSafeSkillFilePath(
  projectPath: string,
  rawSlug: string
): {
  slug: string;
  skillsRoot: string;
  skillDir: string;
  filePath: string;
  relativePath: string;
} {
  const trimmed = String(rawSlug || "").trim();
  if (!SAFE_SLUG_RE.test(trimmed)) {
    throw new Error("無效的 Skill 代碼（僅允許小寫英數與連字號）。");
  }
  const resolvedProject = path.resolve(projectPath);
  const skillsRoot = path.resolve(resolvedProject, ".aihub", "skills");
  const skillDir = path.resolve(skillsRoot, trimmed);
  const filePath = path.resolve(skillDir, "SKILL.md");

  if (!skillDir.startsWith(skillsRoot + path.sep) || !filePath.startsWith(skillDir + path.sep)) {
    throw new Error("路徑超出專案技能目錄範圍。");
  }

  return {
    slug: trimmed,
    skillsRoot,
    skillDir,
    filePath,
    relativePath: `.aihub/skills/${trimmed}/SKILL.md`,
  };
}

export function validateSkillContentSize(content: string): string {
  const text = String(content || "");
  if (!text.trim()) {
    throw new Error("Skill 內容不可為空。");
  }
  if (Buffer.byteLength(text, "utf-8") > MAX_SKILL_CONTENT_BYTES) {
    throw new Error("Skill 內容不可超過 64 KB。");
  }
  return text;
}

function escapeYamlScalar(value: string): string {
  const cleaned = String(value || "").replace(/\r?\n/g, " ").trim();
  if (!cleaned) return '""';
  if (/[:#[\]{}&*!|>'"%@`]/.test(cleaned) || /^\s|\s$/.test(cleaned)) {
    return JSON.stringify(cleaned);
  }
  return cleaned;
}

export function serializeSkillMarkdown(params: {
  name: string;
  description: string;
  category: SkillCategory;
  triggers: string[];
  origin: SkillOrigin;
  enabled: boolean;
  body: string;
}): string {
  const cleanTriggers = params.triggers
    .map((t) => String(t || "").trim())
    .filter(Boolean)
    .slice(0, 12);
  const triggerLine = `[${cleanTriggers.map((t) => JSON.stringify(t)).join(", ")}]`;

  const frontmatter = [
    "---",
    `name: ${escapeYamlScalar(params.name)}`,
    `description: ${escapeYamlScalar(params.description)}`,
    `category: ${params.category}`,
    `origin: ${params.origin}`,
    `enabled: ${params.enabled ? "true" : "false"}`,
    `triggers: ${triggerLine}`,
    "---",
  ].join("\n");

  const trimmedBody = String(params.body || "").trim();
  return `${frontmatter}\n\n${trimmedBody}\n`;
}

function unquoteScalar(raw: string): string {
  const trimmed = raw.trim();
  if ((trimmed.startsWith('"') && trimmed.endsWith('"')) || (trimmed.startsWith("'") && trimmed.endsWith("'"))) {
    try {
      if (trimmed.startsWith('"')) return JSON.parse(trimmed);
    } catch {
      // ignore
    }
    return trimmed.slice(1, -1);
  }
  return trimmed;
}

export function parseSkillMarkdown(
  rawContent: string,
  slug: string,
  relativePath: string,
  updatedAt: string
): SkillDefinition {
  const content = String(rawContent || "");
  let name = slug;
  let description = "";
  let category: SkillCategory = "engineering";
  let origin: SkillOrigin = "user";
  let enabled = true;
  let triggers: string[] = [];

  const fmMatch = content.match(/^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/);
  if (fmMatch) {
    const fmBlock = fmMatch[1];
    for (const line of fmBlock.split(/\r?\n/)) {
      const idx = line.indexOf(":");
      if (idx === -1) continue;
      const key = line.slice(0, idx).trim().toLowerCase();
      const val = line.slice(idx + 1).trim();
      if (key === "name" && val) {
        name = unquoteScalar(val);
      } else if (key === "description") {
        description = unquoteScalar(val);
      } else if (key === "category") {
        category = normalizeSkillCategory(unquoteScalar(val));
      } else if (key === "origin") {
        const o = unquoteScalar(val).toLowerCase();
        if (o === "ai" || o === "user" || o === "builtin") origin = o;
      } else if (key === "enabled") {
        enabled = unquoteScalar(val).toLowerCase() !== "false";
      } else if (key === "triggers") {
        if (val.startsWith("[") && val.endsWith("]")) {
          try {
            const parsed = JSON.parse(val);
            if (Array.isArray(parsed)) {
              triggers = parsed.map((x) => String(x).trim()).filter(Boolean);
            }
          } catch {
            triggers = val
              .slice(1, -1)
              .split(",")
              .map((s) => unquoteScalar(s))
              .filter(Boolean);
          }
        } else if (val) {
          triggers = val
            .split(/[,、]/)
            .map((s) => unquoteScalar(s))
            .filter(Boolean);
        }
      }
    }
  } else {
    const h1 = content.match(/^#\s+(.+)/m);
    if (h1) name = h1[1].trim();
  }

  if (!description) {
    const body = fmMatch ? content.slice(fmMatch[0].length) : content;
    const firstPara = body
      .split(/\r?\n/)
      .map((l) => l.trim())
      .find((l) => l && !l.startsWith("#") && !l.startsWith("-") && !l.startsWith("*"));
    description = (firstPara || "專案自訂 AI 技能規範").slice(0, 140);
  }

  return {
    slug,
    name,
    description,
    category,
    triggers,
    origin,
    enabled,
    relative_path: relativePath,
    content,
    updated_at: updatedAt,
  };
}

export function detectSkillCreationIntent(prompt: string): SkillCreationIntent {
  const text = String(prompt || "").trim();
  if (!text) return { isSkillCreation: false, goal: "" };

  const slashMatch = text.match(/^\/(?:create-skill|new-skill|skill)\s+(.+)/is);
  if (slashMatch) {
    const goal = slashMatch[1].trim();
    return {
      isSkillCreation: true,
      goal,
      category: inferSkillCategoryFromGoal(goal),
    };
  }

  const zhCreateRe =
    /(?:做|建立|新增|製作|打造|寫|生成|產生|自製|自建|設計)(?:一個|個|一套|一份|新的|專屬)?\s*(?:[\u4e00-\u9fffA-Za-z0-9_\-/\s「」『』"'`]{0,36}?)(?:skill|技能)/i;
  const zhReverseRe =
    /(?:skill|技能)\s*(?:製作|建立|生成|新增|建立器|設計)/i;
  const enCreateRe =
    /\b(?:create|build|make|generate|write|design|author)\s+(?:a\s+|an\s+|new\s+|custom\s+)?(?:[a-z0-9-]+\s+){0,3}skill\b/i;

  if (zhCreateRe.test(text) || zhReverseRe.test(text) || enCreateRe.test(text)) {
    const nameMatch = text.match(/[「『"'`]([^」』"'`]{2,40})[」』"'`]/);
    return {
      isSkillCreation: true,
      goal: text,
      requestedName: nameMatch ? nameMatch[1].trim() : undefined,
      category: inferSkillCategoryFromGoal(text),
    };
  }

  return { isSkillCreation: false, goal: text };
}

export function inferSkillCategoryFromGoal(goal: string): SkillCategory {
  const lower = String(goal || "").toLowerCase();
  if (/review|審查|資安|安全|漏洞|audit|guard|inspect/.test(lower)) return "review";
  if (/test|測試|單元|驗證|qa|e2e|assert|覆蓋/.test(lower)) return "testing";
  if (/doc|文件|readme|摘要|筆記|翻譯|說明|changelog/.test(lower)) return "docs";
  if (/research|研究|分析|比較|報告|調研|競品/.test(lower)) return "research";
  if (/workflow|自動|部署|發佈|release|ci|cd|排程|git|commit/.test(lower)) return "workflow";
  return "engineering";
}

function extractTriggersFromGoal(goal: string, category: SkillCategory): string[] {
  const triggers: string[] = [];
  const lower = goal.toLowerCase();

  const keywordPairs: Array<[RegExp, string]> = [
    [/資安|安全|漏洞|security|xss|sql/i, "安全檢查"],
    [/審查|review/i, "程式碼審查"],
    [/測試|單元|test|qa/i, "自動化測試"],
    [/效能|優化|perf/i, "效能優化"],
    [/重構|refactor/i, "程式碼重構"],
    [/型別|typescript|ts\b/i, "TypeScript 檢查"],
    [/api|端點|後端|server/i, "API 設計"],
    [/前端|ui|介面|css|排版/i, "前端介面"],
    [/文件|readme|說明|doc/i, "文件撰寫"],
    [/摘要|總結|summary/i, "重點摘要"],
    [/除錯|bug|錯誤|debug/i, "問題除錯"],
    [/部署|發佈|release|deploy/i, "發佈檢查"],
    [/資料庫|sql|schema/i, "資料庫查詢"],
  ];

  for (const [re, label] of keywordPairs) {
    if (re.test(lower) && !triggers.includes(label)) {
      triggers.push(label);
    }
  }

  const defaultsByCategory: Record<SkillCategory, string[]> = {
    engineering: ["功能開發", "架構實作"],
    review: ["程式碼審查", "品質把關"],
    testing: ["單元測試", "邊界驗證"],
    docs: ["技術文件", "結構化摘要"],
    research: ["方案評估", "技術分析"],
    workflow: ["自動化流程", "任務檢查"],
  };

  for (const fallback of defaultsByCategory[category]) {
    if (triggers.length >= 4) break;
    if (!triggers.includes(fallback)) triggers.push(fallback);
  }

  return triggers.slice(0, 5);
}

function deriveReadableSkillName(goal: string, requestedName?: string, category: SkillCategory = "engineering"): string {
  if (requestedName && requestedName.trim()) {
    return requestedName.trim().slice(0, 48);
  }
  const stripped = String(goal || "")
    .replace(/^\/(?:create-skill|new-skill|skill)\s+/i, "")
    .replace(/^(?:請)?(?:幫我|幫忙|協助|讓我|讓他|可以)?(?:在裡面)?(?:自己)?(?:做|建立|新增|製作|打造|寫|生成|產生|自製|自建|設計)(?:一個|個|一套|一份|新的|專屬)?/u, "")
    .replace(/^(?:create|build|make|generate|write|design)\s+(?:a\s+|an\s+|new\s+|custom\s+)?/i, "")
    .replace(/(?:的)?\s*(?:skill|技能)\s*$/i, "")
    .replace(/^(?:專門|用來|負責|協助)\s*/u, "")
    .replace(/[。！!.?？]+$/g, "")
    .trim();

  if (stripped.length >= 3 && stripped.length <= 36) {
    return stripped.endsWith("助手") || stripped.endsWith("專家") || stripped.endsWith("Skill")
      ? stripped
      : `${stripped} Skill`;
  }
  if (stripped.length > 36) {
    return `${stripped.slice(0, 26)}… Skill`;
  }
  return `${SKILL_CATEGORIES[category].label}專屬 Skill`;
}

export function synthesizeSkillFromGoal(input: {
  goal: string;
  name?: string;
  category?: SkillCategory;
  modelLabel?: string;
  projectName?: string;
  existingSlugs?: Iterable<string>;
  nowIso?: string;
}): SkillDefinition {
  const goal = String(input.goal || "").trim();
  if (!goal) {
    throw new Error("請輸入想建立的 Skill 目標或用途說明。");
  }
  const category = input.category ? normalizeSkillCategory(input.category) : inferSkillCategoryFromGoal(goal);
  const name = deriveReadableSkillName(goal, input.name, category);
  const slug = ensureUniqueSlug(sanitizeSkillSlug(`${input.name || ""} ${goal}`), input.existingSlugs || []);
  const triggers = extractTriggersFromGoal(goal, category);
  const updatedAt = input.nowIso || new Date().toISOString();
  const projectName = input.projectName || "workspace";
  const modelLabel = input.modelLabel || "AI Hub";

  const description = `針對「${goal.slice(0, 88)}${goal.length > 88 ? "…" : ""}」自動建構的${SKILL_CATEGORIES[category].label}技能規範。`;

  const domainStepsByCategory: Record<SkillCategory, string[]> = {
    review: [
      "先盤點變更範圍、輸入邊界與關鍵檔案，確認上下文後再下結論。",
      "逐項檢查邏輯正確性、權限驗證、輸入清洗、錯誤處理與資源釋放。",
      "依風險等級（高／中／低）分類問題，標明具體檔案位置與最小修正方案。",
      "確認修正後不破壞既有流程與相容性，並補齊必要的回歸驗證建議。",
    ],
    testing: [
      "從目標需求拆解正常路徑、邊界條件與失敗情境（空值、逾時、非法輸入）。",
      "優先撰寫快速且具決定性的純邏輯單元測試，將核心規則與 UI 解耦。",
      "針對關鍵操作流程設計端對端驗證檢查點，確保畫面與實際狀態同步更新。",
      "執行測試並確認全部通過，若有失敗先定位根因再修正，不以跳過測試帶過。",
    ],
    docs: [
      "先盤點目標讀者、使用情境與現有程式／設定事實，避免憑空臆測。",
      "以清晰的標題層級組織內容：核心摘要、操作步驟、範例與常見排錯。",
      "移除冗長廢話與內部實作雜訊，確保每個步驟都能直接照做。",
      "最後核對檔案路徑、指令名稱與參數是否與專案現況一致。",
    ],
    research: [
      "先明確界定研究問題、評估維度與決策限制條件。",
      "收集並交叉比對多種可行方案的優缺點、成本、維護風險與相容性。",
      "以結構化比較表呈現關鍵差異，並針對目前專案給出明確推薦順序。",
      "列出尚未確定的假設與下一步驗證實驗，避免過度推論。",
    ],
    workflow: [
      "拆解任務前置條件、觸發訊號與每一步的輸入／輸出契約。",
      "為高風險動作設計保護機制（乾跑預覽、冪等性、失敗回復與紀錄）。",
      "將重複性操作標準化為可追蹤的階段步驟，方便即時觀察執行進度。",
      "完成後輸出精簡的執行摘要與驗證結果，確保流程可重現。",
    ],
    engineering: [
      "先閱讀專案既有架構與相關模組，遵守現有命名、型別與樣式慣例。",
      "將核心邏輯抽離至獨立模組，維持單一職責且易於測試與擴充。",
      "實作完整的使用者流程（含空狀態、載入中與錯誤提示），不留半成品。",
      "完成後執行編譯、型別檢查與核心測試，驗證無回歸問題。",
    ],
  };

  const steps = domainStepsByCategory[category];
  const body = [
    `# ${name}`,
    "",
    "## 角色與目標",
    `你現在啟用了專案 \`${projectName}\` 的專屬技能 **${name}**（由 ${modelLabel} 自動建構）。`,
    `核心任務：${goal}`,
    "",
    "## 觸發時機",
    ...triggers.map((t) => `- 當使用者需求涉及「${t}」或明確掛載本 Skill 時套用。`),
    "",
    "## 執行步驟",
    ...steps.map((s, idx) => `${idx + 1}. ${s}`),
    "",
    "## 核心守則與邊界條件",
    "- 先依據專案實際檔案與數據做判斷，不捏造不存在的檔案或結果。",
    "- 任何輸入與檔案操作皆須驗證邊界條件，避免破壞既有功能。",
    "- 回覆重點明確、可立即執行，並將關鍵步驟記錄於思考欄以便追蹤。",
    "",
    "## 輸出格式規範",
    "1. **結論摘要**：用 2–3 句話直接說明處理結果或關鍵發現。",
    "2. **執行細節／檢查項目**：條列具體步驟、受影響檔案與建議修正。",
    "3. **下一步行動**：指出可立即執行的後續動作或驗證方式。",
    "",
    "## 完成前檢查清單",
    "- [ ] 已涵蓋使用者提出的核心目標與邊界條件",
    "- [ ] 所有提及的檔案路徑、指令與數值均已核對",
    "- [ ] 產出結果清晰、精煉且可直接套用",
  ].join("\n");

  const content = serializeSkillMarkdown({
    name,
    description,
    category,
    triggers,
    origin: "ai",
    enabled: true,
    body,
  });

  return {
    slug,
    name,
    description,
    category,
    triggers,
    origin: "ai",
    enabled: true,
    relative_path: `.aihub/skills/${slug}/SKILL.md`,
    content,
    updated_at: updatedAt,
  };
}

export function matchSkillsForPrompt(
  prompt: string,
  skills: SkillDefinition[],
  explicitSlugs: string[] = []
): SkillDefinition[] {
  const bySlug = new Map(skills.map((s) => [s.slug, s]));
  const matched: SkillDefinition[] = [];
  const seen = new Set<string>();

  for (const slug of explicitSlugs) {
    const found = bySlug.get(slug);
    if (found && !seen.has(found.slug)) {
      seen.add(found.slug);
      matched.push(found);
    }
  }

  const lowerPrompt = String(prompt || "").toLowerCase();
  for (const skill of skills) {
    if (!skill.enabled || seen.has(skill.slug)) continue;
    const hit =
      lowerPrompt.includes(skill.slug.toLowerCase()) ||
      lowerPrompt.includes(skill.name.toLowerCase()) ||
      skill.triggers.some((t) => t.length >= 2 && lowerPrompt.includes(t.toLowerCase()));
    if (hit) {
      seen.add(skill.slug);
      matched.push(skill);
    }
  }

  return matched.slice(0, 4);
}

export function buildSkillCreationSteps(params: {
  goal: string;
  skill: SkillDefinition;
  modelLabels: string[];
  projectName: string;
}): TaskStep[] {
  const primary = params.modelLabels[0] || "AI 模型";
  return [
    {
      id: "step_1",
      index: 1,
      title: "解析自建 Skill 需求",
      detail: `識別技能目標「${params.goal.slice(0, 64)}${params.goal.length > 64 ? "…" : ""}」，歸類為 ${SKILL_CATEGORIES[params.skill.category].label}`,
      tool: "skill.intent_parse",
      status: "pending",
      started_at: null,
      completed_at: null,
      duration_ms: null,
    },
    {
      id: "step_2",
      index: 2,
      title: "掃描專案脈絡與既有技能",
      detail: `檢查 ${params.projectName} 的 .aihub/skills 目錄與專案檔案慣例，避免命名衝突`,
      tool: "workspace.scan",
      status: "pending",
      started_at: null,
      completed_at: null,
      duration_ms: null,
    },
    {
      id: "step_3",
      index: 3,
      title: `由 ${primary} 設計 SKILL.md 規範`,
      detail: `產生 YAML Frontmatter、觸發關鍵字（${params.skill.triggers.join("、")}）、執行步驟與檢查清單`,
      tool: "skill.synthesize",
      status: "pending",
      started_at: null,
      completed_at: null,
      duration_ms: null,
    },
    {
      id: "step_4",
      index: 4,
      title: "寫入專案技能檔案",
      detail: `建立 ${params.skill.relative_path}（${Buffer.byteLength(params.skill.content, "utf-8")} bytes）`,
      tool: "fs.write_skill",
      status: "pending",
      started_at: null,
      completed_at: null,
      duration_ms: null,
    },
    {
      id: "step_5",
      index: 5,
      title: "驗證格式並註冊至技能庫",
      detail: `確認 Frontmatter 語法與路徑安全邊界，將「${params.skill.name}」啟用並掛載至對話`,
      tool: "skill.register",
      status: "pending",
      started_at: null,
      completed_at: null,
      duration_ms: null,
    },
  ];
}

export function createSeedSkills(projectName: string, nowIso: string): SkillDefinition[] {
  const reviewBody = [
    "# 程式碼品質與安全審查",
    "",
    "## 角色與目標",
    `針對 \`${projectName}\` 的程式碼變更執行高標準品質與資安把關。`,
    "",
    "## 執行步驟",
    "1. 先確認受影響的模組、輸入來源與資料流向。",
    "2. 檢查輸入驗證、路徑安全邊界、錯誤處理與非同步競態條件。",
    "3. 依高／中／低風險條列發現項目並提供具體可套用的修改建議。",
    "",
    "## 完成前檢查清單",
    "- [ ] 無未處理的例外或空指標風險",
    "- [ ] 所有外部輸入皆已驗證與過濾",
    "- [ ] 修改範圍精簡且不影響既有功能",
  ].join("\n");

  const testBody = [
    "# 自動化測試與回歸驗證",
    "",
    "## 角色與目標",
    "協助拆解核心純邏輯並撰寫決定性單元測試，確保每次改動皆可快速驗證。",
    "",
    "## 執行步驟",
    "1. 辨識可抽離的純函式規則、資料轉換與邊界條件。",
    "2. 針對正常路徑、極端值與錯誤情境撰寫清楚的測試案例。",
    "3. 執行測試並確認全數通過後回報覆蓋重點。",
    "",
    "## 完成前檢查清單",
    "- [ ] 涵蓋正常、邊界與異常輸入情境",
    "- [ ] 測試可重複執行且不依賴不穩定外部狀態",
  ].join("\n");

  return [
    {
      slug: "code-review-guard",
      name: "程式碼安全審查",
      description: "逐行檢查輸入驗證、邊界條件、資安風險與可維護性，依嚴重度列出修正建議。",
      category: "review",
      triggers: ["程式碼審查", "資安檢查", "review", "audit"],
      origin: "builtin",
      enabled: true,
      relative_path: ".aihub/skills/code-review-guard/SKILL.md",
      content: serializeSkillMarkdown({
        name: "程式碼安全審查",
        description: "逐行檢查輸入驗證、邊界條件、資安風險與可維護性，依嚴重度列出修正建議。",
        category: "review",
        triggers: ["程式碼審查", "資安檢查", "review", "audit"],
        origin: "builtin",
        enabled: true,
        body: reviewBody,
      }),
      updated_at: nowIso,
    },
    {
      slug: "test-and-verify",
      name: "測試與邊界驗證",
      description: "自動拆解核心邏輯並規劃正常路徑、邊界值與錯誤處理的單元測試與驗證清單。",
      category: "testing",
      triggers: ["單元測試", "邊界驗證", "寫測試", "test"],
      origin: "builtin",
      enabled: true,
      relative_path: ".aihub/skills/test-and-verify/SKILL.md",
      content: serializeSkillMarkdown({
        name: "測試與邊界驗證",
        description: "自動拆解核心邏輯並規劃正常路徑、邊界值與錯誤處理的單元測試與驗證清單。",
        category: "testing",
        triggers: ["單元測試", "邊界驗證", "寫測試", "test"],
        origin: "builtin",
        enabled: true,
        body: testBody,
      }),
      updated_at: nowIso,
    },
  ];
}
