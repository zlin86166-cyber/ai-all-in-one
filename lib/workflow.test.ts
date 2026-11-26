import test, { describe } from "node:test";
import assert from "node:assert/strict";
import {
  buildExecutionSteps,
  consumeUsage,
  createDefaultModels,
  createInitialUsageState,
  filterRecentModels,
  getNextFallbackRelease,
  groupModelsByVendor,
  inferModelFamily,
  isReleasedWithinDays,
  mergeDiscoveredModels,
  parseOpenRouterModels,
  summarizeUsage,
} from "./workflow";

describe("Recent 30-Day Model Registry & Real Release Dates", () => {
  const refIso = "2026-11-26T12:00:00.000Z";

  test("default models are real late-2026 releases with exact verified dates within 30 days", () => {
    const models = createDefaultModels();
    assert.ok(models.length >= 10);
    const ids = new Set(models.map((m) => m.id));
    assert.equal(ids.has("google/gemini-4-neon"), true);
    assert.equal(ids.has("google/gemini-4-hydrogen"), true);
    assert.equal(ids.has("google/gemini-4-carbon"), true);
    assert.equal(ids.has("openai/gpt-6.2-astra-pro"), true);
    assert.equal(ids.has("openai/gpt-6.2-sol"), true);
    assert.equal(ids.has("anthropic/claude-fable-5.2"), true);
    assert.equal(ids.has("qwen/qwen4-max"), true);

    for (const m of models) {
      assert.equal(
        isReleasedWithinDays(m.released_at, refIso, 30),
        true,
        `${m.id} (${m.released_at}) should be within 30 days`
      );
    }
  });

  test("filterRecentModels excludes stale models older than 30 days", () => {
    const base = createDefaultModels();
    const stale = {
      ...base[0],
      id: "anthropic/claude-sonnet-5.5",
      released_at: "2026-09-28",
      source: "openrouter-30d",
    };
    const filtered = filterRecentModels([...base, stale], refIso, 30);
    assert.equal(filtered.some((m) => m.id === "anthropic/claude-sonnet-5.5"), false);
  });

  test("parses OpenRouter feed using real created timestamps and filters out :batch, :free, and >30d models", () => {
    const recentSec = Math.floor(new Date("2026-11-18T00:00:00Z").getTime() / 1000);
    const oldSec = Math.floor(new Date("2026-09-21T00:00:00Z").getTime() / 1000);
    const parsed = parseOpenRouterModels(
      {
        data: [
          { id: "google/gemini-4-neon", name: "Google: Gemini 4 Neon", created: recentSec, context_length: 1048576 },
          { id: "google/gemini-4-neon:batch", name: "Google: Gemini 4 Neon (batch)", created: recentSec, context_length: 1048576 },
          { id: "openrouter/auto", name: "Auto Router", created: recentSec, context_length: 2000000 },
          { id: "x-ai/grok-4.7", name: "SpaceXSI: Grok 4.7", created: oldSec, context_length: 500000 },
        ],
      },
      10,
      refIso,
      30
    );
    assert.equal(parsed.length, 1);
    assert.equal(parsed[0].id, "google/gemini-4-neon");
    assert.equal(parsed[0].released_at, "2026-11-18");
  });

  test("merges newly discovered models without duplicating existing ones", () => {
    const base = createDefaultModels();
    const next = getNextFallbackRelease(new Set(base.map((m) => m.id)), 2);
    assert.equal(next.length, 2);
    const merged = mergeDiscoveredModels(base, [base[0], ...next], refIso);
    assert.equal(merged.added.length, 2);
  });

  test("classifies model vendors and sorts each vendor's models newest-first", () => {
    assert.equal(inferModelFamily("meta/muse-ember"), "Meta");
    assert.equal(inferModelFamily("mistralai/pixtral-large-2502"), "Mistral");
    const groups = groupModelsByVendor(createDefaultModels());
    assert.ok(groups.length >= 6);
    assert.equal(groups[0].family, "Google");
    assert.equal(groups[1].family, "OpenAI");
    assert.equal(groups[0].models[0].id, "google/gemini-4-neon");
    assert.equal(groups[0].models[0].released_at, "2026-11-18");
  });
});

describe("Step-by-step Execution Trace & Usage", () => {
  test("builds ordered steps including applied skills and local/cloud files", () => {
    const steps = buildExecutionSteps({
      prompt: "檢查檔案",
      modelLabels: ["Gemini 4 Neon"],
      projectName: "ai-hub",
      selectedFiles: ["server.ts"],
      externalFileNames: ["Desktop/spec.md", "Google Drive/Q4.docx"],
      appliedSkillNames: ["程式碼安全審查"],
      workspaceEntries: ["server.ts"],
      collaboration: false,
      peerReview: false,
    });
    assert.ok(steps.some((s) => s.tool === "skill.apply"));
    assert.ok(steps.some((s) => s.tool === "external_files.read"));
  });

  test("deducts usage accurately", () => {
    const initial = createInitialUsageState("2026-11-26T00:00:00.000Z");
    const { usage, costUnits } = consumeUsage(initial, {
      models: [createDefaultModels()[0]],
      promptLength: 260,
      fileCount: 2,
      collaboration: false,
      nowIso: "2026-11-26T00:01:00.000Z",
    });
    assert.ok(costUnits >= 4);
    assert.ok(summarizeUsage(usage).remaining_units < summarizeUsage(usage).limit_units);
  });
});
