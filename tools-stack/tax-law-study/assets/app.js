(function () {
  "use strict";

  const STORAGE_KEY = "tax_law_workbench_state_v2";
  const LEGACY_STORAGE_KEY = "tax_law_workbench_state_v1";

  const DEFAULT_STATE = {
    activeTab: "theory", // "theory" | "practice" | "graph"
    activeTheoryId: "t1-01",
    activePracticeId: "p3-01",
    completedModules: {},
    notes: {},
    selfTestAnswers: {},
    stepChecks: {},
    verifiedRefs: {},
    highlights: {}, // { [moduleId]: [{ id, blockId, start, end, text, color, createdAt }] }
    guideState: { collapsed: false, dismissed: false },
    filter: "all",
    searchQuery: ""
  };

  let appData = window.TAX_WORKBENCH_DATA || null;
  let state = loadState();
  let revealAnswerMap = {};
  let pendingSelection = null; // { moduleId, blockId, start, end, text }
  let activeEditHighlightId = null;

  const els = {
    siteTitle: document.getElementById("siteTitle"),
    siteSubtitle: document.getElementById("siteSubtitle"),
    lastUpdatedBadge: document.getElementById("lastUpdatedBadge"),
    overallProgressText: document.getElementById("overallProgressText"),
    overallProgressBar: document.getElementById("overallProgressBar"),
    workspaceShell: document.getElementById("workspaceShell"),
    sidebar: document.getElementById("sidebar"),
    sidebarBackdrop: document.getElementById("sidebarBackdrop"),
    mobileMenuBtn: document.getElementById("mobileMenuBtn"),
    moduleNav: document.getElementById("moduleNav"),
    tocSidebarBox: document.getElementById("tocSidebarBox"),
    tocSidebarList: document.getElementById("tocSidebarList"),
    moduleDetail: document.getElementById("moduleDetail"),
    knowledgeGraphView: document.getElementById("knowledgeGraphView"),
    searchInput: document.getElementById("searchInput"),
    filterPills: document.getElementById("filterPills"),
    onboardingCard: document.getElementById("onboardingCard"),
    onboardingBody: document.getElementById("onboardingBody"),
    toggleGuideBtn: document.getElementById("toggleGuideBtn"),
    dismissGuideBtn: document.getElementById("dismissGuideBtn"),
    showGuideBtn: document.getElementById("showGuideBtn"),
    exportProgressBtn: document.getElementById("exportProgressBtn"),
    importProgressInput: document.getElementById("importProgressInput"),
    highlightToolbar: document.getElementById("highlightToolbar"),
    highlightEditPopover: document.getElementById("highlightEditPopover"),
    removeHighlightBtn: document.getElementById("removeHighlightBtn"),
    toast: document.getElementById("toast")
  };

  function escapeHtml(str) {
    if (str === null || str === undefined) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function clone(obj) {
    return JSON.parse(JSON.stringify(obj));
  }

  function loadState() {
    try {
      let raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) {
        const legacy = localStorage.getItem(LEGACY_STORAGE_KEY);
        if (legacy) {
          const legParsed = JSON.parse(legacy);
          return {
            ...clone(DEFAULT_STATE),
            notes: legParsed.notes || {},
            selfTestAnswers: legParsed.selfTestAnswers || {},
            verifiedRefs: legParsed.verifiedRefs || {},
            guideState: { ...DEFAULT_STATE.guideState, ...(legParsed.guideState || {}) }
          };
        }
        return clone(DEFAULT_STATE);
      }
      const parsed = JSON.parse(raw);
      return {
        ...clone(DEFAULT_STATE),
        ...parsed,
        highlights: parsed.highlights || {},
        guideState: { ...DEFAULT_STATE.guideState, ...(parsed.guideState || {}) }
      };
    } catch (e) {
      return clone(DEFAULT_STATE);
    }
  }

  function saveState() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    } catch (e) {
      showToast("本地存储空间不足，建议先导出 JSON 备份。");
    }
  }

  let toastTimer = null;
  function showToast(msg) {
    els.toast.textContent = msg;
    els.toast.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      els.toast.classList.add("hidden");
    }, 2600);
  }

  function formatDateLabel(isoStr) {
    if (!isoStr) return "未记录";
    const d = new Date(isoStr);
    if (Number.isNaN(d.getTime())) return isoStr;
    const yyyy = d.getFullYear();
    const mm = String(d.getMonth() + 1).padStart(2, "0");
    const dd = String(d.getDate()).padStart(2, "0");
    const hh = String(d.getHours()).padStart(2, "0");
    const mi = String(d.getMinutes()).padStart(2, "0");
    return `${yyyy}-${mm}-${dd} ${hh}:${mi}`;
  }

  function getOrderedModules(trackFilter) {
    if (!appData || !Array.isArray(appData.modules)) return [];
    const stageOrderMap = {};
    (appData.stages || []).forEach((s) => {
      stageOrderMap[s.id] = s.order || 99;
    });
    return [...appData.modules]
      .filter((m) => !trackFilter || m.track === trackFilter)
      .sort((a, b) => {
        const sa = stageOrderMap[a.stage_id] ?? 99;
        const sb = stageOrderMap[b.stage_id] ?? 99;
        if (sa !== sb) return sa - sb;
        if ((a.order || 0) !== (b.order || 0)) return (a.order || 0) - (b.order || 0);
        return (a.week || 0) - (b.week || 0);
      });
  }

  function getFilteredModules(modules) {
    const q = (state.searchQuery || "").trim().toLowerCase();
    return modules.filter((m) => {
      if (state.filter === "published" && m.status !== "published") return false;
      if (state.filter === "skeleton" && m.status !== "skeleton") return false;
      if (state.filter === "uncompleted" && state.completedModules[m.id]) return false;
      if (!q) return true;
      const haystack = JSON.stringify(m).toLowerCase();
      return haystack.includes(q);
    });
  }

  function getActiveModuleId() {
    return state.activeTab === "practice" ? state.activePracticeId : state.activeTheoryId;
  }

  function setActiveModuleId(mod) {
    if (!mod) return;
    if (mod.track === "practice") {
      state.activePracticeId = mod.id;
    } else {
      state.activeTheoryId = mod.id;
    }
  }

  function navigateToModule(moduleId) {
    const all = getOrderedModules();
    const target = all.find((m) => m.id === moduleId);
    if (!target) return;
    state.activeTab = target.track;
    setActiveModuleId(target);
    saveState();
    renderAll();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function renderTabs() {
    document.querySelectorAll(".primary-tab").forEach((btn) => {
      const t = btn.getAttribute("data-tab");
      const active = t === state.activeTab;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });

    const isGraph = state.activeTab === "graph";
    els.workspaceShell.classList.toggle("graph-mode", isGraph);
    els.sidebar.classList.toggle("hidden", isGraph);
    els.mobileMenuBtn.classList.toggle("hidden", isGraph);
    els.moduleDetail.classList.toggle("hidden", isGraph);
    els.knowledgeGraphView.classList.toggle("hidden", !isGraph);
  }

  function renderMetaAndProgress() {
    if (!appData) return;
    const meta = appData.meta || {};
    els.siteTitle.textContent = meta.title || "财税法实战学习工作台";
    els.siteSubtitle.textContent = meta.target_audience
      ? `${meta.target_audience} · ${meta.session_minutes || "20–30 分钟/次"}`
      : "每次 20–30 分钟实战学习体系";
    els.lastUpdatedBadge.textContent = `最近更新：${formatDateLabel(meta.last_updated)}`;

    const all = getOrderedModules();
    const total = all.length;
    const done = all.filter((m) => Boolean(state.completedModules[m.id])).length;
    const pct = total > 0 ? Math.round((done / total) * 100) : 0;
    els.overallProgressText.textContent = `${done} / ${total} (${pct}%)`;
    els.overallProgressBar.style.width = `${pct}%`;
  }

  function renderGuideState() {
    const { collapsed, dismissed } = state.guideState;
    if (dismissed) {
      els.onboardingCard.classList.add("hidden");
      els.showGuideBtn.classList.remove("hidden");
    } else {
      els.onboardingCard.classList.remove("hidden");
      els.showGuideBtn.classList.add("hidden");
      els.onboardingBody.classList.toggle("hidden", collapsed);
      els.toggleGuideBtn.textContent = collapsed ? "展开" : "收起";
    }
  }

  function renderSidebar() {
    if (!appData || state.activeTab === "graph") return;
    const track = state.activeTab === "practice" ? "practice" : "theory";
    const trackModules = getOrderedModules(track);
    const filtered = getFilteredModules(trackModules);
    const stages = (appData.stages || [])
      .filter((s) => s.track === track)
      .sort((a, b) => (a.order || 0) - (b.order || 0));

    let activeId = getActiveModuleId();
    if (!trackModules.some((m) => m.id === activeId) && trackModules.length > 0) {
      activeId = trackModules[0].id;
      setActiveModuleId(trackModules[0]);
    }

    const parts = [];
    stages.forEach((stage) => {
      const stageMods = filtered.filter((m) => m.stage_id === stage.id);
      if (stageMods.length === 0) return;

      const totalStage = trackModules.filter((m) => m.stage_id === stage.id);
      const doneStage = totalStage.filter((m) => state.completedModules[m.id]).length;

      parts.push(`
        <div class="stage-group">
          <div class="stage-header">
            <span>${escapeHtml(stage.title)}</span>
            <span class="stage-count">${doneStage}/${totalStage.length}</span>
          </div>
      `);

      stageMods.forEach((m) => {
        const isCompleted = Boolean(state.completedModules[m.id]);
        const isActive = m.id === activeId;
        const statusClass = m.status === "published" ? "published" : "skeleton";
        const statusLabel = m.status === "published" ? (track === "theory" ? "完整讲义" : "完整实战") : "框架待更";
        const hlCount = (state.highlights[m.id] || []).length;

        parts.push(`
          <button
            type="button"
            class="nav-item ${isActive ? "active" : ""} ${isCompleted ? "completed" : ""}"
            data-module-id="${escapeHtml(m.id)}"
          >
            <span class="nav-status-dot" aria-hidden="true">${isCompleted ? "✓" : ""}</span>
            <div class="nav-item-body">
              <div class="nav-item-title">${escapeHtml(m.title)}</div>
              <div class="nav-item-meta">
                <span class="tag-mini ${statusClass}">${statusLabel}</span>
                <span>${escapeHtml(m.estimated_minutes || 25)}分钟</span>
                ${hlCount > 0 ? `<span class="tag-mini">标记 ${hlCount}</span>` : ""}
              </div>
            </div>
          </button>
        `);
      });

      parts.push(`</div>`);
    });

    els.moduleNav.innerHTML =
      parts.length > 0
        ? parts.join("")
        : `<div style="padding: 18px; text-align: center; color: var(--text-muted); font-size: 13px;">本专区下没有匹配模块，请调整筛选或搜索词。</div>`;

    els.moduleNav.querySelectorAll(".nav-item").forEach((btn) => {
      btn.addEventListener("click", () => {
        navigateToModule(btn.getAttribute("data-module-id"));
        closeMobileSidebar();
      });
    });
  }

  function buildTocItems(mod) {
    if (mod.track === "theory") {
      return [
        { id: "sec-def", label: "一、核心定义与法源" },
        { id: "sec-logic", label: "二、底层逻辑与原理推导" },
        { id: "sec-analogy", label: "三、民商法类比与对比表" },
        { id: "sec-numeric", label: "四、极简数字算例" },
        { id: "sec-pitfalls", label: "五、常见误区提示" },
        { id: "sec-bridge", label: "六、争议与非诉接口" },
        { id: "sec-selftest", label: "七、3分钟互动自测" },
        { id: "sec-refs", label: "八、权威来源与核验" },
        { id: "sec-notes", label: "九、高亮汇总与复述笔记" }
      ];
    }
    return [
      { id: "sec-base", label: "一、人话底座" },
      { id: "sec-dispute", label: "二、典型争议切片" },
      { id: "sec-nonlit", label: "三、非诉风控接口" },
      { id: "sec-selftest", label: "四、3分钟互动自测" },
      { id: "sec-refs", label: "五、权威来源与核验" },
      { id: "sec-notes", label: "六、高亮汇总与复述笔记" }
    ];
  }

  function renderToc(mod) {
    const items = buildTocItems(mod);
    els.tocSidebarBox.classList.remove("hidden");
    els.tocSidebarList.innerHTML = items
      .map((it) => `<li><a class="toc-link" href="#${escapeHtml(it.id)}">${escapeHtml(it.label)}</a></li>`)
      .join("");
    els.tocSidebarList.querySelectorAll(".toc-link").forEach((link) => {
      link.addEventListener("click", () => closeMobileSidebar());
    });
    return items;
  }

  function renderHeroAndSteps(mod, stage) {
    const isCompleted = Boolean(state.completedModules[mod.id]);
    const isSkeleton = mod.status === "skeleton";
    const vol = mod.policy_volatility || { level: "stable", label: "相对稳定区", note: "" };
    const stepCheckObj = state.stepChecks[mod.id] || {};
    const allModules = getOrderedModules();

    const prereqHtml =
      Array.isArray(mod.theory_prerequisites) && mod.theory_prerequisites.length > 0
        ? `<div class="cross-link-row" style="margin-bottom: 12px;">
            <span class="section-kicker">前置理论底座：</span>
            ${mod.theory_prerequisites
              .map((tid) => {
                const tm = allModules.find((x) => x.id === tid);
                return tm
                  ? `<button type="button" class="cross-link-btn" data-jump-mod="${escapeHtml(tm.id)}">📚 ${escapeHtml(tm.title)}</button>`
                  : "";
              })
              .join("")}
          </div>`
        : "";

    const stepsHtml = (mod.study_steps || [])
      .map((s) => {
        const checked = Boolean(stepCheckObj[String(s.step)]);
        return `
          <label class="study-step-card ${checked ? "checked" : ""}">
            <input type="checkbox" class="study-step-checkbox" data-step="${escapeHtml(s.step)}" ${checked ? "checked" : ""} />
            <div>
              <div class="study-step-top">
                <span>Step ${escapeHtml(s.step)} · ${escapeHtml(s.title)}</span>
                <span class="study-step-min">约 ${escapeHtml(s.minutes)} 分钟</span>
              </div>
              <p class="study-step-desc">${escapeHtml(s.detail)}</p>
            </div>
          </label>
        `;
      })
      .join("");

    return `
      <section class="module-hero">
        <div class="module-badges">
          <span class="badge badge-accent">${escapeHtml(stage ? stage.badge : mod.stage_id)}</span>
          <span class="badge badge-neutral">约 ${escapeHtml(mod.estimated_minutes || 25)} 分钟</span>
          ${
            isSkeleton
              ? `<span class="badge badge-neutral">框架大纲版（待后续周更展开）</span>`
              : `<span class="badge badge-emerald">${mod.track === "theory" ? "完整教材级讲义" : "完整实战示范"}</span>`
          }
          ${isCompleted ? `<span class="badge badge-emerald">已完成 ✓</span>` : ""}
        </div>

        <h2 class="module-title">${escapeHtml(mod.title)}</h2>
        <p class="module-subtitle">${escapeHtml(mod.subtitle)}</p>
        ${prereqHtml}

        <div class="volatility-banner ${vol.level === "high" ? "high" : "stable"}">
          <strong>${vol.level === "high" ? "⚠ 政策动态关注区" : "✓ 核心原理稳定区"}：</strong>
          <span>${escapeHtml(vol.note)}</span>
        </div>

        <div class="study-steps-box">
          <div class="study-steps-header">
            <span class="study-steps-title">本次学习节奏建议（支持勾选进度）</span>
            <span class="section-kicker">划选下方任意文字可用四色高亮笔做标记</span>
          </div>
          <div class="study-steps-grid">${stepsHtml}</div>
        </div>
      </section>
    `;
  }

  function renderReferencesHtml(mod) {
    const refs = mod.references || [];
    return refs
      .map((ref) => {
        const isVerifiedByUser = Boolean(state.verifiedRefs[ref.id]);
        const isAuthorVerified = ref.verification_status === "verified";
        const kwList = Array.isArray(ref.search_keywords) ? ref.search_keywords : [ref.search_keywords].filter(Boolean);
        const kwText = kwList.join(" ");

        let badgeHtml = `<span class="badge badge-amber">[待官方核验]</span>`;
        if (isVerifiedByUser) {
          badgeHtml = `<span class="badge badge-emerald">个人已核验 ✓</span>`;
        } else if (isAuthorVerified) {
          badgeHtml = `<span class="badge badge-accent">已核验法条原文 ✓</span>`;
        }

        return `
          <div class="ref-item ${isVerifiedByUser ? "verified" : ""}" data-ref-id="${escapeHtml(ref.id)}">
            <div class="ref-top">
              <label class="ref-check-label">
                <input type="checkbox" class="ref-verify-checkbox" data-ref-id="${escapeHtml(ref.id)}" ${isVerifiedByUser ? "checked" : ""} />
                <div>
                  <div class="ref-title">${escapeHtml(ref.title)}</div>
                  ${ref.citation ? `<p class="ref-citation">${escapeHtml(ref.citation)}</p>` : ""}
                </div>
              </label>
              <div>${badgeHtml}</div>
            </div>
            <div class="ref-meta">
              ${ref.hierarchy ? `<span class="badge badge-neutral">${escapeHtml(ref.hierarchy)}</span>` : ""}
              <span><strong>来源库：</strong>${escapeHtml(ref.source_lib || "官方政策库")}</span>
              <span><strong>检索词：</strong>${kwList.map((k) => `<span class="kw-chip">${escapeHtml(k)}</span>`).join(" ")}</span>
              <button type="button" class="btn btn-ghost btn-sm copy-kw-btn" data-keywords="${escapeHtml(kwText)}">复制检索词</button>
            </div>
            ${ref.verification_note ? `<p class="ref-note"><strong>核验要点：</strong>${escapeHtml(ref.verification_note)}</p>` : ""}
          </div>
        `;
      })
      .join("");
  }

  function renderHighlightsSummaryHtml(mod) {
    const list = state.highlights[mod.id] || [];
    if (list.length === 0) {
      return `
        <div class="highlights-summary-card">
          <div class="hl-summary-header">
            <span class="study-steps-title">本篇高亮标记汇总（0 条）</span>
            <span class="section-kicker">提示：用鼠标划选讲义正文中的任意句子，即可弹出 4 色荧光笔工具栏</span>
          </div>
        </div>
      `;
    }

    const colorNames = { yellow: "定义", green: "法条", blue: "算理", pink: "误区" };
    return `
      <div class="highlights-summary-card">
        <div class="hl-summary-header">
          <span class="study-steps-title">本篇高亮标记汇总（${list.length} 条）</span>
          <button type="button" id="clearModuleHlBtn" class="btn btn-ghost btn-sm">清空本篇高亮</button>
        </div>
        <div class="hl-summary-list">
          ${list
            .map(
              (h) => `
            <div class="hl-summary-item">
              <div class="hl-summary-quote" data-jump-hl="${escapeHtml(h.id)}" title="点击定位到正文标记处">
                <span class="hl-dot ${escapeHtml(h.color)}"></span>
                <strong>[${escapeHtml(colorNames[h.color] || "标记")}]</strong>
                <span>${escapeHtml(h.text)}</span>
              </div>
              <button type="button" class="btn btn-ghost btn-sm remove-hl-item-btn" data-hl-id="${escapeHtml(h.id)}">删除</button>
            </div>
          `
            )
            .join("")}
        </div>
      </div>
    `;
  }

  function renderSelfTestAndNotesHtml(mod, prevMod, nextMod) {
    const st = mod.self_test || {};
    const savedAnswer = state.selfTestAnswers[mod.id] || "";
    const savedNote = state.notes[mod.id] || "";
    const answerRevealed = Boolean(revealAnswerMap[mod.id]);
    const isCompleted = Boolean(state.completedModules[mod.id]);

    return `
      <section class="section-card" id="sec-selftest">
        <div class="section-header">
          <h3 class="section-title">${mod.track === "theory" ? "七" : "四"}、3 分钟互动自测（先写思路，再对照解析）</h3>
          <span class="section-kicker">${escapeHtml(st.question_type || "实战检验")}</span>
        </div>

        <div class="sub-block">
          <p class="prose hl-target" data-hl-block="st-q"><strong>${escapeHtml(st.question)}</strong></p>
        </div>

        <div class="sub-block">
          <label for="selfTestInput" class="sub-label">我的作答草稿（自动保存至本地）</label>
          <textarea id="selfTestInput" class="textarea-field" placeholder="试着用2–4句话写出核心法条依据、定性结论或审查建议…">${escapeHtml(savedAnswer)}</textarea>
          <div class="self-test-controls">
            <button id="toggleAnswerBtn" type="button" class="btn btn-primary btn-sm">
              ${answerRevealed ? "收起参考解析" : "展开参考解析与得分要点"}
            </button>
            <span id="selfTestSaveHint" class="save-hint"></span>
          </div>
        </div>

        <div id="answerPanel" class="answer-panel ${answerRevealed ? "" : "hidden"}">
          <h4>核心得分要点</h4>
          <ul class="clean-list">
            ${(st.key_points || []).map((kp, i) => `<li class="hl-target" data-hl-block="st-kp-${i}">${escapeHtml(kp)}</li>`).join("")}
          </ul>
          <h4 style="margin-top: 12px;">参考解析</h4>
          <p class="prose hl-target" data-hl-block="st-ans">${escapeHtml(st.reference_analysis)}</p>
        </div>
      </section>

      <section class="section-card" id="sec-refs">
        <div class="section-header">
          <h3 class="section-title">${mod.track === "theory" ? "八" : "五"}、权威来源与核验清单（仅限白名单权威库）</h3>
          <span class="section-kicker">核验后请勾选确认</span>
        </div>
        <div>${renderReferencesHtml(mod)}</div>
      </section>

      <section class="section-card" id="sec-notes">
        <div class="section-header">
          <h3 class="section-title">${mod.track === "theory" ? "九" : "六"}、高亮标记汇总与我的复述笔记</h3>
          <span id="noteSaveHint" class="save-hint">自动保存至当前浏览器</span>
        </div>

        ${renderHighlightsSummaryHtml(mod)}

        <div class="sub-block">
          <label for="moduleNoteInput" class="sub-label">我的复述笔记（用大白话写下 2 个原理 + 1 个办案抓手）</label>
          <textarea id="moduleNoteInput" class="textarea-field" placeholder="输入你对本讲的复述笔记或办案心得…">${escapeHtml(savedNote)}</textarea>
        </div>

        <div class="module-footer-bar">
          <button id="toggleCompleteBtn" type="button" class="btn ${isCompleted ? "btn-success" : "btn-primary"}">
            ${isCompleted ? "✓ 已掌握本模块（点击可取消）" : "标记本模块已完成"}
          </button>

          <div class="module-nav-btns">
            <button id="prevModuleBtn" type="button" class="btn btn-secondary" ${prevMod ? "" : "disabled"}>
              ← 上一篇
            </button>
            <button id="nextModuleBtn" type="button" class="btn btn-secondary" ${nextMod ? "" : "disabled"}>
              下一篇 →
            </button>
          </div>
        </div>
      </section>
    `;
  }

  function renderTheoryBody(mod) {
    const cd = mod.core_definition || {};
    const ul = mod.underlying_logic || {};
    const lat = mod.legal_analogy_table || {};
    const num = mod.numeric_example || {};
    const pitfalls = mod.common_pitfalls || [];
    const pb = mod.practice_bridge || {};
    const allModules = getOrderedModules();

    const relatedBtns = (pb.related_module_ids || [])
      .map((rid) => {
        const rm = allModules.find((x) => x.id === rid);
        return rm
          ? `<button type="button" class="cross-link-btn" data-jump-mod="${escapeHtml(rm.id)}">${rm.track === "practice" ? "⚖️ 实战" : "📚 理论"}：${escapeHtml(rm.title)}</button>`
          : "";
      })
      .join("");

    return `
      <!-- 一、核心定义卡片 -->
      <section class="section-card" id="sec-def">
        <div class="section-header">
          <h3 class="section-title">一、核心定义与法源依据</h3>
          <span class="section-kicker">精确概念边界</span>
        </div>
        <div class="definition-card">
          <h4 class="definition-term hl-target" data-hl-block="def-term">${escapeHtml(cd.term)}</h4>
          <p class="definition-text hl-target" data-hl-block="def-text">${escapeHtml(cd.definition)}</p>
          <div class="definition-basis hl-target" data-hl-block="def-basis">
            <strong>核心法源依据：</strong>${escapeHtml(cd.statutory_basis)}
          </div>
        </div>
      </section>

      <!-- 二、底层逻辑与原理推导 -->
      <section class="section-card" id="sec-logic">
        <div class="section-header">
          <h3 class="section-title">二、${escapeHtml(ul.title || "底层逻辑与原理推导")}</h3>
          <span class="section-kicker">为什么制度这样设计？</span>
        </div>
        <div>
          ${(ul.paragraphs || [])
            .map((p, idx) => `<p class="prose-paragraph hl-target" data-hl-block="logic-p-${idx}">${escapeHtml(p)}</p>`)
            .join("")}
        </div>
        ${
          Array.isArray(ul.key_rules) && ul.key_rules.length > 0
            ? `<div class="rule-list">
                ${ul.key_rules
                  .map(
                    (r, idx) => `
                  <div class="rule-card">
                    <div class="rule-card-title">${escapeHtml(r.label)}</div>
                    <p class="rule-card-text hl-target" data-hl-block="logic-rule-${idx}">${escapeHtml(r.text)}</p>
                    <div class="rule-card-cite">依据：${escapeHtml(r.citation)}</div>
                  </div>
                `
                  )
                  .join("")}
              </div>`
            : ""
        }
      </section>

      <!-- 三、民商法类比与对比表 -->
      <section class="section-card" id="sec-analogy">
        <div class="section-header">
          <h3 class="section-title">三、民商法类比与概念对比表</h3>
          <span class="section-kicker">法律人坐标平移</span>
        </div>
        <p class="prose-paragraph hl-target" data-hl-block="analogy-intro">${escapeHtml(lat.analogy_intro)}</p>
        ${lat.comparison_title ? `<div class="sub-label">${escapeHtml(lat.comparison_title)}</div>` : ""}
        <div class="table-wrap">
          <table class="legal-table">
            <thead>
              <tr>
                ${(lat.headers || []).map((h) => `<th>${escapeHtml(h)}</th>`).join("")}
              </tr>
            </thead>
            <tbody>
              ${(lat.rows || [])
                .map(
                  (row, rIdx) => `
                <tr>
                  ${row
                    .map(
                      (cell, cIdx) =>
                        `<td class="hl-target" data-hl-block="tbl-${rIdx}-${cIdx}">${escapeHtml(cell)}</td>`
                    )
                    .join("")}
                </tr>
              `
                )
                .join("")}
            </tbody>
          </table>
        </div>
      </section>

      <!-- 四、极简数字算例 -->
      <section class="section-card" id="sec-numeric">
        <div class="section-header">
          <h3 class="section-title">四、极简数字算例</h3>
          <span class="section-kicker">用算账验证法理</span>
        </div>
        <div class="numeric-box">
          <h4 class="numeric-title">${escapeHtml(num.title)}</h4>
          ${num.assumptions ? `<p class="numeric-assumption hl-target" data-hl-block="num-assump">${escapeHtml(num.assumptions)}</p>` : ""}
          <ol class="clean-list">
            ${(num.steps || [])
              .map((s, idx) => `<li class="hl-target" data-hl-block="num-step-${idx}">${escapeHtml(s)}</li>`)
              .join("")}
          </ol>
          ${num.legal_implication ? `<p class="takeaway-line hl-target" data-hl-block="num-imp">法律实务含义：${escapeHtml(num.legal_implication)}</p>` : ""}
        </div>
      </section>

      <!-- 五、常见误区提示框 -->
      <section class="section-card" id="sec-pitfalls">
        <div class="section-header">
          <h3 class="section-title">五、常见误区与办案雷区</h3>
          <span class="section-kicker">避坑红线</span>
        </div>
        <div class="pitfalls-stack">
          ${pitfalls
            .map(
              (pf, idx) => `
            <div class="pitfall-card">
              <h4 class="pitfall-title">⚠ ${escapeHtml(pf.title)}</h4>
              <p class="pitfall-row hl-target" data-hl-block="pf-m-${idx}"><strong>常见错觉：</strong>${escapeHtml(pf.mistake)}</p>
              <p class="pitfall-row hl-target" data-hl-block="pf-c-${idx}"><strong>正确法理：</strong>${escapeHtml(pf.correction)}</p>
            </div>
          `
            )
            .join("")}
        </div>
      </section>

      <!-- 六、争议与非诉接口 -->
      <section class="section-card" id="sec-bridge">
        <div class="section-header">
          <h3 class="section-title">六、争议诉讼与非诉交易接口</h3>
          <span class="section-kicker">从理论通往实务</span>
        </div>
        <div class="two-col-grid">
          <div class="litigation-col">
            <h4>⚖️ 诉讼攻防接口</h4>
            <p class="hl-target" data-hl-block="bridge-lit">${escapeHtml(pb.litigation_hook)}</p>
          </div>
          <div class="litigation-col">
            <h4>📑 非诉尽调与条款接口</h4>
            <p class="hl-target" data-hl-block="bridge-nonlit">${escapeHtml(pb.non_litigation_hook)}</p>
          </div>
        </div>
        ${
          relatedBtns
            ? `<div class="cross-link-row">
                <span class="section-kicker">直达关联模块：</span>
                ${relatedBtns}
              </div>`
            : ""
        }
      </section>
    `;
  }

  function renderPracticeBody(mod) {
    const bc = mod.base_concept || {};
    const numEx = bc.numeric_example || {};
    const ds = mod.dispute_slice || {};
    const lit = ds.litigation_logic || {};
    const nlh = mod.non_litigation_hook || {};

    return `
      <section class="section-card" id="sec-base">
        <div class="section-header">
          <h3 class="section-title">一、人话底座（财务/税制核心原理）</h3>
          <span class="section-kicker">Step 1 · 约 8 分钟</span>
        </div>

        <div class="sub-block">
          <span class="sub-label">核心概念拆解</span>
          <p class="prose hl-target" data-hl-block="bc-core">${escapeHtml(bc.core_concept)}</p>
        </div>

        <div class="sub-block callout-box">
          <span class="sub-label">民商法类比（法律人翻译器）</span>
          <p class="prose hl-target" data-hl-block="bc-analogy">${escapeHtml(bc.legal_analogy)}</p>
        </div>

        <div class="sub-block numeric-box">
          <h4 class="numeric-title">${escapeHtml(numEx.title || "极简数字算例")}</h4>
          ${numEx.assumptions ? `<p class="numeric-assumption hl-target" data-hl-block="bc-assump">${escapeHtml(numEx.assumptions)}</p>` : ""}
          <ol class="clean-list">
            ${(numEx.steps || []).map((step, i) => `<li class="hl-target" data-hl-block="bc-step-${i}">${escapeHtml(step)}</li>`).join("")}
          </ol>
          ${numEx.takeaway ? `<p class="takeaway-line hl-target" data-hl-block="bc-takeaway">办案启发：${escapeHtml(numEx.takeaway)}</p>` : ""}
        </div>
      </section>

      <section class="section-card" id="sec-dispute">
        <div class="section-header">
          <h3 class="section-title">二、典型争议切片（微缩案情与法庭攻防）</h3>
          <span class="section-kicker">Step 2 · 约 8 分钟</span>
        </div>

        <div class="sub-block">
          <span class="sub-label">真实感微缩案情</span>
          <p class="prose hl-target" data-hl-block="ds-case">${escapeHtml(ds.case_scenario)}</p>
        </div>

        <div class="sub-block callout-box">
          <span class="sub-label">核心争议焦点</span>
          <p class="prose hl-target" data-hl-block="ds-issue">${escapeHtml(ds.core_issue)}</p>
        </div>

        <div class="litigation-grid">
          <div class="litigation-col">
            <h4>原告 / 纳税人主张</h4>
            <p class="hl-target" data-hl-block="ds-claim">${escapeHtml(lit.claimant_side)}</p>
          </div>
          <div class="litigation-col">
            <h4>被告 / 抗辩方逻辑</h4>
            <p class="hl-target" data-hl-block="ds-resp">${escapeHtml(lit.respondent_side)}</p>
          </div>
          <div class="litigation-col">
            <h4>审理与裁判核心关注</h4>
            <p class="hl-target" data-hl-block="ds-judge">${escapeHtml(lit.adjudication_focus)}</p>
          </div>
        </div>
      </section>

      <section class="section-card" id="sec-nonlit">
        <div class="section-header">
          <h3 class="section-title">三、非诉风控接口（签约避坑 × 尽调清单 × 条款方向）</h3>
          <span class="section-kicker">诉讼向非诉迁移</span>
        </div>

        <div class="two-col-grid">
          <div class="litigation-col">
            <h4>前端签约常见避坑点</h4>
            <ul class="clean-list">
              ${(nlh.contract_pitfalls || []).map((item, i) => `<li class="hl-target" data-hl-block="nl-pit-${i}">${escapeHtml(item)}</li>`).join("")}
            </ul>
          </div>
          <div class="litigation-col">
            <h4>尽职调查核查清单</h4>
            <ul class="clean-list">
              ${(nlh.dd_checklist || []).map((item, i) => `<li class="hl-target" data-hl-block="nl-dd-${i}">${escapeHtml(item)}</li>`).join("")}
            </ul>
          </div>
        </div>

        <div class="callout-box">
          <span class="sub-label">可复用的条款设计方向</span>
          <p class="prose hl-target" data-hl-block="nl-clause">${escapeHtml(nlh.clause_direction)}</p>
        </div>
      </section>
    `;
  }

  function renderModuleDetail() {
    if (state.activeTab === "graph") return;
    const track = state.activeTab === "practice" ? "practice" : "theory";
    const trackModules = getOrderedModules(track);
    const activeId = getActiveModuleId();
    const mod = trackModules.find((m) => m.id === activeId) || trackModules[0];
    if (!mod) {
      els.moduleDetail.innerHTML = `<div class="section-card">未找到模块数据。</div>`;
      return;
    }

    setActiveModuleId(mod);
    const stage = (appData.stages || []).find((s) => s.id === mod.stage_id);
    const idx = trackModules.findIndex((m) => m.id === mod.id);
    const prevMod = idx > 0 ? trackModules[idx - 1] : null;
    const nextMod = idx < trackModules.length - 1 ? trackModules[idx + 1] : null;

    const tocItems = renderToc(mod);
    const inlineTocHtml = `
      <nav class="inline-toc-bar" aria-label="快速目录跳转">
        <span class="inline-toc-label">本篇目录：</span>
        ${tocItems.map((it) => `<a class="inline-toc-chip" href="#${escapeHtml(it.id)}">${escapeHtml(it.label)}</a>`).join("")}
      </nav>
    `;

    const bodyHtml = mod.track === "theory" ? renderTheoryBody(mod) : renderPracticeBody(mod);

    els.moduleDetail.innerHTML =
      renderHeroAndSteps(mod, stage) +
      inlineTocHtml +
      bodyHtml +
      renderSelfTestAndNotesHtml(mod, prevMod, nextMod);

    applySavedHighlights(mod.id);
    bindModuleDetailEvents(mod, prevMod, nextMod);
  }

  function renderKnowledgeGraph() {
    if (state.activeTab !== "graph" || !appData) return;
    const kg = appData.knowledge_graph || {};
    const stages = [...(appData.stages || [])].sort((a, b) => (a.order || 0) - (b.order || 0));
    const allModules = getOrderedModules();

    const colsHtml = stages
      .map((stage) => {
        const mods = allModules.filter((m) => m.stage_id === stage.id);
        return `
          <div class="kg-column">
            <div class="kg-col-title">
              <div>${escapeHtml(stage.title)}</div>
              <div class="kg-col-sub">${escapeHtml(stage.track === "theory" ? "📚 基础理论与框架" : "⚖️ 争议与非诉实战")}</div>
            </div>
            ${mods
              .map((m) => {
                const done = Boolean(state.completedModules[m.id]);
                const isPub = m.status === "published";
                return `
                  <button type="button" class="kg-node ${done ? "completed" : ""}" data-kg-mod="${escapeHtml(m.id)}">
                    <div class="kg-node-top">
                      <span>${escapeHtml(m.id.toUpperCase())}</span>
                      <span>${done ? "✓ 已学" : isPub ? "完整" : "大纲"}</span>
                    </div>
                    <div class="kg-node-title">${escapeHtml(m.title)}</div>
                  </button>
                `;
              })
              .join("")}
          </div>
        `;
      })
      .join("");

    const edgesHtml = (kg.edges || [])
      .map((e) => {
        const fromMod = allModules.find((m) => m.id === e.from);
        const toMod = allModules.find((m) => m.id === e.to);
        if (!fromMod || !toMod) return "";
        return `
          <div class="kg-edge-card">
            <div class="kg-edge-route">
              <button type="button" class="kg-edge-link" data-kg-mod="${escapeHtml(fromMod.id)}">${escapeHtml(fromMod.title)}</button>
              <span>→</span>
              <button type="button" class="kg-edge-link" data-kg-mod="${escapeHtml(toMod.id)}">${escapeHtml(toMod.title)}</button>
            </div>
            <div style="color: var(--text-secondary); font-size: 12.5px;">${escapeHtml(e.label)}</div>
          </div>
        `;
      })
      .join("");

    els.knowledgeGraphView.innerHTML = `
      <div class="kg-header">
        <h2>${escapeHtml(kg.title || "财税法实务全局知识图谱")}</h2>
        <p>${escapeHtml(kg.subtitle || "")}（点击任意模块卡片或关联路径，即可直接跳转阅读）</p>
      </div>
      <div class="kg-grid">${colsHtml}</div>
      <div class="kg-edges-box">
        <h3>核心上下位制度依赖脉络（理论底座 → 税种原理 → 诉讼与非诉应用）</h3>
        <div class="kg-edge-list">${edgesHtml}</div>
      </div>
    `;

    els.knowledgeGraphView.querySelectorAll("[data-kg-mod]").forEach((btn) => {
      btn.addEventListener("click", () => {
        navigateToModule(btn.getAttribute("data-kg-mod"));
      });
    });
  }

  /* =========================================================
   * Native JS Text Highlighter (Offset-based + localStorage)
   * ========================================================= */
  function getTextNodesIn(el) {
    const nodes = [];
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT, null);
    let node;
    while ((node = walker.nextNode())) {
      if (node.nodeValue && node.nodeValue.length > 0) {
        nodes.push(node);
      }
    }
    return nodes;
  }

  function applyHighlightToBlock(blockEl, highlightsForBlock) {
    // Restore original plain text safely before re-applying sorted highlights
    const rawText = blockEl.getAttribute("data-raw-text");
    const text = rawText !== null ? rawText : blockEl.textContent;
    if (rawText === null) {
      blockEl.setAttribute("data-raw-text", text);
    }

    if (!highlightsForBlock || highlightsForBlock.length === 0) {
      blockEl.textContent = text;
      return;
    }

    // Sort by start offset and drop overlapping fragments gracefully
    const sorted = [...highlightsForBlock]
      .filter((h) => h.start >= 0 && h.end > h.start && h.end <= text.length)
      .sort((a, b) => a.start - b.start);

    const nonOverlapping = [];
    let cursor = 0;
    sorted.forEach((h) => {
      if (h.start >= cursor) {
        nonOverlapping.push(h);
        cursor = h.end;
      }
    });

    const frag = document.createDocumentFragment();
    let pos = 0;
    nonOverlapping.forEach((h) => {
      if (h.start > pos) {
        frag.appendChild(document.createTextNode(text.slice(pos, h.start)));
      }
      const mark = document.createElement("mark");
      mark.className = "user-hl";
      mark.setAttribute("data-color", h.color || "yellow");
      mark.setAttribute("data-hl-id", h.id);
      mark.textContent = text.slice(h.start, h.end);
      frag.appendChild(mark);
      pos = h.end;
    });

    if (pos < text.length) {
      frag.appendChild(document.createTextNode(text.slice(pos)));
    }

    blockEl.innerHTML = "";
    blockEl.appendChild(frag);
  }

  function applySavedHighlights(moduleId) {
    const modHighlights = state.highlights[moduleId] || [];
    const byBlock = {};
    modHighlights.forEach((h) => {
      if (!byBlock[h.blockId]) byBlock[h.blockId] = [];
      byBlock[h.blockId].push(h);
    });

    els.moduleDetail.querySelectorAll(".hl-target[data-hl-block]").forEach((blockEl) => {
      const blockId = blockEl.getAttribute("data-hl-block");
      applyHighlightToBlock(blockEl, byBlock[blockId] || []);
    });
  }

  function getSelectionOffsetsInBlock(range, blockEl) {
    const textNodes = getTextNodesIn(blockEl);
    let charCount = 0;
    let start = -1;
    let end = -1;

    for (const node of textNodes) {
      const len = node.nodeValue.length;
      if (node === range.startContainer) {
        start = charCount + range.startOffset;
      }
      if (node === range.endContainer) {
        end = charCount + range.endOffset;
        break;
      }
      charCount += len;
    }
    return { start, end };
  }

  function hideHighlightPopovers() {
    els.highlightToolbar.classList.add("hidden");
    els.highlightEditPopover.classList.add("hidden");
    pendingSelection = null;
    activeEditHighlightId = null;
  }

  function positionPopover(popEl, rect) {
    const left = Math.max(90, Math.min(window.innerWidth - 90, rect.left + rect.width / 2));
    const top = Math.max(54, rect.top - 10);
    popEl.style.left = `${left}px`;
    popEl.style.top = `${top}px`;
    popEl.classList.remove("hidden");
  }

  function handleTextSelection() {
    if (state.activeTab === "graph") return;
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed || sel.rangeCount === 0) {
      return;
    }
    const range = sel.getRangeAt(0);
    const selectedText = sel.toString().trim();
    if (selectedText.length < 2) return;

    const startBlock =
      range.startContainer.nodeType === 3
        ? range.startContainer.parentElement.closest(".hl-target[data-hl-block]")
        : range.startContainer.closest(".hl-target[data-hl-block]");
    const endBlock =
      range.endContainer.nodeType === 3
        ? range.endContainer.parentElement.closest(".hl-target[data-hl-block]")
        : range.endContainer.closest(".hl-target[data-hl-block]");

    if (!startBlock || !endBlock || startBlock !== endBlock) {
      return;
    }

    const { start, end } = getSelectionOffsetsInBlock(range, startBlock);
    if (start < 0 || end <= start) return;

    const modId = getActiveModuleId();
    const blockId = startBlock.getAttribute("data-hl-block");
    const rawText = startBlock.getAttribute("data-raw-text") || startBlock.textContent;
    const exactSlice = rawText.slice(start, end);

    pendingSelection = {
      moduleId: modId,
      blockId,
      start,
      end,
      text: exactSlice
    };
    els.highlightEditPopover.classList.add("hidden");
    positionPopover(els.highlightToolbar, range.getBoundingClientRect());
  }

  function addHighlight(color) {
    if (!pendingSelection) return;
    const { moduleId, blockId, start, end, text } = pendingSelection;
    if (!state.highlights[moduleId]) state.highlights[moduleId] = [];

    // Remove overlapping older highlights in the same block so user can cleanly re-mark
    state.highlights[moduleId] = state.highlights[moduleId].filter(
      (h) => !(h.blockId === blockId && !(h.end <= start || h.start >= end))
    );

    state.highlights[moduleId].push({
      id: `hl-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      blockId,
      start,
      end,
      text,
      color,
      createdAt: new Date().toISOString()
    });

    saveState();
    window.getSelection().removeAllRanges();
    hideHighlightPopovers();
    renderSidebar();
    renderModuleDetail();
    showToast("已高亮标记并保存到本地 ✓");
  }

  function updateHighlightColor(hlId, newColor) {
    const modId = getActiveModuleId();
    const list = state.highlights[modId] || [];
    const target = list.find((h) => h.id === hlId);
    if (!target) return;
    target.color = newColor;
    saveState();
    hideHighlightPopovers();
    renderModuleDetail();
  }

  function deleteHighlight(hlId) {
    const modId = getActiveModuleId();
    if (!state.highlights[modId]) return;
    state.highlights[modId] = state.highlights[modId].filter((h) => h.id !== hlId);
    saveState();
    hideHighlightPopovers();
    renderSidebar();
    renderModuleDetail();
    showToast("已取消该处高亮标记。");
  }

  /* =========================================================
   * Event Binding
   * ========================================================= */
  function bindModuleDetailEvents(mod, prevMod, nextMod) {
    // Cross-module links
    els.moduleDetail.querySelectorAll("[data-jump-mod]").forEach((btn) => {
      btn.addEventListener("click", () => {
        navigateToModule(btn.getAttribute("data-jump-mod"));
      });
    });

    // Step checkboxes
    els.moduleDetail.querySelectorAll(".study-step-checkbox").forEach((cb) => {
      cb.addEventListener("change", () => {
        const step = cb.getAttribute("data-step");
        if (!state.stepChecks[mod.id]) state.stepChecks[mod.id] = {};
        state.stepChecks[mod.id][step] = cb.checked;
        saveState();
        const card = cb.closest(".study-step-card");
        if (card) card.classList.toggle("checked", cb.checked);
      });
    });

    // Self-test draft
    const selfTestInput = document.getElementById("selfTestInput");
    const selfTestSaveHint = document.getElementById("selfTestSaveHint");
    if (selfTestInput) {
      selfTestInput.addEventListener("input", () => {
        state.selfTestAnswers[mod.id] = selfTestInput.value;
        saveState();
        selfTestSaveHint.textContent = "已自动保存 ✓";
      });
    }

    const toggleAnswerBtn = document.getElementById("toggleAnswerBtn");
    const answerPanel = document.getElementById("answerPanel");
    if (toggleAnswerBtn && answerPanel) {
      toggleAnswerBtn.addEventListener("click", () => {
        const next = !revealAnswerMap[mod.id];
        revealAnswerMap[mod.id] = next;
        answerPanel.classList.toggle("hidden", !next);
        toggleAnswerBtn.textContent = next ? "收起参考解析" : "展开参考解析与得分要点";
      });
    }

    // Reference verification
    els.moduleDetail.querySelectorAll(".ref-verify-checkbox").forEach((cb) => {
      cb.addEventListener("change", () => {
        state.verifiedRefs[cb.getAttribute("data-ref-id")] = cb.checked;
        saveState();
        renderModuleDetail();
      });
    });

    els.moduleDetail.querySelectorAll(".copy-kw-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        copyText(btn.getAttribute("data-keywords") || "");
      });
    });

    // Highlight mark click -> open edit popover
    els.moduleDetail.querySelectorAll("mark.user-hl").forEach((markEl) => {
      markEl.addEventListener("click", (evt) => {
        evt.stopPropagation();
        activeEditHighlightId = markEl.getAttribute("data-hl-id");
        els.highlightToolbar.classList.add("hidden");
        positionPopover(els.highlightEditPopover, markEl.getBoundingClientRect());
      });
    });

    // Jump to highlight from summary
    els.moduleDetail.querySelectorAll("[data-jump-hl]").forEach((el) => {
      el.addEventListener("click", () => {
        const hlId = el.getAttribute("data-jump-hl");
        const markEl = els.moduleDetail.querySelector(`mark.user-hl[data-hl-id="${hlId}"]`);
        if (markEl) {
          markEl.scrollIntoView({ behavior: "smooth", block: "center" });
          markEl.classList.remove("flash");
          void markEl.offsetWidth;
          markEl.classList.add("flash");
        }
      });
    });

    els.moduleDetail.querySelectorAll(".remove-hl-item-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        deleteHighlight(btn.getAttribute("data-hl-id"));
      });
    });

    const clearModuleHlBtn = document.getElementById("clearModuleHlBtn");
    if (clearModuleHlBtn) {
      clearModuleHlBtn.addEventListener("click", () => {
        state.highlights[mod.id] = [];
        saveState();
        renderSidebar();
        renderModuleDetail();
        showToast("已清空本篇全部高亮标记。");
      });
    }

    // Notes
    const noteInput = document.getElementById("moduleNoteInput");
    const noteSaveHint = document.getElementById("noteSaveHint");
    if (noteInput) {
      noteInput.addEventListener("input", () => {
        state.notes[mod.id] = noteInput.value;
        saveState();
        noteSaveHint.textContent = "已自动保存 ✓";
      });
    }

    // Complete toggle
    const toggleCompleteBtn = document.getElementById("toggleCompleteBtn");
    if (toggleCompleteBtn) {
      toggleCompleteBtn.addEventListener("click", () => {
        state.completedModules[mod.id] = !state.completedModules[mod.id];
        saveState();
        renderMetaAndProgress();
        renderSidebar();
        renderModuleDetail();
        showToast(state.completedModules[mod.id] ? "已标记掌握本模块 ✓" : "已取消完成状态。");
      });
    }

    // Prev / Next
    const prevBtn = document.getElementById("prevModuleBtn");
    const nextBtn = document.getElementById("nextModuleBtn");
    if (prevBtn && prevMod) {
      prevBtn.addEventListener("click", () => navigateToModule(prevMod.id));
    }
    if (nextBtn && nextMod) {
      nextBtn.addEventListener("click", () => navigateToModule(nextMod.id));
    }
  }

  function copyText(text) {
    if (!text) return;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(
        () => showToast(`已复制检索词：${text}`),
        () => fallbackCopy(text)
      );
    } else {
      fallbackCopy(text);
    }
  }

  function fallbackCopy(text) {
    const tmp = document.createElement("textarea");
    tmp.value = text;
    tmp.style.position = "fixed";
    tmp.style.opacity = "0";
    document.body.appendChild(tmp);
    tmp.select();
    try {
      document.execCommand("copy");
      showToast(`已复制检索词：${text}`);
    } catch (e) {
      showToast("复制失败，请手动选中复制。");
    }
    document.body.removeChild(tmp);
  }

  function openMobileSidebar() {
    els.sidebar.classList.add("open");
    els.sidebarBackdrop.classList.remove("hidden");
  }

  function closeMobileSidebar() {
    els.sidebar.classList.remove("open");
    els.sidebarBackdrop.classList.add("hidden");
  }

  function bindGlobalEvents() {
    // Primary Tabs
    document.querySelectorAll(".primary-tab").forEach((tabBtn) => {
      tabBtn.addEventListener("click", () => {
        state.activeTab = tabBtn.getAttribute("data-tab");
        saveState();
        hideHighlightPopovers();
        renderAll();
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
    });

    // Search & Filter
    els.searchInput.value = state.searchQuery || "";
    els.searchInput.addEventListener("input", () => {
      state.searchQuery = els.searchInput.value;
      saveState();
      renderSidebar();
    });

    els.filterPills.querySelectorAll(".filter-pill").forEach((pill) => {
      const f = pill.getAttribute("data-filter");
      pill.classList.toggle("active", f === state.filter);
      pill.addEventListener("click", () => {
        state.filter = f;
        saveState();
        els.filterPills.querySelectorAll(".filter-pill").forEach((p) => p.classList.remove("active"));
        pill.classList.add("active");
        renderSidebar();
      });
    });

    // Guide controls
    els.toggleGuideBtn.addEventListener("click", () => {
      state.guideState.collapsed = !state.guideState.collapsed;
      saveState();
      renderGuideState();
    });
    els.dismissGuideBtn.addEventListener("click", () => {
      state.guideState.dismissed = true;
      saveState();
      renderGuideState();
    });
    els.showGuideBtn.addEventListener("click", () => {
      state.guideState.dismissed = false;
      state.guideState.collapsed = false;
      saveState();
      renderGuideState();
    });

    // Mobile drawer
    els.mobileMenuBtn.addEventListener("click", openMobileSidebar);
    els.sidebarBackdrop.addEventListener("click", closeMobileSidebar);

    // Highlight selection listener
    els.moduleDetail.addEventListener("mouseup", () => {
      setTimeout(handleTextSelection, 10);
    });
    document.addEventListener("mousedown", (evt) => {
      if (
        !els.highlightToolbar.contains(evt.target) &&
        !els.highlightEditPopover.contains(evt.target) &&
        !evt.target.closest("mark.user-hl")
      ) {
        els.highlightToolbar.classList.add("hidden");
        els.highlightEditPopover.classList.add("hidden");
      }
    });
    window.addEventListener("scroll", () => {
      els.highlightToolbar.classList.add("hidden");
      els.highlightEditPopover.classList.add("hidden");
    });

    els.highlightToolbar.querySelectorAll(".hl-color-btn").forEach((btn) => {
      btn.addEventListener("mousedown", (e) => e.preventDefault());
      btn.addEventListener("click", () => {
        addHighlight(btn.getAttribute("data-hl-color"));
      });
    });

    els.highlightEditPopover.querySelectorAll("[data-edit-color]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (activeEditHighlightId) {
          updateHighlightColor(activeEditHighlightId, btn.getAttribute("data-edit-color"));
        }
      });
    });

    els.removeHighlightBtn.addEventListener("click", () => {
      if (activeEditHighlightId) {
        deleteHighlight(activeEditHighlightId);
      }
    });

    // Export / Import JSON backup
    els.exportProgressBtn.addEventListener("click", () => {
      const payload = {
        exported_at: new Date().toISOString(),
        app: "财税法实战学习工作台",
        version: (appData && appData.meta && appData.meta.version) || "2.0.0",
        state
      };
      const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `财税学习全量备份-${new Date().toISOString().slice(0, 10)}.json`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      showToast("学习进度、笔记、高亮标记与核验记录已导出为 JSON。");
    });

    els.importProgressInput.addEventListener("change", (evt) => {
      const file = evt.target.files && evt.target.files[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = () => {
        try {
          const parsed = JSON.parse(String(reader.result || "{}"));
          const imported = parsed.state || parsed;
          if (!imported || typeof imported !== "object" || !imported.completedModules) {
            throw new Error("无效的备份文件格式");
          }
          state = {
            ...clone(DEFAULT_STATE),
            ...imported,
            highlights: imported.highlights || {},
            guideState: { ...DEFAULT_STATE.guideState, ...(imported.guideState || {}) }
          };
          saveState();
          renderAll();
          showToast("已成功恢复全部进度、笔记与高亮标记！");
        } catch (err) {
          showToast(`导入失败：${err.message || "JSON 格式无效"}`);
        } finally {
          els.importProgressInput.value = "";
        }
      };
      reader.readAsText(file, "utf-8");
    });
  }

  function renderAll() {
    renderTabs();
    renderGuideState();
    renderMetaAndProgress();
    if (state.activeTab === "graph") {
      renderKnowledgeGraph();
    } else {
      renderSidebar();
      renderModuleDetail();
    }
  }

  function init() {
    if (!appData) {
      els.moduleDetail.innerHTML = `<div class="section-card">未找到数据包 <code>data/bundle.js</code>，请先运行 <code>python3 scripts/build.py</code>。</div>`;
      return;
    }
    bindGlobalEvents();
    renderAll();
  }

  init();
})();
