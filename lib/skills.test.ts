import test from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import {
  buildSkillCreationSteps,
  createSeedSkills,
  detectSkillCreationIntent,
  ensureUniqueSlug,
  matchSkillsForPrompt,
  parseSkillMarkdown,
  resolveSafeSkillFilePath,
  sanitizeSkillSlug,
  serializeSkillMarkdown,
  synthesizeSkillFromGoal,
} from "./skills";

test("sanitizeSkillSlug strips traversal tokens and produces clean kebab-case slugs", () => {
  assert.equal(sanitizeSkillSlug("../../etc/passwd"), "etc-passwd");
  assert.equal(sanitizeSkillSlug("API Performance Guard!"), "api-performance-guard");
  const zhSlug = sanitizeSkillSlug("幫我做一個檢查資安與 SQL 的技能");
  assert.match(zhSlug, /^[a-z0-9][a-z0-9-]{0,62}$/);
  assert.ok(zhSlug.includes("security") || zhSlug.includes("sql"));
});

test("resolveSafeSkillFilePath confines paths strictly inside .aihub/skills", () => {
  const projectPath = "/tmp/demo-project";
  const resolved = resolveSafeSkillFilePath(projectPath, "my-test-skill");
  assert.equal(resolved.relativePath, ".aihub/skills/my-test-skill/SKILL.md");
  assert.ok(resolved.filePath.startsWith(path.resolve(projectPath, ".aihub", "skills") + path.sep));

  assert.throws(() => resolveSafeSkillFilePath(projectPath, "../escape"), /無效的 Skill 代碼/);
  assert.throws(() => resolveSafeSkillFilePath(projectPath, "foo/bar"), /無效的 Skill 代碼/);
  assert.throws(() => resolveSafeSkillFilePath(projectPath, ".hidden"), /無效的 Skill 代碼/);
});

test("serializeSkillMarkdown and parseSkillMarkdown round-trip cleanly", () => {
  const md = serializeSkillMarkdown({
    name: "API 效能檢測 Skill",
    description: "檢查 N+1 查詢與快取策略",
    category: "review",
    triggers: ["API 效能", "N+1"],
    origin: "ai",
    enabled: true,
    body: "# API 效能檢測 Skill\n\n## 步驟\n1. 檢查查詢。",
  });

  const parsed = parseSkillMarkdown(md, "api-perf", ".aihub/skills/api-perf/SKILL.md", "2026-11-25T00:00:00.000Z");
  assert.equal(parsed.name, "API 效能檢測 Skill");
  assert.equal(parsed.description, "檢查 N+1 查詢與快取策略");
  assert.equal(parsed.category, "review");
  assert.equal(parsed.origin, "ai");
  assert.equal(parsed.enabled, true);
  assert.deepEqual(parsed.triggers, ["API 效能", "N+1"]);
});

test("detectSkillCreationIntent recognizes Chinese, English, and slash commands without false positives", () => {
  assert.equal(detectSkillCreationIntent("幫我做一個專門檢查 TypeScript 型別的 skill").isSkillCreation, true);
  assert.equal(detectSkillCreationIntent("建立一個「部署前檢查」技能").requestedName, "部署前檢查");
  assert.equal(detectSkillCreationIntent("/create-skill 自動撰寫 API 文件").isSkillCreation, true);
  assert.equal(detectSkillCreationIntent("Create a custom skill for database migrations").isSkillCreation, true);

  assert.equal(detectSkillCreationIntent("請幫我檢查 server.ts 的錯誤處理").isSkillCreation, false);
  assert.equal(detectSkillCreationIntent("今天的天氣如何？").isSkillCreation, false);
});

test("synthesizeSkillFromGoal builds valid persistent SKILL.md and avoids slug collisions", () => {
  const first = synthesizeSkillFromGoal({
    goal: "自動檢查 TypeScript 型別錯誤與 API 驗證邏輯",
    modelLabel: "GPT-5.3 Codex",
    projectName: "ai-hub",
    existingSlugs: [],
  });
  assert.match(first.slug, /^[a-z0-9][a-z0-9-]{0,62}$/);
  assert.equal(first.origin, "ai");
  assert.equal(first.enabled, true);
  assert.ok(first.content.startsWith("---\n"));
  assert.ok(first.content.includes("## 執行步驟"));
  assert.ok(first.triggers.length >= 2);

  const second = synthesizeSkillFromGoal({
    goal: "自動檢查 TypeScript 型別錯誤與 API 驗證邏輯",
    existingSlugs: [first.slug],
  });
  assert.notEqual(second.slug, first.slug);
  assert.equal(ensureUniqueSlug(first.slug, [first.slug]), `${first.slug}-2`);

  const steps = buildSkillCreationSteps({
    goal: "檢查 API",
    skill: first,
    modelLabels: ["GPT-5.3 Codex"],
    projectName: "ai-hub",
  });
  assert.equal(steps.length, 5);
});

test("matchSkillsForPrompt merges explicit mounted skills and trigger-matched enabled skills", () => {
  const seeds = createSeedSkills("ai-hub", "2026-11-25T00:00:00.000Z");
  const matched = matchSkillsForPrompt("請幫我寫單元測試驗證邊界條件", seeds, ["code-review-guard"]);
  assert.deepEqual(
    matched.map((s) => s.slug),
    ["code-review-guard", "test-and-verify"]
  );
});
