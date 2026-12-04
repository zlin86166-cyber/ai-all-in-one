(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

  const state = {
    view: "chat",
    projects: [],
    currentProjectId: null,
    conversations: [],
    currentConversationId: null,
    messages: [],
    activeTasks: [],
    pollTimer: null,
    pollInFlight: false,
    conversationLoadToken: 0,
    sending: false,
    ollamaModel: "",

    models: [],
    vendorGroups: [],
    vendorCatalog: {},
    selectedModelIds: [],
    selectedFamily: "ALL",
    modelTracker: null,
    usage: null,

    skills: [],
    skillCategories: {},
    activeSkillSlug: null,
    mountedSkillSlugs: new Set(),
    pendingDeleteSkillSlug: null,

    // 3-Source File Drawer state
    fileTab: "local",
    workspacePath: "",
    workspaceParent: null,
    workspaceEntries: [],
    selectedWorkspaceFiles: new Set(),
    localFiles: new Map(), // key -> { id, name, relativePath, size, mimeType, content, binary, selected }
    drive: {
      ready: false,
      signedIn: false,
      user: null,
      loading: false,
      folderStack: [],
      currentFolderId: null,
      searchQuery: "",
      items: [],
      attached: new Map(), // driveId -> { id, name, mimeType, size, content, binary, webViewLink }
    },

    // Node Network & Auto-Popup state
    network: {
      popupOpen: false,
      autoPopup: false,
      stats: { read: 0, add: 0, delete: 0, beams: 0 },
      feed: [],
      demoTimer: null,
      sse: null,
      fullViz: null,
      popupViz: null,
      graph: { nodes: [], links: [] },
    },
  };

  // ==================== SAFE UTILITIES ====================
  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatBytes(bytes) {
    const n = Number(bytes || 0);
    if (!Number.isFinite(n) || n <= 0) return "0 B";
    if (n < 1024) return `${n} B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
    return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  }

  function formatDuration(ms) {
    const n = Number(ms || 0);
    if (n < 1000) return `${Math.max(100, Math.round(n))} ms`;
    return `${(n / 1000).toFixed(1)} s`;
  }

  function formatTime(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    return d.toLocaleTimeString("zh-TW", { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
  }

  function formatMarkdown(raw) {
    const escaped = escapeHtml(raw);
    const blocks = escaped.split(/\n{2,}/);
    return blocks
      .map((block) => {
        const lines = block.split("\n");
        const isList = lines.every((l) => /^\s*[-*]\s+/.test(l));
        const inline = (s) =>
          s
            .replace(/`([^`]+)`/g, "<code>$1</code>")
            .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
        if (isList) {
          return `<ul>${lines.map((l) => `<li>${inline(l.replace(/^\s*[-*]\s+/, ""))}</li>`).join("")}</ul>`;
        }
        return `<p>${lines.map(inline).join("<br>")}</p>`;
      })
      .join("");
  }

  function showToast(message, isError = false) {
    const region = $("toast-region");
    if (!region) return;
    const toast = document.createElement("div");
    toast.className = `toast${isError ? " error" : ""}`;
    toast.textContent = message;
    region.appendChild(toast);
    setTimeout(() => {
      toast.remove();
    }, 3400);
  }

  async function api(url, options = {}) {
    const headers = { ...(options.headers || {}) };
    if (options.body && !(options.body instanceof FormData) && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    const res = await fetch(url, { ...options, headers });
    const text = await res.text();
    let data = {};
    try {
      data = text ? JSON.parse(text) : {};
    } catch {
      data = { error: text || `HTTP ${res.status}` };
    }
    if (!res.ok) {
      const err = new Error(data.error || `要求失敗（HTTP ${res.status}）`);
      err.status = res.status;
      throw err;
    }
    return data;
  }

  // ==================== NAVIGATION & VIEWS ====================
  function switchView(nextView) {
    const allowed = new Set(["chat", "skills", "models", "network"]);
    if (!allowed.has(nextView)) return;
    state.view = nextView;

    document.querySelectorAll("[data-view]").forEach((el) => {
      if (el.id === "sidebar-usage-trigger") return;
      el.classList.toggle("active", el.dataset.view === nextView);
    });
    document.querySelectorAll("[data-view-panel]").forEach((panel) => {
      panel.classList.toggle("active", panel.dataset.viewPanel === nextView);
    });

    closeMobileSidebar();
    closePopovers();

    if (nextView === "network") {
      requestAnimationFrame(() => {
        if (state.network.fullViz) state.network.fullViz.resize();
      });
    } else if (nextView === "skills") {
      renderSkillStudio();
    } else if (nextView === "models") {
      renderModelsView();
    }
  }

  function openMobileSidebar() {
    document.body.classList.add("mobile-nav-open");
    $("mobile-sidebar-backdrop")?.classList.remove("hidden");
  }

  function closeMobileSidebar() {
    document.body.classList.remove("mobile-nav-open");
    $("mobile-sidebar-backdrop")?.classList.add("hidden");
  }

  function closePopovers() {
    $("provider-menu")?.classList.add("hidden");
    $("skill-menu")?.classList.add("hidden");
    $("provider-picker")?.setAttribute("aria-expanded", "false");
    $("skill-picker-btn")?.setAttribute("aria-expanded", "false");
  }

  // ==================== USAGE & MODELS (RECENT 30 DAYS) ====================
  function getActiveModels() {
    const resolved = state.selectedModelIds
      .map((id) => state.models.find((m) => m.id === id))
      .filter(Boolean);
    if (resolved.length) return resolved;
    return state.models.length ? [state.models[0]] : [];
  }

  function getPrimaryModel() {
    return getActiveModels()[0] || null;
  }

  function renderUsage() {
    const usage = state.usage;
    if (!usage?.summary) return;
    const { overall_percent: pct, remaining_units: rem, limit_units: lim, status } = usage.summary;
    const safePct = Number.isFinite(pct) ? pct : 100;
    const safeRem = Number.isFinite(rem) ? rem : 0;
    const safeLim = Number.isFinite(lim) ? lim : 1000;
    const barClass = status === "critical" ? "critical" : status === "low" ? "low" : "";

    if ($("topbar-usage-percent")) $("topbar-usage-percent").textContent = `${safePct}%`;
    if ($("topbar-usage-bar")) {
      $("topbar-usage-bar").style.width = `${safePct}%`;
      $("topbar-usage-bar").className = barClass;
    }
    if ($("sidebar-usage-percent")) $("sidebar-usage-percent").textContent = `${safePct}%`;
    if ($("sidebar-usage-bar")) {
      $("sidebar-usage-bar").style.width = `${safePct}%`;
      $("sidebar-usage-bar").className = barClass;
    }
    if ($("sidebar-usage-units")) $("sidebar-usage-units").textContent = `${safeRem} / ${safeLim} 點`;

    const grid = $("usage-windows-grid");
    if (grid && Array.isArray(usage.windows)) {
      grid.innerHTML = usage.windows
        .map((win) => {
          const limit = Number(win.limit_units || 0);
          const remaining = Math.max(0, Number(win.remaining_units || 0));
          const used = Math.max(0, limit - remaining);
          const wPct = Math.round(Number(win.remaining_percent ?? (limit > 0 ? (remaining / limit) * 100 : 0)));
          const cls = wPct <= 10 ? "critical" : wPct <= 25 ? "low" : "";
          return `
            <div class="usage-card">
              <div class="usage-card-top">
                <span>${escapeHtml(win.label)}</span>
                <strong>${wPct}%</strong>
              </div>
              <div class="usage-meter"><i class="${cls}" style="width:${wPct}%"></i></div>
              <div class="usage-card-meta">
                <span>剩餘 ${remaining} / ${limit} ${escapeHtml(win.unit_label || "點")}</span>
                <span>已用 ${used} · ${escapeHtml(win.reset_label || "")}</span>
              </div>
            </div>
          `;
        })
        .join("");
    }
  }

  function renderModelPickerButton() {
    const primary = getPrimaryModel();
    const labelEl = $("provider-picker-label");
    if (labelEl) {
      labelEl.textContent = primary ? `${primary.family} · ${primary.short_label}` : "選擇模型";
    }
    if (primary && window.RadialNetworkAPI) {
      window.RadialNetworkAPI.setActiveModelLabel(primary.short_label);
    }
  }

  function renderModelPopover() {
    const menu = $("provider-menu");
    if (!menu) return;
    const groups = state.vendorGroups || [];
    const activeSet = new Set(state.selectedModelIds);

    menu.innerHTML = `
      <div class="popover-head">
        <span>近 30 天最新廠家模型</span>
        <button type="button" class="text-button" data-open-models="1">完整清單 →</button>
      </div>
      ${groups
        .map(
          (g) => `
          <div class="vendor-group-block">
            <div class="vendor-group-label">
              <span class="vendor-mini-badge">${escapeHtml(g.badge || g.family?.slice(0, 2) || "AI")}</span>
              <span>${escapeHtml(g.zhName || g.label || g.family)}</span>
            </div>
            ${g.models
              .map((m) => {
                const selected = activeSet.has(m.id);
                return `
                  <button type="button" class="popover-option${selected ? " selected" : ""}" data-select-model="${escapeHtml(m.id)}">
                    <div>
                      <strong>${escapeHtml(m.label)}</strong>
                      <small>${escapeHtml(m.detail || m.id)}</small>
                    </div>
                    <span class="fresh-tag">${escapeHtml(m.released_at || "")}</span>
                  </button>
                `;
              })
              .join("")}
          </div>
        `
        )
        .join("")}
    `;
  }

  function renderModelsView() {
    renderUsage();
    const groups = state.vendorGroups || [];
    const filterEl = $("family-filter");
    if (filterEl) {
      const total = state.models.length;
      const pills = [
        `<button type="button" class="filter-btn${state.selectedFamily === "ALL" ? " active" : ""}" data-family-filter="ALL">全部廠家 (${total})</button>`,
        ...groups.map(
          (g) =>
            `<button type="button" class="filter-btn${state.selectedFamily === g.family ? " active" : ""}" data-family-filter="${escapeHtml(g.family)}">${escapeHtml(g.family)} (${g.models.length})</button>`
        ),
      ];
      filterEl.innerHTML = pills.join("");
    }

    const subtitle = $("model-catalog-subtitle");
    if (subtitle && state.modelTracker) {
      subtitle.textContent = `展示 ${state.models.length} 個目錄項目（含本機示範）。這裡的模型未連線；Ollama 請從對話頁另行連線。`;
    }

    const catalog = $("model-grid");
    if (!catalog) return;
    const visibleGroups =
      state.selectedFamily === "ALL"
        ? groups
        : groups.filter((g) => g.family === state.selectedFamily);

    const activeSet = new Set(state.selectedModelIds);
    catalog.innerHTML = visibleGroups
      .map(
        (g) => `
        <section class="vendor-section">
          <div class="vendor-section-header">
            <div class="vendor-section-heading">
              <div class="vendor-emblem">${escapeHtml(g.badge || g.family?.slice(0, 2) || "AI")}</div>
              <div>
                <h3>${escapeHtml(g.zhName || g.label || g.family)}</h3>
                <p>${escapeHtml(g.tagline)}</p>
              </div>
            </div>
            <span class="mono-muted">${g.models.length} 款近 30 天模型</span>
          </div>
          <div class="model-grid">
            ${g.models
              .map((m) => {
                const isActive = activeSet.has(m.id);
                return `
                  <article class="model-card${isActive ? " active" : ""}">
                    <div class="model-card-top">
                      <div>
                        <h4>${escapeHtml(m.label)}</h4>
                        <p>${escapeHtml(m.detail || "")}</p>
                      </div>
                      <button type="button" class="${isActive ? "primary-button" : "soft-button"}" data-pick-model-card="${escapeHtml(m.id)}">
                        ${isActive ? "使用中" : "切換使用"}
                      </button>
                    </div>
                    <div class="model-card-footer">
                      <span>發布：${escapeHtml(m.released_at || "近期")}</span>
                      <span>${escapeHtml(String(m.context_k || 128))}K context</span>
                    </div>
                  </article>
                `;
              })
              .join("")}
          </div>
        </section>
      `
      )
      .join("");
  }

  function selectSingleModel(modelId) {
    if (!modelId) return;
    state.selectedModelIds = [modelId];
    renderModelPickerButton();
    renderModelPopover();
    renderModelsView();
    closePopovers();
  }

  // ==================== SKILLS & SKILL STUDIO ====================
  function renderSkillCountsAndMenus() {
    if ($("nav-skill-count")) $("nav-skill-count").textContent = String(state.skills.length);
    const pickerLabel = $("skill-picker-label");
    if (pickerLabel) {
      pickerLabel.textContent =
        state.mountedSkillSlugs.size > 0 ? `技能 (${state.mountedSkillSlugs.size})` : "技能";
    }

    const menu = $("skill-menu");
    if (menu) {
      menu.innerHTML = `
        <div class="popover-head">
          <span>掛載專案 Skill 至對話</span>
          <button type="button" class="text-button" data-open-skills="1">開啟工坊 →</button>
        </div>
        ${
          state.skills.length
            ? state.skills
                .map((skill) => {
                  const mounted = state.mountedSkillSlugs.has(skill.slug);
                  return `
                    <button type="button" class="popover-option${mounted ? " selected" : ""}" data-toggle-skill="${escapeHtml(skill.slug)}">
                      <div>
                        <strong>${escapeHtml(skill.name)}</strong>
                        <small>${escapeHtml(skill.description || skill.relative_path)}</small>
                      </div>
                      <span class="fresh-tag">${mounted ? "已掛載" : "掛載"}</span>
                    </button>
                  `;
                })
                .join("")
            : `<div class="empty-list">尚未建立任何 Skill</div>`
        }
      `;
    }
  }

  function renderSkillStudio() {
    renderSkillCountsAndMenus();
    if ($("skill-list-count")) {
      $("skill-list-count").textContent = `專案技能 (${state.skills.length})`;
    }

    if (!state.activeSkillSlug && state.skills.length > 0) {
      state.activeSkillSlug = state.skills[0].slug;
    }
    if (state.activeSkillSlug && !state.skills.some((s) => s.slug === state.activeSkillSlug)) {
      state.activeSkillSlug = state.skills[0]?.slug || null;
    }

    const cardsEl = $("skill-cards");
    if (cardsEl) {
      if (!state.skills.length) {
        cardsEl.innerHTML = `<div class="empty-list">尚無 Skill，請在上方輸入目標，再用本機範本建立。</div>`;
      } else {
        cardsEl.innerHTML = state.skills
          .map((skill) => {
            const active = skill.slug === state.activeSkillSlug;
            const mounted = state.mountedSkillSlugs.has(skill.slug);
            const originLabel = skill.origin === "ai" ? "AI 自建" : skill.origin === "user" ? "自訂" : "內建";
            const catLabel = state.skillCategories?.[skill.category]?.label || skill.category;
            return `
              <button type="button" class="skill-card${active ? " active" : ""}" data-select-skill="${escapeHtml(skill.slug)}">
                <div class="skill-card-top">
                  <strong>${escapeHtml(skill.name)}</strong>
                  <span class="skill-origin-tag">${escapeHtml(originLabel)}</span>
                </div>
                <p>${escapeHtml(skill.description)}</p>
                <div class="skill-card-foot">
                  <span>${escapeHtml(catLabel)}</span>
                  <span class="${mounted ? "skill-mounted-dot" : ""}">${mounted ? "● 已掛載對話" : skill.slug}</span>
                </div>
              </button>
            `;
          })
          .join("");
      }
    }

    const activeSkill = state.skills.find((s) => s.slug === state.activeSkillSlug) || null;
    const titleEl = $("skill-editor-title");
    const pathEl = $("skill-editor-path");
    const contentEl = $("skill-editor-content");
    const mountBtn = $("skill-mount-btn");
    const saveBtn = $("skill-save-btn");
    const deleteBtn = $("skill-delete-btn");

    if (!activeSkill) {
      if (titleEl) titleEl.textContent = "選取左側 Skill 檢視或編輯";
      if (pathEl) pathEl.textContent = "—";
      if (contentEl) contentEl.value = "";
      mountBtn?.classList.add("hidden");
      saveBtn?.classList.add("hidden");
      deleteBtn?.classList.add("hidden");
      return;
    }

    if (titleEl) titleEl.textContent = activeSkill.name;
    if (pathEl) pathEl.textContent = activeSkill.relative_path;
    if (contentEl && contentEl.dataset.loadedSlug !== activeSkill.slug) {
      contentEl.value = activeSkill.content || "";
      contentEl.dataset.loadedSlug = activeSkill.slug;
    }
    const isMounted = state.mountedSkillSlugs.has(activeSkill.slug);
    if (mountBtn) {
      mountBtn.classList.remove("hidden");
      mountBtn.textContent = isMounted ? "取消掛載" : "掛載到對話";
    }
    saveBtn?.classList.remove("hidden");
    if (deleteBtn) {
      deleteBtn.classList.remove("hidden");
      deleteBtn.textContent = state.pendingDeleteSkillSlug === activeSkill.slug ? "再點一次確認刪除" : "刪除";
    }
  }

  function toggleSkillMounted(slug) {
    if (!slug) return;
    if (state.mountedSkillSlugs.has(slug)) {
      state.mountedSkillSlugs.delete(slug);
    } else {
      state.mountedSkillSlugs.add(slug);
    }
    renderSkillCountsAndMenus();
    renderSkillStudio();
    renderContextChips();
  }

  // ==================== CONVERSATIONS & CHAT ====================
  function renderConversations() {
    const list = $("conversation-list");
    if (!list) return;
    list.innerHTML = state.conversations
      .map((c) => {
        const active = c.id === state.currentConversationId;
        return `
          <div class="conversation-item${active ? " active" : ""}" data-conv-id="${escapeHtml(c.id)}">
            <span class="conversation-item-title">${escapeHtml(c.title)}</span>
            <button type="button" class="conversation-delete" data-delete-conv="${escapeHtml(c.id)}" aria-label="刪除對話" title="刪除對話">
              <svg viewBox="0 0 24 24"><path d="m6 6 12 12M18 6 6 18"/></svg>
            </button>
          </div>
        `;
      })
      .join("");

    const current = state.conversations.find((c) => c.id === state.currentConversationId);
    if ($("current-title")) {
      $("current-title").textContent = current ? current.title : "新對話";
    }
  }

  function renderThinkingPanel(thinking, isLive = false) {
    const steps = Array.isArray(thinking?.steps) ? thinking.steps : [];
    if (!steps.length) return "";
    const doneCount = steps.filter((s) => s.status === "done").length;
    const summaryText = isLive
      ? `執行中（${doneCount}/${steps.length} 步）· ${steps.find((s) => s.status === "running")?.title || "處理中"}`
      : `示範紀錄：${steps.length} 個流程步驟（${formatDuration(thinking.total_duration_ms)}）`;

    return `
      <details class="thinking-panel"${isLive ? " open" : ""}>
        <summary>
          <span class="thinking-summary-main">
            ${isLive ? `<span class="task-spinner" aria-hidden="true"></span>` : `<span>✓</span>`}
            <span>${escapeHtml(summaryText)}</span>
          </span>
          <svg class="thinking-chevron" viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg>
        </summary>
        <div class="thinking-steps-body">
          ${steps
            .map((step) => {
              const icon = step.status === "done" ? "✓" : step.status === "running" ? "●" : "○";
              const statusText =
                step.status === "done"
                  ? formatDuration(step.duration_ms || 300)
                  : step.status === "running"
                    ? "進行中"
                    : "待執行";
              return `
                <div class="thinking-step ${escapeHtml(step.status)}">
                  <span class="thinking-step-icon">${icon}</span>
                  <div>
                    <div><strong>${escapeHtml(step.title)}</strong></div>
                    ${step.detail ? `<div class="thinking-step-detail">${escapeHtml(step.detail)}</div>` : ""}
                  </div>
                  <span class="thinking-step-status">${escapeHtml(statusText)}</span>
                </div>
              `;
            })
            .join("")}
        </div>
      </details>
    `;
  }

  function renderMessages() {
    const emptyEl = $("empty-state");
    const listEl = $("messages");
    if (!emptyEl || !listEl) return;

    const runningTasks = state.activeTasks.filter((t) => ["queued", "running", "cancelling"].includes(t.status));
    const stoppedTasks = state.activeTasks.filter((t) => ["failed", "cancelled"].includes(t.status));
    const hasContent = state.messages.length > 0 || runningTasks.length > 0 || stoppedTasks.length > 0;

    emptyEl.classList.toggle("hidden", hasContent);
    listEl.classList.toggle("hidden", !hasContent);
    if (!hasContent) {
      listEl.innerHTML = "";
      return;
    }

    const htmlParts = state.messages.map((msg) => {
      if (msg.role === "user") {
        const badges = [];
        const ext = Array.isArray(msg.metadata?.external_files) ? msg.metadata.external_files : [];
        const sel = Array.isArray(msg.metadata?.selected_files) ? msg.metadata.selected_files : [];
        const skills = Array.isArray(msg.metadata?.applied_skills) ? msg.metadata.applied_skills : [];
        for (const f of ext) {
          badges.push(`${f.source === "google_drive" ? "雲端" : "本機"} · ${f.name}`);
        }
        for (const p of sel) {
          badges.push(`專案 · ${String(p).split(/[\\/]/).pop()}`);
        }
        for (const s of skills) {
          badges.push(`Skill · ${s.name}`);
        }
        return `
          <div class="message user">
            <div class="message-content">
              <p>${escapeHtml(msg.content).replace(/\n/g, "<br>")}</p>
              ${
                badges.length
                  ? `<div class="message-badges">${badges.map((b) => `<span class="message-badge">${escapeHtml(b)}</span>`).join("")}</div>`
                  : ""
              }
            </div>
          </div>
        `;
      }

      const labels = msg.metadata?.execution_mode === "local_demo" ? "本機示範" : (Array.isArray(msg.metadata?.model_labels) ? msg.metadata.model_labels.join(" + ") : msg.provider_id || "AI");
      const thinkingHtml = msg.metadata?.thinking ? renderThinkingPanel(msg.metadata.thinking, false) : "";
      const createdSkill = msg.metadata?.created_skill;
      const isMounted = createdSkill ? state.mountedSkillSlugs.has(createdSkill.slug) : false;
      const skillCardHtml = createdSkill
        ? `
          <div class="created-skill-card" data-created-skill-card="${escapeHtml(createdSkill.slug)}">
            <div class="created-skill-info">
              <strong>已保存 Skill：${escapeHtml(createdSkill.name)}</strong>
              <span>${escapeHtml(createdSkill.relative_path)}</span>
            </div>
            <div class="created-skill-actions">
              <button type="button" class="soft-button" data-edit-created-skill="${escapeHtml(createdSkill.slug)}">在技能庫編輯</button>
              <button type="button" class="primary-button" data-mount-created-skill="${escapeHtml(createdSkill.slug)}">${isMounted ? "已掛載到對話" : "立即掛載到對話"}</button>
            </div>
          </div>
        `
        : "";

      return `
        <div class="message assistant">
          <div class="message-avatar">AI</div>
          <div class="message-body">
            <div class="message-meta">
              <strong>${escapeHtml(labels)}</strong>
              <span>· ${escapeHtml(formatTime(msg.created_at))}</span>
            </div>
            <div class="message-content">
              ${thinkingHtml}
              <div class="message-reply-body">${formatMarkdown(msg.content)}</div>
              ${skillCardHtml}
            </div>
          </div>
        </div>
      `;
    });

    for (const task of runningTasks) {
      const modelTitle = Array.isArray(task.model_labels) ? task.model_labels.join(" + ") : task.title;
      htmlParts.push(`
        <div class="message assistant" data-live-task="${escapeHtml(task.id)}">
          <div class="message-avatar">AI</div>
          <div class="message-body">
            <div class="message-meta">
              <strong>${escapeHtml(modelTitle)}</strong>
              <span>· ${task.metadata?.execution_mode === "ollama_local" ? "本機推論中" : "示範中"}</span>
            </div>
            <div class="message-content">
              ${renderThinkingPanel({ steps: task.steps }, true)}
              <div class="message-reply-body"><p>${task.metadata?.execution_mode === "ollama_local" ? "等待你電腦上的 Ollama 回傳文字…" : "正在示範處理流程，未呼叫外部模型。"}</p></div>
              <button type="button" class="soft-button" data-cancel-task="${escapeHtml(task.id)}">停止任務</button>
            </div>
          </div>
        </div>
      `);
    }

    for (const task of stoppedTasks) {
      htmlParts.push(`<div class="message assistant" data-stopped-task="${escapeHtml(task.id)}"><div class="message-body">
        <div class="message-content"><strong>${task.status === "cancelled" ? "任務已停止" : "任務未完成"}</strong>
        <p>${escapeHtml(task.error || task.prompt.slice(0, 80))}</p></div></div></div>`);
    }
    listEl.innerHTML = htmlParts.join("");
    const scroller = $("chat-scroll");
    if (scroller) {
      scroller.scrollTop = scroller.scrollHeight;
    }
  }

  function renderContextChips() {
    const container = $("context-chips");
    if (!container) return;

    const chips = [];
    for (const slug of state.mountedSkillSlugs) {
      const skill = state.skills.find((s) => s.slug === slug);
      if (!skill) continue;
      chips.push(`
        <span class="ctx-chip is-skill">
          <span>Skill · ${escapeHtml(skill.name)}</span>
          <button type="button" data-remove-skill="${escapeHtml(slug)}" aria-label="移除技能">
            <svg viewBox="0 0 24 24"><path d="m6 6 12 12M18 6 6 18"/></svg>
          </button>
        </span>
      `);
    }

    for (const item of state.localFiles.values()) {
      if (!item.selected) continue;
      chips.push(`
        <span class="ctx-chip is-local">
          <span>本機 · ${escapeHtml(item.name)}</span>
          <button type="button" data-remove-local="${escapeHtml(item.id)}" aria-label="移除本機檔案">
            <svg viewBox="0 0 24 24"><path d="m6 6 12 12M18 6 6 18"/></svg>
          </button>
        </span>
      `);
    }

    for (const item of state.drive.attached.values()) {
      chips.push(`
        <span class="ctx-chip is-drive">
          <span>Drive · ${escapeHtml(item.name)}</span>
          <button type="button" data-remove-drive="${escapeHtml(item.id)}" aria-label="移除雲端檔案">
            <svg viewBox="0 0 24 24"><path d="m6 6 12 12M18 6 6 18"/></svg>
          </button>
        </span>
      `);
    }

    for (const filePath of state.selectedWorkspaceFiles) {
      const name = String(filePath).split(/[\\/]/).pop() || filePath;
      chips.push(`
        <span class="ctx-chip">
          <span>專案 · ${escapeHtml(name)}</span>
          <button type="button" data-remove-workspace="${escapeHtml(filePath)}" aria-label="移除專案檔案">
            <svg viewBox="0 0 24 24"><path d="m6 6 12 12M18 6 6 18"/></svg>
          </button>
        </span>
      `);
    }

    container.innerHTML = chips.join("");

    const totalFiles = getTotalSelectedFileCount();
    const badge = $("selection-count");
    if (badge) {
      badge.textContent = String(totalFiles);
      badge.classList.toggle("hidden", totalFiles === 0);
    }
    const footerLabel = $("drawer-selection-label");
    if (footerLabel) {
      footerLabel.textContent = totalFiles > 0 ? `已選取 ${totalFiles} 個檔案將加入對話` : "尚未選取檔案";
    }
  }

  function getTotalSelectedFileCount() {
    let localCount = 0;
    for (const item of state.localFiles.values()) {
      if (item.selected) localCount += 1;
    }
    return localCount + state.drive.attached.size + state.selectedWorkspaceFiles.size;
  }

  async function loadConversation(conversationId) {
    if (!conversationId) return;
    const token = ++state.conversationLoadToken;
    const data = await api(`/api/conversations/${encodeURIComponent(conversationId)}`);
    if (token !== state.conversationLoadToken) return;
    state.currentConversationId = data.conversation.id;
    state.messages = data.messages || [];
    state.activeTasks = data.tasks || [];
    if (data.usage) state.usage = data.usage;
    if (Array.isArray(data.skills)) state.skills = data.skills;

    renderConversations();
    renderMessages();
    renderUsage();
    renderSkillCountsAndMenus();
    if (state.view === "skills") renderSkillStudio();

    const hasRunning = state.activeTasks.some((t) => ["queued", "running", "cancelling"].includes(t.status));
    if (hasRunning) {
      if (state.network.autoPopup && state.view === "chat") {
        openChatNetworkPopup(state.activeTasks[0]?.stage || "執行中");
      }
      scheduleConversationPoll();
    } else {
      stopConversationPoll();
      updateChatNetworkLiveStatus(false, "已就緒");
    }
  }

  function scheduleConversationPoll() {
    if (state.pollTimer) return;
    state.pollTimer = setInterval(async () => {
      if (!state.currentConversationId) {
        stopConversationPoll();
        return;
      }
      if (state.pollInFlight) return;
      const id = state.currentConversationId;
      const token = state.conversationLoadToken;
      state.pollInFlight = true;
      try {
        const beforeRunning = state.activeTasks.some((t) => ["queued", "running", "cancelling"].includes(t.status));
        const data = await api(`/api/conversations/${encodeURIComponent(id)}`);
        if (state.currentConversationId !== id || token !== state.conversationLoadToken) return;
        state.messages = data.messages || [];
        state.activeTasks = data.tasks || [];
        if (data.usage) state.usage = data.usage;
        if (Array.isArray(data.skills)) state.skills = data.skills;

        const stillRunning = state.activeTasks.some((t) => ["queued", "running", "cancelling"].includes(t.status));
        renderMessages();
        renderUsage();
        renderSkillCountsAndMenus();
        if (state.view === "skills") renderSkillStudio();

        if (stillRunning) {
          const stage = state.activeTasks.find((t) => t.status === "running")?.stage || "執行中";
          updateChatNetworkLiveStatus(true, stage);
        } else {
          stopConversationPoll();
          updateChatNetworkLiveStatus(false, "已就緒");
          if (beforeRunning) {
            refreshConversationsList().catch(() => {});
            refreshProjectGraph().catch(() => {});
          }
        }
      } catch (error) {
        if (state.currentConversationId === id && token === state.conversationLoadToken && error.status === 404) stopConversationPoll();
      } finally {
        state.pollInFlight = false;
      }
    }, 520);
  }

  function stopConversationPoll() {
    if (state.pollTimer) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
  }

  async function refreshConversationsList() {
    const list = await api("/api/conversations");
    if (Array.isArray(list)) {
      state.conversations = list;
      renderConversations();
    }
  }

  async function createNewConversation() {
    const conv = await api("/api/conversations", {
      method: "POST",
      body: JSON.stringify({ project_id: state.currentProjectId, title: "新對話" }),
    });
    state.conversations.unshift(conv);
    await loadConversation(conv.id);
    switchView("chat");
    $("prompt-input")?.focus();
  }

  async function sendPrompt(overrideText) {
    const input = $("prompt-input");
    const prompt = String(overrideText ?? input?.value ?? "").trim();
    if (!prompt || state.sending) return;
    const draft = input?.value;
    const sendBtn = $("send-message");
    state.sending = true;
    if (sendBtn) sendBtn.disabled = true;
    try {
      if (!state.currentConversationId) await createNewConversation();
      const conversationId = state.currentConversationId;
      const ollamaModel = state.ollamaModel;

      const activeModels = getActiveModels();
      const providerIds = activeModels.map((m) => m.id);
      if (!providerIds.length && !ollamaModel) {
        showToast("目前尚未選擇模型。", true);
        return;
      }

      const externalFiles = [];
      for (const item of state.localFiles.values()) {
        if (item.selected) {
          externalFiles.push({
            id: item.id,
            name: item.name,
            source: "local",
            mimeType: item.mimeType || "text/plain",
            size: item.size,
            content: item.content || "",
            relativePath: item.relativePath || item.name,
          });
        }
      }
      for (const item of state.drive.attached.values()) {
        externalFiles.push({
          id: item.id,
          name: item.name,
          source: "google_drive",
          mimeType: item.mimeType || "text/plain",
          size: item.size,
          content: item.content || "",
          webViewLink: item.webViewLink || "",
        });
      }

      const res = await api("/api/run", {
        method: "POST",
        body: JSON.stringify({
          prompt,
          execution_mode: ollamaModel ? "ollama_local" : "local_demo",
          ollama_model: ollamaModel || undefined,
          conversation_id: conversationId,
          project_id: state.currentProjectId,
          provider_ids: providerIds,
          selected_files: [...state.selectedWorkspaceFiles],
          external_files: externalFiles,
          skill_slugs: [...state.mountedSkillSlugs],
          collaboration: providerIds.length > 1,
        }),
      });
      if (input && overrideText === undefined && input.value === draft) {
        input.value = "";
        autoResizeTextarea(input);
      }
      if (res.usage) state.usage = res.usage;
      if (state.currentConversationId !== conversationId) {
        renderUsage();
        refreshConversationsList().catch(() => {});
        return;
      }
      if (state.network.autoPopup && state.view === "chat") openChatNetworkPopup(ollamaModel ? "本機推論中" : "示範中");
      if (res.message && !state.messages.some(message => message.id === res.message.id)) state.messages.push(res.message);
      if (Array.isArray(res.tasks)) {
        state.activeTasks = [...res.tasks, ...state.activeTasks];
      }
      renderUsage();
      renderMessages();
      updateChatNetworkLiveStatus(true, res.tasks?.[0]?.stage || "執行中");
      refreshConversationsList().catch(() => {});
      scheduleConversationPoll();
    } catch (err) {
      showToast(err.message || "送出訊息失敗。", true);
    } finally {
      state.sending = false;
      if (sendBtn) sendBtn.disabled = false;
    }
  }

  function autoResizeTextarea(el) {
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(150, Math.max(26, el.scrollHeight))}px`;
  }

  // ==================== REAL-TIME CIRCULAR NODE NETWORK & AUTO-POPUP ====================
  function openChatNetworkPopup(stageLabel) {
    state.network.popupOpen = true;
    $("view-chat")?.classList.add("net-popup-open");
    $("chat-network-popup")?.classList.remove("hidden");
    $("chat-network-pill")?.classList.add("hidden");
    if (stageLabel && $("chat-net-popup-stage")) {
      $("chat-net-popup-stage").textContent = stageLabel;
    }
    requestAnimationFrame(() => {
      if (state.network.popupViz) state.network.popupViz.resize();
    });
  }

  function closeChatNetworkPopup() {
    state.network.popupOpen = false;
    $("view-chat")?.classList.remove("net-popup-open");
    $("chat-network-popup")?.classList.add("hidden");
    $("chat-network-pill")?.classList.remove("hidden");
  }

  function updateChatNetworkLiveStatus(isRunning, stageLabel) {
    const dot = $("chat-net-live-dot");
    if (dot) dot.classList.toggle("is-running", Boolean(isRunning));
    if (stageLabel && $("chat-net-popup-stage")) {
      $("chat-net-popup-stage").textContent = stageLabel;
    }
    const pillStats = $("chat-net-pill-stats");
    if (pillStats) {
      const s = state.network.stats;
      const total = s.read + s.add + s.delete;
      pillStats.textContent = isRunning ? "脈衝中" : total > 0 ? `${total} 事件` : "待命";
    }
  }

  function recordVisualEvent(evt) {
    if (!evt) return;
    const type = evt.type === "add" || evt.type === "delete" ? evt.type : "read";
    state.network.stats[type] += 1;
    state.network.stats.beams += Number(evt.beamCount || 1);
    state.network.feed.unshift(evt);
    if (state.network.feed.length > 40) state.network.feed.length = 40;

    if ($("net-stat-read")) $("net-stat-read").textContent = String(state.network.stats.read);
    if ($("net-stat-add")) $("net-stat-add").textContent = String(state.network.stats.add);
    if ($("net-stat-delete")) $("net-stat-delete").textContent = String(state.network.stats.delete);
    if ($("net-stat-beams")) $("net-stat-beams").textContent = String(state.network.stats.beams);

    if ($("chat-net-cnt-read")) $("chat-net-cnt-read").textContent = String(state.network.stats.read);
    if ($("chat-net-cnt-add")) $("chat-net-cnt-add").textContent = String(state.network.stats.add);
    if ($("chat-net-cnt-delete")) $("chat-net-cnt-delete").textContent = String(state.network.stats.delete);

    const lastEl = $("chat-net-popup-last");
    if (lastEl) {
      const verb = type === "add" ? `新增 +${evt.charCount}` : type === "delete" ? `刪除 -${evt.charCount}` : "讀取";
      lastEl.textContent = `${verb} · ${evt.filePath}`;
    }

    const feedEl = $("network-event-feed");
    if (feedEl) {
      feedEl.innerHTML = state.network.feed
        .slice(0, 24)
        .map((row) => {
          const label = row.type === "add" ? `+${row.charCount}` : row.type === "delete" ? `-${row.charCount}` : "READ";
          return `
            <div class="network-feed-row">
              <span class="network-feed-type ${escapeHtml(row.type)}">${escapeHtml(label)}</span>
              <span class="network-feed-path" title="${escapeHtml(row.filePath)}">${escapeHtml(row.filePath)}</span>
              <span class="network-feed-meta">${escapeHtml(formatTime(row.timestamp))}</span>
            </div>
          `;
        })
        .join("");
    }

    if (state.view === "chat" && state.network.autoPopup && !state.network.popupOpen) {
      openChatNetworkPopup("即時訊號");
    }
  }

  async function refreshProjectGraph() {
    try {
      const data = await api(`/api/project-graph?project_id=${encodeURIComponent(state.currentProjectId || "")}`);
      state.network.graph = { nodes: data.nodes || [], links: data.links || [] };
      if (window.RadialNetworkAPI) {
        window.RadialNetworkAPI.setProjectGraph(state.network.graph);
      }
      if ($("network-graph-meta")) {
        $("network-graph-meta").textContent = `${state.network.graph.nodes.length} 個檔案節點 · ${state.network.graph.links.length} 條關聯弦線`;
      }
    } catch {
      // non-fatal
    }
  }

  function initVisualNetwork() {
    if (!window.RadialNetworkAPI) return;

    const fullMount = $("network-stage-mount");
    const popupMount = $("chat-network-popup-mount");

    if (fullMount) {
      state.network.fullViz = window.RadialNetworkAPI.mount(fullMount, {
        compact: false,
        onHover: (node) => {
          const bar = $("network-hover-path");
          if (bar) {
            bar.textContent = node ? `${node.path}（${node.lines || 0} 行）` : "懸停或點擊節點可發射讀取光束";
          }
        },
        onNodeClick: (node) => {
          if (node) {
            window.triggerVisualEvent({ type: "read", filePath: node.path, charCount: 0, source: "node-click" });
          }
        },
      });
    }

    if (popupMount) {
      state.network.popupViz = window.RadialNetworkAPI.mount(popupMount, { compact: true });
    }

    window.RadialNetworkAPI.onVisualEvent((evt) => {
      recordVisualEvent(evt);
    });

    // Connect SSE stream from CLI backend
    try {
      const sse = new EventSource("/api/visual-events/stream");
      state.network.sse = sse;
      sse.addEventListener("ready", () => {
        if ($("network-stream-status")) $("network-stream-status").textContent = "即時串流已連線";
      });
      sse.addEventListener("visual", (ev) => {
        try {
          const parsed = JSON.parse(ev.data);
          window.triggerVisualEvent(parsed);
        } catch {
          // ignore malformed
        }
      });
      sse.onerror = () => {
        if ($("network-stream-status")) $("network-stream-status").textContent = "等待重新連線…";
      };
    } catch {
      if ($("network-stream-status")) $("network-stream-status").textContent = "本機觸發模式";
    }
  }

  function pickRandomGraphFile() {
    const nodes = state.network.graph.nodes || [];
    if (!nodes.length) return "server.ts";
    return nodes[Math.floor(Math.random() * nodes.length)].path;
  }

  function fireTestBurst() {
    const files = [pickRandomGraphFile(), pickRandomGraphFile(), pickRandomGraphFile()];
    window.triggerVisualEvent({ type: "read", filePath: files[0], charCount: 0, source: "demo" });
    setTimeout(() => {
      window.triggerVisualEvent({ type: "add", filePath: files[1], charCount: 300, source: "demo" });
    }, 220);
    setTimeout(() => {
      window.triggerVisualEvent({ type: "delete", filePath: files[2], charCount: 200, source: "demo" });
    }, 460);
  }

  function toggleDemoLoop() {
    const btn = $("network-demo-toggle");
    if (state.network.demoTimer) {
      clearInterval(state.network.demoTimer);
      state.network.demoTimer = null;
      if (btn) {
        btn.setAttribute("aria-pressed", "false");
        btn.textContent = "啟動 Demo";
      }
      return;
    }
    if (btn) {
      btn.setAttribute("aria-pressed", "true");
      btn.textContent = "停止 Demo";
    }
    fireTestBurst();
    state.network.demoTimer = setInterval(() => {
      const types = ["read", "add", "delete"];
      const t = types[Math.floor(Math.random() * types.length)];
      window.triggerVisualEvent({
        type: t,
        filePath: pickRandomGraphFile(),
        charCount: t === "read" ? 0 : (Math.floor(Math.random() * 4) + 1) * 100,
        source: "demo-loop",
      });
    }, 900);
  }

  // ==================== UNIFIED 3-SOURCE FILE DRAWER ====================
  function openFileDrawer(tabName) {
    $("drawer-backdrop")?.classList.remove("hidden");
    $("file-drawer")?.classList.remove("hidden");
    if (tabName) switchFileTab(tabName);
    else switchFileTab(state.fileTab);
  }

  function closeFileDrawer() {
    $("drawer-backdrop")?.classList.add("hidden");
    $("file-drawer")?.classList.add("hidden");
  }

  function switchFileTab(tabName) {
    if (!["local", "drive", "workspace"].includes(tabName)) return;
    state.fileTab = tabName;
    document.querySelectorAll("[data-file-tab]").forEach((btn) => {
      const active = btn.dataset.fileTab === tabName;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll("[data-file-panel]").forEach((panel) => {
      panel.classList.toggle("active", panel.dataset.filePanel === tabName);
    });
    if (tabName === "workspace" && !state.workspaceEntries.length) {
      loadWorkspaceFiles().catch(() => {});
    } else if (tabName === "drive") {
      renderDrivePanel();
      if (state.drive.signedIn && !state.drive.items.length && !state.drive.loading) {
        loadDriveFiles().catch(() => {});
      }
    }
  }

  function showFilePreview(name, content, isBinary = false) {
    const box = $("file-preview");
    if (!box) return;
    box.classList.remove("hidden");
    if ($("preview-name")) $("preview-name").textContent = name;
    if ($("preview-content")) {
      $("preview-content").textContent = isBinary
        ? "（此檔案為二進位格式，已記錄基本中繼資料供 AI 參考。）"
        : String(content || "").slice(0, 8000) || "（檔案內容為空）";
    }
  }

  function hideFilePreview() {
    $("file-preview")?.classList.add("hidden");
  }

  // --- Source 1: Local Computer Files ---
  async function ingestLocalFileList(fileList) {
    const files = Array.from(fileList || []).slice(0, 24);
    if (!files.length) return;

    let addedCount = 0;
    for (const file of files) {
      const relPath = file.webkitRelativePath || file.name;
      const id = `local:${relPath}:${file.size}`;
      const mime = file.type || "text/plain";
      let content = "";
      let binary = false;

      try {
        const slice = file.slice(0, 512_000);
        const buf = await slice.arrayBuffer();
        const bytes = new Uint8Array(buf);
        const checkLen = Math.min(bytes.length, 4096);
        for (let i = 0; i < checkLen; i++) {
          if (bytes[i] === 0) {
            binary = true;
            break;
          }
        }
        if (!binary) {
          content = new TextDecoder("utf-8", { fatal: false }).decode(bytes).slice(0, 16_000);
        }
      } catch {
        binary = true;
      }

      state.localFiles.set(id, {
        id,
        name: file.name,
        relativePath: relPath,
        size: file.size,
        mimeType: mime,
        content,
        binary,
        selected: true,
      });
      addedCount += 1;

      if (window.triggerVisualEvent) {
        window.triggerVisualEvent({
          type: "read",
          filePath: `local/${relPath}`,
          charCount: 0,
          source: "local-computer",
        });
      }
    }

    renderLocalFiles();
    renderContextChips();
    if (addedCount > 0) {
      const first = Array.from(state.localFiles.values()).slice(-1)[0];
      if (first) showFilePreview(`電腦本機 · ${first.relativePath}`, first.content, first.binary);
      showToast(`已從電腦讀取 ${addedCount} 個檔案。`);
    }
  }

  function renderLocalFiles() {
    const list = $("local-file-list");
    if (!list) return;
    const items = Array.from(state.localFiles.values());
    if (!items.length) {
      list.innerHTML = `<div class="empty-list">尚未載入電腦檔案，點擊上方按鈕或拖曳檔案至此。</div>`;
      return;
    }
    list.innerHTML = items
      .map(
        (item) => `
        <div class="file-row${item.selected ? " selected" : ""}" data-local-row="${escapeHtml(item.id)}">
          <input type="checkbox" ${item.selected ? "checked" : ""} aria-label="選取 ${escapeHtml(item.name)}">
          <div class="file-row-main">
            <span class="file-row-name">${escapeHtml(item.relativePath)}</span>
            <span class="file-row-sub">${escapeHtml(formatBytes(item.size))} · ${item.binary ? "二進位" : "文字已讀取"}</span>
          </div>
          <button type="button" class="file-row-action" data-preview-local="${escapeHtml(item.id)}">預覽</button>
        </div>
      `
      )
      .join("");
  }

  // --- Source 2: Google Drive (OAuth Bearer Token strictly in memory) ---
  function initGoogleDriveAuth() {
    const bind = () => {
      if (!window.GoogleDriveAuth) return false;
      window.GoogleDriveAuth.subscribe((authState) => {
        state.drive.ready = Boolean(authState.ready);
        state.drive.signedIn = Boolean(authState.signedIn);
        state.drive.user = authState.user || null;
        renderDrivePanel();
        if (state.drive.signedIn && state.fileTab === "drive" && !state.drive.items.length && !state.drive.loading) {
          loadDriveFiles().catch(() => {});
        }
      });
      return true;
    };
    if (!bind()) {
      setTimeout(bind, 350);
    }
  }

  function renderDrivePanel() {
    const signedOutEl = $("drive-signed-out");
    const signedInEl = $("drive-signed-in");
    if (!signedOutEl || !signedInEl) return;

    signedOutEl.classList.toggle("hidden", state.drive.signedIn);
    signedInEl.classList.toggle("hidden", !state.drive.signedIn);

    if (state.drive.signedIn && state.drive.user) {
      if ($("drive-user-name")) $("drive-user-name").textContent = state.drive.user.displayName || "Google 帳號";
      if ($("drive-user-email")) $("drive-user-email").textContent = state.drive.user.email || "";
    }
    if ($("drive-back-btn")) {
      $("drive-back-btn").disabled = state.drive.folderStack.length === 0 && !state.drive.searchQuery;
    }

    const list = $("drive-file-list");
    if (!list || !state.drive.signedIn) return;

    if (state.drive.loading) {
      list.innerHTML = `<div class="empty-list">正在讀取 Google 雲端硬碟…</div>`;
      return;
    }
    if (!state.drive.items.length) {
      list.innerHTML = `<div class="empty-list">此位置沒有符合的雲端檔案。</div>`;
      return;
    }

    list.innerHTML = state.drive.items
      .map((file) => {
        const isFolder = file.mimeType === "application/vnd.google-apps.folder";
        const isAttached = state.drive.attached.has(file.id);
        const typeLabel = isFolder
          ? "資料夾"
          : file.mimeType?.includes("document")
            ? "Google 文件"
            : file.mimeType?.includes("spreadsheet")
              ? "Google 試算表"
              : file.mimeType?.includes("presentation")
                ? "Google 簡報"
                : formatBytes(file.size || 0);
        return `
          <div class="file-row${isAttached ? " selected" : ""}" data-drive-item="${escapeHtml(file.id)}" data-drive-folder="${isFolder ? "1" : "0"}">
            <span>${isFolder ? "📁" : isAttached ? "✓" : "📄"}</span>
            <div class="file-row-main">
              <span class="file-row-name">${escapeHtml(file.name)}</span>
              <span class="file-row-sub">${escapeHtml(typeLabel)}</span>
            </div>
            <button type="button" class="file-row-action" data-drive-action="${escapeHtml(file.id)}">
              ${isFolder ? "開啟" : isAttached ? "已選" : "讀取"}
            </button>
          </div>
        `;
      })
      .join("");
  }

  async function loadDriveFiles() {
    const token = window.GoogleDriveAuth?.getAccessToken?.();
    if (!token) {
      state.drive.signedIn = false;
      renderDrivePanel();
      return;
    }
    state.drive.loading = true;
    renderDrivePanel();
    try {
      const params = new URLSearchParams();
      if (state.drive.searchQuery) params.set("q", state.drive.searchQuery);
      else if (state.drive.currentFolderId) params.set("folder_id", state.drive.currentFolderId);

      const data = await api(`/api/drive/files?${params.toString()}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      state.drive.items = Array.isArray(data.files) ? data.files : [];
    } catch (err) {
      if (err.status === 401) {
        window.GoogleDriveAuth?.clearToken?.();
        showToast("Google 登入憑證已過期，請重新登入。", true);
      } else {
        showToast(err.message || "讀取 Google 雲端硬碟失敗。", true);
      }
    } finally {
      state.drive.loading = false;
      renderDrivePanel();
    }
  }

  async function handleDriveFileSelect(fileId) {
    const item = state.drive.items.find((f) => f.id === fileId);
    if (!item) return;

    if (item.mimeType === "application/vnd.google-apps.folder") {
      state.drive.folderStack.push(state.drive.currentFolderId);
      state.drive.currentFolderId = item.id;
      state.drive.searchQuery = "";
      if ($("drive-search-input")) $("drive-search-input").value = "";
      await loadDriveFiles();
      return;
    }

    if (state.drive.attached.has(fileId)) {
      state.drive.attached.delete(fileId);
      renderDrivePanel();
      renderContextChips();
      return;
    }

    const token = window.GoogleDriveAuth?.getAccessToken?.();
    if (!token) {
      showToast("請先登入 Google 雲端硬碟。", true);
      return;
    }

    try {
      showToast(`正在讀取雲端檔案：${item.name}…`);
      const data = await api(`/api/drive/files/${encodeURIComponent(fileId)}/content`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      state.drive.attached.set(fileId, {
        id: data.id,
        name: data.name,
        mimeType: data.mimeType,
        size: data.size,
        content: data.content || "",
        binary: Boolean(data.binary),
        webViewLink: data.webViewLink || "",
      });
      showFilePreview(`Google Drive · ${data.name}`, data.content, Boolean(data.binary));
      renderDrivePanel();
      renderContextChips();
    } catch (err) {
      if (err.status === 401) {
        window.GoogleDriveAuth?.clearToken?.();
      }
      showToast(err.message || "讀取雲端檔案內容失敗。", true);
    }
  }

  // --- Source 3: Workspace Project Files ---
  async function loadWorkspaceFiles(targetPath) {
    const params = new URLSearchParams();
    if (state.currentProjectId) params.set("project_id", state.currentProjectId);
    if (targetPath) params.set("path", targetPath);

    const data = await api(`/api/files?${params.toString()}`);
    state.workspacePath = data.path || "";
    state.workspaceParent = data.parent || null;
    state.workspaceEntries = Array.isArray(data.entries) ? data.entries : [];

    if ($("file-path")) $("file-path").textContent = state.workspacePath;
    if ($("file-up")) $("file-up").disabled = !state.workspaceParent;
    renderWorkspaceFiles();
  }

  function renderWorkspaceFiles() {
    const list = $("file-list");
    if (!list) return;
    if (!state.workspaceEntries.length) {
      list.innerHTML = `<div class="empty-list">此資料夾為空。</div>`;
      return;
    }
    list.innerHTML = state.workspaceEntries
      .map((entry) => {
        const selected = state.selectedWorkspaceFiles.has(entry.path);
        return `
          <div class="file-row${selected ? " selected" : ""}" data-ws-path="${escapeHtml(entry.path)}" data-ws-dir="${entry.is_dir ? "1" : "0"}">
            <span>${entry.is_dir ? "📁" : selected ? "✓" : "📄"}</span>
            <div class="file-row-main">
              <span class="file-row-name">${escapeHtml(entry.name)}</span>
              <span class="file-row-sub">${entry.is_dir ? "資料夾" : formatBytes(entry.size)}</span>
            </div>
            <button type="button" class="file-row-action" data-ws-preview="${escapeHtml(entry.path)}">
              ${entry.is_dir ? "進入" : "預覽"}
            </button>
          </div>
        `;
      })
      .join("");
  }

  async function previewWorkspaceFile(filePath) {
    try {
      const data = await api(
        `/api/file?project_id=${encodeURIComponent(state.currentProjectId || "")}&path=${encodeURIComponent(filePath)}`
      );
      const name = String(filePath).split(/[\\/]/).pop() || filePath;
      showFilePreview(`專案檔案 · ${name}`, data.content, Boolean(data.binary));
    } catch (err) {
      showToast(err.message || "無法預覽檔案。", true);
    }
  }

  // ==================== EVENT BINDINGS ====================
  function bindEvents() {
    // View navigation
    document.querySelectorAll("[data-view]").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.dataset.view));
    });

    $("topbar-usage-btn")?.addEventListener("click", () => switchView("models"));
    $("mobile-menu")?.addEventListener("click", openMobileSidebar);
    $("mobile-sidebar-close")?.addEventListener("click", closeMobileSidebar);
    $("mobile-sidebar-backdrop")?.addEventListener("click", closeMobileSidebar);
    $("new-chat")?.addEventListener("click", () => {
      createNewConversation().catch((err) => showToast(err.message, true));
    });

    // Conversation list click & delete
    $("conversation-list")?.addEventListener("click", (e) => {
      const delBtn = e.target.closest("[data-delete-conv]");
      if (delBtn) {
        e.stopPropagation();
        const id = delBtn.dataset.deleteConv;
        if (!window.confirm("確定刪除這段對話及其任務紀錄？此操作無法復原。")) return;
        api(`/api/conversations/${encodeURIComponent(id)}`, { method: "DELETE" })
          .then(async () => {
            state.conversations = state.conversations.filter((c) => c.id !== id);
            if (!state.conversations.length) {
              await createNewConversation();
            } else if (state.currentConversationId === id) {
              await loadConversation(state.conversations[0].id);
            } else {
              renderConversations();
            }
          })
          .catch((err) => showToast(err.message, true));
        return;
      }
      const item = e.target.closest("[data-conv-id]");
      if (item) {
        switchView("chat");
        loadConversation(item.dataset.convId).catch((err) => showToast(err.message, true));
      }
    });

    // Starter cards
    $("empty-state")?.addEventListener("click", (e) => {
      const btn = e.target.closest(".starter");
      if (!btn) return;
      if (btn.dataset.action === "open-local") {
        openFileDrawer("local");
        return;
      }
      if (btn.dataset.prompt) {
        sendPrompt(btn.dataset.prompt);
      }
    });

    // Messages inline created-skill actions
    $("messages")?.addEventListener("click", async (e) => {
      const cancel = e.target.closest("[data-cancel-task]");
      if (cancel) {
        const conversationId = state.currentConversationId;
        cancel.disabled = true;
        try {
          await api(`/api/tasks/${encodeURIComponent(cancel.dataset.cancelTask)}/cancel`, { method: "POST" });
          if (state.currentConversationId === conversationId) await loadConversation(conversationId);
        } catch (error) {
          showToast(error.message || "無法停止任務。", true);
        } finally {
          cancel.disabled = false;
        }
        return;
      }
      const editBtn = e.target.closest("[data-edit-created-skill]");
      if (editBtn) {
        const slug = editBtn.dataset.editCreatedSkill;
        state.activeSkillSlug = slug;
        const editor = $("skill-editor-content");
        if (editor) delete editor.dataset.loadedSlug;
        switchView("skills");
        return;
      }
      const mountBtn = e.target.closest("[data-mount-created-skill]");
      if (mountBtn) {
        const slug = mountBtn.dataset.mountCreatedSkill;
        toggleSkillMounted(slug);
        renderMessages();
        showToast(state.mountedSkillSlugs.has(slug) ? "已掛載 Skill 到目前對話。" : "已取消掛載 Skill。");
      }
    });

    $("execution-mode")?.addEventListener("change", (event) => {
      state.ollamaModel = event.target.value;
      $("execution-mode-label").textContent = state.ollamaModel ? "Ollama 本機推論" : "本機示範";
      $("execution-mode-note").textContent = state.ollamaModel
        ? "只送出此對話的文字到本機 Ollama，不傳附件。"
        : "不呼叫外部 AI，點數不代表真實 API 用量。";
    });
    $("connect-ollama")?.addEventListener("click", async (event) => {
      const button = event.currentTarget;
      const picker = $("execution-mode");
      button.disabled = true;
      try {
        const data = await api("/api/ollama/models");
        picker.replaceChildren(new Option("本機示範", ""));
        for (const name of data.models ?? []) picker.add(new Option(name, name));
        picker.value = data.models?.includes(state.ollamaModel) ? state.ollamaModel : "";
        picker.dispatchEvent(new Event("change"));
        picker.classList.toggle("hidden", !data.models?.length);
        button.textContent = "重新整理 Ollama";
        showToast(data.models?.length ? "已連線，請選擇本機模型。" : "Ollama 已連線，但還沒有安裝模型。");
      } catch (error) {
        picker.value = "";
        picker.dispatchEvent(new Event("change"));
        picker.classList.add("hidden");
        showToast(error.message || "無法連線本機 Ollama。", true);
      } finally {
        button.disabled = false;
      }
    });

    // Composer input & send
    const promptInput = $("prompt-input");
    promptInput?.addEventListener("input", () => autoResizeTextarea(promptInput));
    promptInput?.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        sendPrompt();
      }
    });
    $("send-message")?.addEventListener("click", () => sendPrompt());

    // Composer popovers (Model picker & Skill picker)
    $("provider-picker")?.addEventListener("click", (e) => {
      e.stopPropagation();
      const menu = $("provider-menu");
      const wasHidden = menu?.classList.contains("hidden");
      closePopovers();
      if (wasHidden && menu) {
        renderModelPopover();
        menu.classList.remove("hidden");
        $("provider-picker")?.setAttribute("aria-expanded", "true");
      }
    });

    $("provider-menu")?.addEventListener("click", (e) => {
      e.stopPropagation();
      if (e.target.closest("[data-open-models]")) {
        switchView("models");
        return;
      }
      const opt = e.target.closest("[data-select-model]");
      if (opt) {
        selectSingleModel(opt.dataset.selectModel);
      }
    });

    $("skill-picker-btn")?.addEventListener("click", (e) => {
      e.stopPropagation();
      const menu = $("skill-menu");
      const wasHidden = menu?.classList.contains("hidden");
      closePopovers();
      if (wasHidden && menu) {
        renderSkillCountsAndMenus();
        menu.classList.remove("hidden");
        $("skill-picker-btn")?.setAttribute("aria-expanded", "true");
      }
    });

    $("skill-menu")?.addEventListener("click", (e) => {
      e.stopPropagation();
      if (e.target.closest("[data-open-skills]")) {
        switchView("skills");
        return;
      }
      const opt = e.target.closest("[data-toggle-skill]");
      if (opt) {
        toggleSkillMounted(opt.dataset.toggleSkill);
      }
    });

    document.addEventListener("click", () => closePopovers());

    // Context chips removal
    $("context-chips")?.addEventListener("click", (e) => {
      const rmSkill = e.target.closest("[data-remove-skill]");
      if (rmSkill) {
        state.mountedSkillSlugs.delete(rmSkill.dataset.removeSkill);
        renderSkillCountsAndMenus();
        renderSkillStudio();
        renderContextChips();
        return;
      }
      const rmLocal = e.target.closest("[data-remove-local]");
      if (rmLocal) {
        const entry = state.localFiles.get(rmLocal.dataset.removeLocal);
        if (entry) entry.selected = false;
        renderLocalFiles();
        renderContextChips();
        return;
      }
      const rmDrive = e.target.closest("[data-remove-drive]");
      if (rmDrive) {
        state.drive.attached.delete(rmDrive.dataset.removeDrive);
        renderDrivePanel();
        renderContextChips();
        return;
      }
      const rmWs = e.target.closest("[data-remove-workspace]");
      if (rmWs) {
        state.selectedWorkspaceFiles.delete(rmWs.dataset.removeWorkspace);
        renderWorkspaceFiles();
        renderContextChips();
      }
    });

    // Chat Auto-Popup Node Network controls
    $("chat-network-pill")?.addEventListener("click", () => openChatNetworkPopup());
    $("chat-net-close-btn")?.addEventListener("click", () => closeChatNetworkPopup());
    $("chat-net-expand-btn")?.addEventListener("click", () => switchView("network"));
    $("chat-net-test-btn")?.addEventListener("click", () => fireTestBurst());
    $("chat-net-auto-toggle")?.addEventListener("click", () => {
      state.network.autoPopup = !state.network.autoPopup;
      $("chat-net-auto-toggle")?.setAttribute("aria-pressed", state.network.autoPopup ? "true" : "false");
    });

    // Skill Studio
    $("skill-generate-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const input = $("skill-goal-input");
      const goal = String(input?.value || "").trim();
      if (!goal) return;
      const category = $("skill-category-select")?.value || "AUTO";
      const btn = $("skill-generate-btn");
      if (btn) btn.disabled = true;
      try {
        const primary = getPrimaryModel();
        const data = await api("/api/skills/generate", {
          method: "POST",
          body: JSON.stringify({
            project_id: state.currentProjectId,
            goal,
            category,
            model_label: primary?.label || "Gemini 4 Neon",
          }),
        });
        state.skills = data.skills || state.skills;
        state.activeSkillSlug = data.skill?.slug || state.activeSkillSlug;
        state.pendingDeleteSkillSlug = null;
        if (input) input.value = "";
        const editor = $("skill-editor-content");
        if (editor) delete editor.dataset.loadedSlug;
        renderSkillStudio();
        refreshProjectGraph().catch(() => {});
        showToast(`已用本機範本建立 Skill：${data.skill?.name || ""}`);
      } catch (err) {
        showToast(err.message || "建立 Skill 失敗。", true);
      } finally {
        if (btn) btn.disabled = false;
      }
    });

    $("skill-cards")?.addEventListener("click", (e) => {
      const card = e.target.closest("[data-select-skill]");
      if (!card) return;
      state.activeSkillSlug = card.dataset.selectSkill;
      state.pendingDeleteSkillSlug = null;
      const editor = $("skill-editor-content");
      if (editor) delete editor.dataset.loadedSlug;
      renderSkillStudio();
    });

    $("skill-mount-btn")?.addEventListener("click", () => {
      if (!state.activeSkillSlug) return;
      toggleSkillMounted(state.activeSkillSlug);
      showToast(state.mountedSkillSlugs.has(state.activeSkillSlug) ? "已掛載到對話。" : "已取消掛載。");
    });

    $("skill-save-btn")?.addEventListener("click", async () => {
      if (!state.activeSkillSlug) return;
      const content = $("skill-editor-content")?.value || "";
      try {
        const data = await api(`/api/skills/${encodeURIComponent(state.activeSkillSlug)}`, {
          method: "PUT",
          body: JSON.stringify({ project_id: state.currentProjectId, content }),
        });
        state.skills = data.skills || state.skills;
        const editor = $("skill-editor-content");
        if (editor) delete editor.dataset.loadedSlug;
        renderSkillStudio();
        showToast("已儲存 SKILL.md。");
      } catch (err) {
        showToast(err.message || "儲存失敗。", true);
      }
    });

    $("skill-delete-btn")?.addEventListener("click", async () => {
      if (!state.activeSkillSlug) return;
      if (state.pendingDeleteSkillSlug !== state.activeSkillSlug) {
        state.pendingDeleteSkillSlug = state.activeSkillSlug;
        renderSkillStudio();
        return;
      }
      const slug = state.activeSkillSlug;
      try {
        const data = await api(
          `/api/skills/${encodeURIComponent(slug)}?project_id=${encodeURIComponent(state.currentProjectId || "")}`,
          { method: "DELETE" }
        );
        state.mountedSkillSlugs.delete(slug);
        state.skills = data.skills || [];
        state.activeSkillSlug = state.skills[0]?.slug || null;
        state.pendingDeleteSkillSlug = null;
        const editor = $("skill-editor-content");
        if (editor) delete editor.dataset.loadedSlug;
        renderSkillStudio();
        renderContextChips();
        refreshProjectGraph().catch(() => {});
        showToast("已刪除 Skill。");
      } catch (err) {
        showToast(err.message || "刪除失敗。", true);
      }
    });

    // Models & Usage view
    $("family-filter")?.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-family-filter]");
      if (!btn) return;
      state.selectedFamily = btn.dataset.familyFilter;
      renderModelsView();
    });

    $("model-grid")?.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-pick-model-card]");
      if (!btn) return;
      selectSingleModel(btn.dataset.pickModelCard);
      showToast("已切換使用模型。");
    });

    $("toggle-manual-register")?.addEventListener("click", () => {
      $("register-model-form")?.classList.toggle("hidden");
    });

    $("register-model-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const id = $("new-model-id")?.value.trim();
      const label = $("new-model-label")?.value.trim();
      const family = $("new-model-family")?.value;
      if (!id) return;
      try {
        const data = await api("/api/models/register", {
          method: "POST",
          body: JSON.stringify({ id, label: label || id, family: family === "AUTO" ? undefined : family }),
        });
        state.models = data.models || state.models;
        state.vendorGroups = data.vendor_groups || state.vendorGroups;
        state.selectedModelIds = [id];
        if ($("new-model-id")) $("new-model-id").value = "";
        if ($("new-model-label")) $("new-model-label").value = "";
        $("register-model-form")?.classList.add("hidden");
        renderModelPickerButton();
        renderModelsView();
        showToast(`已加入並切換至 ${label || id}。`);
      } catch (err) {
        showToast(err.message || "加入模型失敗。", true);
      }
    });

    $("sync-new-models-btn")?.addEventListener("click", async () => {
      const btn = $("sync-new-models-btn");
      if (btn) btn.disabled = true;
      try {
        const data = await api("/api/models/sync", { method: "POST" });
        state.models = data.models || state.models;
        state.vendorGroups = data.vendor_groups || state.vendorGroups;
        state.modelTracker = data.tracker || state.modelTracker;
        renderModelsView();
        const added = Array.isArray(data.added) ? data.added.length : 0;
        showToast(added > 0 ? `已跟進 ${added} 款近 30 天新模型！` : "目前已同步至最新 30 天模型清單。");
      } catch (err) {
        showToast(err.message || "同步最新模型失敗。", true);
      } finally {
        if (btn) btn.disabled = false;
      }
    });

    $("reset-usage-btn")?.addEventListener("click", async () => {
      try {
        state.usage = await api("/api/usage/reset", { method: "POST" });
        renderUsage();
        showToast("已重設模擬用量額度。");
      } catch (err) {
        showToast(err.message || "重設失敗。", true);
      }
    });

    // Full Network View Controls
    $("network-demo-toggle")?.addEventListener("click", toggleDemoLoop);
    $("test-event-read")?.addEventListener("click", () => {
      window.triggerVisualEvent({ type: "read", filePath: pickRandomGraphFile(), charCount: 0, source: "manual-test" });
    });
    $("test-event-add")?.addEventListener("click", () => {
      window.triggerVisualEvent({ type: "add", filePath: pickRandomGraphFile(), charCount: 300, source: "manual-test" });
    });
    $("test-event-delete")?.addEventListener("click", () => {
      window.triggerVisualEvent({ type: "delete", filePath: pickRandomGraphFile(), charCount: 200, source: "manual-test" });
    });
    $("test-event-burst")?.addEventListener("click", fireTestBurst);
    $("network-refresh-graph")?.addEventListener("click", () => {
      refreshProjectGraph().then(() => showToast("已重新掃描專案節點。"));
    });
    $("network-clear-feed")?.addEventListener("click", () => {
      state.network.feed = [];
      state.network.stats = { read: 0, add: 0, delete: 0, beams: 0 };
      if ($("net-stat-read")) $("net-stat-read").textContent = "0";
      if ($("net-stat-add")) $("net-stat-add").textContent = "0";
      if ($("net-stat-delete")) $("net-stat-delete").textContent = "0";
      if ($("net-stat-beams")) $("net-stat-beams").textContent = "0";
      if ($("chat-net-cnt-read")) $("chat-net-cnt-read").textContent = "0";
      if ($("chat-net-cnt-add")) $("chat-net-cnt-add").textContent = "0";
      if ($("chat-net-cnt-delete")) $("chat-net-cnt-delete").textContent = "0";
      if ($("network-event-feed")) {
        $("network-event-feed").innerHTML = `<div class="network-feed-empty">已清除事件記錄。</div>`;
      }
    });

    // Unified 3-Source File Drawer
    $("open-files")?.addEventListener("click", () => openFileDrawer());
    $("attach-file")?.addEventListener("click", () => openFileDrawer());
    $("close-files")?.addEventListener("click", closeFileDrawer);
    $("drawer-backdrop")?.addEventListener("click", closeFileDrawer);
    $("use-selected-files")?.addEventListener("click", () => {
      closeFileDrawer();
      renderContextChips();
    });
    $("close-preview")?.addEventListener("click", hideFilePreview);

    document.querySelectorAll("[data-file-tab]").forEach((btn) => {
      btn.addEventListener("click", () => switchFileTab(btn.dataset.fileTab));
    });

    // Local computer picker & drag-and-drop
    $("pick-local-files-btn")?.addEventListener("click", () => $("local-file-input")?.click());
    $("pick-local-folder-btn")?.addEventListener("click", () => $("local-folder-input")?.click());
    $("local-file-input")?.addEventListener("change", (e) => {
      ingestLocalFileList(e.target.files);
      e.target.value = "";
    });
    $("local-folder-input")?.addEventListener("change", (e) => {
      ingestLocalFileList(e.target.files);
      e.target.value = "";
    });

    const dropzone = $("local-dropzone");
    dropzone?.addEventListener("dragover", (e) => {
      e.preventDefault();
      dropzone.classList.add("drag-over");
    });
    dropzone?.addEventListener("dragleave", () => dropzone.classList.remove("drag-over"));
    dropzone?.addEventListener("drop", (e) => {
      e.preventDefault();
      dropzone.classList.remove("drag-over");
      if (e.dataTransfer?.files?.length) {
        ingestLocalFileList(e.dataTransfer.files);
      }
    });

    $("local-file-list")?.addEventListener("click", (e) => {
      const prevBtn = e.target.closest("[data-preview-local]");
      if (prevBtn) {
        e.stopPropagation();
        const item = state.localFiles.get(prevBtn.dataset.previewLocal);
        if (item) showFilePreview(`電腦本機 · ${item.relativePath}`, item.content, item.binary);
        return;
      }
      const row = e.target.closest("[data-local-row]");
      if (row) {
        const item = state.localFiles.get(row.dataset.localRow);
        if (item) {
          item.selected = !item.selected;
          renderLocalFiles();
          renderContextChips();
        }
      }
    });

    // Google Drive actions
    $("google-drive-signin-btn")?.addEventListener("click", async () => {
      if (!window.GoogleDriveAuth) {
        showToast("Google Drive 驗證模組載入中，請稍候再試。", true);
        return;
      }
      try {
        await window.GoogleDriveAuth.signIn();
        showToast("已連接 Google 雲端硬碟。");
        await loadDriveFiles();
      } catch (err) {
        const msg = err?.code === "auth/popup-closed-by-user"
          ? "已取消 Google 登入視窗。"
          : err?.message || "無法連接 Google 雲端硬碟。";
        showToast(msg, true);
      }
    });

    $("google-drive-signout-btn")?.addEventListener("click", async () => {
      await window.GoogleDriveAuth?.logout?.();
      state.drive.items = [];
      state.drive.folderStack = [];
      state.drive.currentFolderId = null;
      state.drive.searchQuery = "";
      renderDrivePanel();
      showToast("已登出 Google 雲端硬碟。");
    });

    $("drive-search-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      state.drive.searchQuery = $("drive-search-input")?.value.trim() || "";
      loadDriveFiles();
    });

    $("drive-back-btn")?.addEventListener("click", () => {
      if (state.drive.searchQuery) {
        state.drive.searchQuery = "";
        if ($("drive-search-input")) $("drive-search-input").value = "";
      } else if (state.drive.folderStack.length > 0) {
        state.drive.currentFolderId = state.drive.folderStack.pop() || null;
      }
      loadDriveFiles();
    });

    $("drive-file-list")?.addEventListener("click", (e) => {
      const row = e.target.closest("[data-drive-item]");
      if (!row) return;
      handleDriveFileSelect(row.dataset.driveItem);
    });

    // Workspace files actions
    $("file-up")?.addEventListener("click", () => {
      if (state.workspaceParent) loadWorkspaceFiles(state.workspaceParent);
    });
    $("file-refresh")?.addEventListener("click", () => loadWorkspaceFiles(state.workspacePath));

    $("file-list")?.addEventListener("click", (e) => {
      const prevBtn = e.target.closest("[data-ws-preview]");
      const row = e.target.closest("[data-ws-path]");
      if (!row) return;
      const filePath = row.dataset.wsPath;
      const isDir = row.dataset.wsDir === "1";

      if (isDir) {
        loadWorkspaceFiles(filePath);
        return;
      }
      if (prevBtn) {
        e.stopPropagation();
        previewWorkspaceFile(filePath);
        return;
      }
      if (state.selectedWorkspaceFiles.has(filePath)) {
        state.selectedWorkspaceFiles.delete(filePath);
      } else {
        state.selectedWorkspaceFiles.add(filePath);
      }
      renderWorkspaceFiles();
      renderContextChips();
    });
  }

  // ==================== BOOTSTRAP ====================
  async function bootstrap() {
    bindEvents();
    initVisualNetwork();
    initGoogleDriveAuth();

    try {
      const data = await api("/api/bootstrap");
      state.projects = data.projects || [];
      state.currentProjectId = state.projects[0]?.id || null;
      state.conversations = data.conversations || [];
      state.models = data.models || [];
      state.vendorGroups = data.vendor_groups || [];
      state.vendorCatalog = data.vendor_catalog || {};
      state.modelTracker = data.model_tracker || null;
      state.usage = data.usage || null;
      state.skills = data.skills || [];
      state.skillCategories = data.skill_categories || {};

      if (state.models.length) {
        const preferred =
          state.models.find((m) => m.id === "local/workspace-demo") ||
          state.models[0];
        state.selectedModelIds = [preferred.id];
      }

      renderUsage();
      renderModelPickerButton();
      renderSkillCountsAndMenus();
      renderConversations();
      renderContextChips();
      await refreshProjectGraph();

      if (state.conversations.length > 0) {
        await loadConversation(state.conversations[0].id);
      }
    } catch (err) {
      showToast(err.message || "初始化資料失敗。", true);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bootstrap);
  } else {
    bootstrap();
  }
})();
