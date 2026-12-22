/* GraphRAG Editorial Landing Scroll Controller + Fullscreen 2D Workspace (Safe DOM API) */
(function () {
  "use strict";

  const state = {
    nodes: [],
    edges: [],
    nodeMap: new Map(),
    models: [],
    defaultProvider: "gemini",
    selectedNodeId: null,
    hoveredNodeId: null,
    seedIds: new Set(),
    selectedIds: new Set(),
    candidateIds: new Set(),
    fileFilter: "",
    searchText: "",
    showCalls: true,
    showInherits: true,
    showContains: true,
    topN: 120,
    onlySubgraph: false,
    hideTests: false,
    semanticLod: true,
    layoutMode: "graph", // graph | tree
    labelMode: "human", // human (default!) | code
    searchMode: "code", // code | flow
    lang: "en",
    drawerHistory: [],
    currentRightView: null,
    lastBriefMd: "",
    lastBriefMermaid: "",
    colorMode: "type", // type | risk | hotspots | issues
    healthMetrics: {},
    rootNodeId: null,
    maxBfsDepth: 1,
    rayWaveStart: 0,
    rayWaveActive: false,
    rayWaveProgress: 1.0,
    bloomRaf: null,
    bloomStart: 0,
    bloomActive: false,
    projects: [],
    activeProjectId: null,
    activeProjectSource: "local",
    activeTab: "github",
    authMode: "login",
    currentUser: null,
    billingPlans: [],
    jobStream: null,
    jobHideTimer: null,
    camX: 0,
    camY: 0,
    zoom: 1,
    draggingNode: null,
    panning: false,
    lastMouseX: 0,
    lastMouseY: 0,
    workspaceOpen: false,
    desktopProjectEntered: false,
  };

  let maybeStartOnboardingTour = function () {};
  let closeOnboardingTour = function () {};

  function el(id) {
    return document.getElementById(id);
  }

  function clearChildren(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function cssVar(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  function humanizeApiError(status, detail) {
    const raw = String(detail || "").trim();
    const low = raw.toLowerCase();
    const l = state.lang || "ru";
    const pick = (ru, uk, en) => (l === "uk" ? uk : l === "en" ? en : ru);

    if (low.includes("requires") && low.includes("api_key")) {
      return pick(
        "Не указан API-ключ для выбранного облачного провайдера. Вставьте ваш ключ в ⚙ Настройках → «Для продвинутых» или выберите «⚡ Быстро».",
        "Не вказано API-ключ для обраного хмарного провайдера. Вставте ваш ключ у ⚙ Налаштуваннях → «Для просунутих» або оберіть «⚡ Швидко».",
        "No API key configured for this cloud provider. Paste your key in ⚙ Settings → Advanced, or switch to ⚡ Fast local mode."
      );
    }
    if (
      low.includes("insufficient_quota") ||
      low.includes("billing") ||
      low.includes("balance") ||
      low.includes("credit") ||
      status === 402
    ) {
      return pick(
        "Недостаточно средств на балансе вашего API-аккаунта. Пополните баланс у провайдера (OpenAI / Google) или переключитесь на локальный режим.",
        "Недостатньо коштів на балансі вашого API-акаунта. Поповніть баланс у провайдера (OpenAI / Google) або перейдіть у локальний режим.",
        "Insufficient API billing balance. Top up your OpenAI/Google account or switch to local Fast mode."
      );
    }
    if (
      low.includes("api_key_invalid") ||
      low.includes("invalid_api_key") ||
      low.includes("incorrect api key") ||
      low.includes("unauthorized") ||
      status === 401
    ) {
      return pick(
        "API-ключ недействителен, неактивен или требуется вход в аккаунт. Проверьте ключ в ⚙ Настройках.",
        "API-ключ недійсний, неактивний або потрібен вхід в акаунт. Перевірте ключ у ⚙ Налаштуваннях.",
        "API key is invalid or inactive, or sign-in is required. Verify your key in ⚙ Settings."
      );
    }
    if (low.includes("not found") || low.includes("deprecated") || low.includes("404") || status === 404) {
      return pick(
        "Выбранная модель больше не поддерживается или ресурс не найден. Обновите список моделей в ⚙ Настройках.",
        "Обрана модель більше не підтримується або ресурс не знайдено. Оновіть список моделей у ⚙ Налаштуваннях.",
        "The selected model is unavailable or deprecated. Refresh the model list in ⚙ Settings."
      );
    }
    if (low.includes("quota") || low.includes("rate limit") || low.includes("too many") || status === 429) {
      return pick(
        "Превышен лимит запросов провайдера (429). Подождите 1 минуту или переключитесь на режим «⚡ Быстро».",
        "Перевищено ліміт запитів провайдера (429). Зачекайте 1 хвилину або перейдіть у режим «⚡ Швидко».",
        "Provider rate limit exceeded (429). Wait 1 minute or switch to ⚡ Fast local mode."
      );
    }
    if (status === 403) {
      return (
        raw ||
        pick(
          "Операция недоступна на текущем тарифе. Перейдите на подходящий тариф в профиле.",
          "Операція недоступна на поточному тарифі. Перейдіть на відповідний тариф у профілі.",
          "This action is not available on your current plan. Upgrade in your account panel."
        )
      );
    }
    if (low.includes("failed to fetch") || low.includes("networkerror") || low.includes("timeout")) {
      return pick(
        "Нет связи с сервером. Проверьте подключение к интернету и повторите попытку.",
        "Немає зв'язку із сервером. Перевірте підключення до інтернету та спробуйте ще раз.",
        "Network error. Please check your internet connection and try again."
      );
    }
    if (low.includes("connection refused") || low.includes("connecterror") || status >= 500) {
      return pick(
        "Ошибка на стороне сервера провайдера. Повторите через минуту или переключитесь на локальный режим.",
        "Помилка на стороні сервера провайдера. Спробуйте за хвилину або перейдіть у локальний режим.",
        "Provider server is temporarily unavailable. Retry in a minute or switch to local mode."
      );
    }
    if (status === 400) {
      return pick(
        "Запрос отклонён провайдером (неактивный API-ключ, неподходящая модель или неверные параметры). Проверьте ключ в ⚙ Настройках.",
        "Запит відхилено провайдером (неактивний API-ключ, невідповідна модель або хибні параметри). Перевірте ключ у ⚙ Налаштуваннях.",
        "Request rejected by provider (inactive API key, unsupported model, or invalid settings). Verify your key in ⚙ Settings."
      );
    }
    return raw || pick("Не удалось выполнить запрос. Попробуйте ещё раз.", "Не вдалося виконати запит. Спробуйте ще раз.", "Request failed. Please try again.");
  }

  function showToast(message, type) {
    const container = el("toast-container");
    if (!container || !message) return;
    const item = document.createElement("div");
    item.className = "toast-item toast-" + (type || "info");
    const txt = document.createElement("span");
    txt.textContent = String(message);
    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "toast-close";
    closeBtn.textContent = "×";
    closeBtn.setAttribute("aria-label", "Close");
    closeBtn.addEventListener("click", () => {
      if (item.parentNode) item.parentNode.removeChild(item);
    });
    item.appendChild(txt);
    item.appendChild(closeBtn);
    container.appendChild(item);
    setTimeout(() => {
      if (item.parentNode) item.parentNode.removeChild(item);
    }, 6500);
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("graphrag_theme", theme);
    el("btn-theme").textContent = theme === "dark" ? "☾" : "☀";
    if (state.workspaceOpen) renderGraph2D();
    if (state.layoutMode === "schema" && typeof loadAndRenderDiagram === "function") {
      loadAndRenderDiagram();
    }
  }

  function toggleWorkspace(open, livingWeb, liquidGold) {
    state.workspaceOpen = open;
    document.body.classList.toggle("workspace-open", open);
    el("landing-story").classList.toggle("hidden-view", open);
    el("workspace-shell").classList.toggle("hidden-view", !open);
    el("landing-nav").classList.toggle("hidden-block", open);
    if (el("ambient-halo")) el("ambient-halo").classList.toggle("hidden-block", open);
    if (el("gold-gl-canvas")) el("gold-gl-canvas").classList.toggle("hidden-block", open);
    if (el("hero-canvas")) el("hero-canvas").classList.toggle("hidden-block", open);
    el("btn-toggle-workspace").textContent = window.GraphRAGI18n
      ? window.GraphRAGI18n.t(open ? "btn_overview" : "btn_workspace", state.lang)
      : open
        ? "← Overview"
        : "Workspace ↗";
    const sup = el("support-widget");
    if (sup) sup.classList.add("hidden-block");

    if (open) {
      if (livingWeb) livingWeb.stop();
      if (liquidGold) liquidGold.stop();
      resizeGraphCanvas();
      fitGraphToView();
      startBloomAnimation();
      maybeStartOnboardingTour();
    } else {
      closeOnboardingTour(false);
      if (state.bloomRaf) {
        cancelAnimationFrame(state.bloomRaf);
        state.bloomRaf = null;
      }
      if (liquidGold) liquidGold.start();
      if (livingWeb) livingWeb.start();
    }
  }

  function setActiveActivityBtn(btnId) {
    document.querySelectorAll(".ws-act-btn").forEach((b) => {
      b.classList.toggle("active", Boolean(btnId) && b.id === btnId);
    });
  }

  function closeAllWorkspacePanels(keep) {
    if (keep !== "left") {
      el("drawer-left").classList.add("closed");
    }
    if (keep !== "files" && keep !== "right-keep-files" && el("drawer-files")) {
      el("drawer-files").classList.add("closed");
      document.body.classList.remove("files-dock-open");
    }
    if (keep !== "right" && keep !== "right-keep-files") {
      const dr = el("drawer-right");
      const wasLeft = dr.classList.contains("drawer-side-left");
      if (wasLeft) dr.style.transition = "none";
      dr.classList.add("closed");
      dr.classList.remove("fullscreen");
      dr.classList.remove("drawer-side-left");
      if (wasLeft) {
        void dr.offsetHeight;
        dr.style.transition = "";
      }
      const hadRightState =
        state.drawerHistory.length > 0 ||
        Boolean(state.currentRightView) ||
        Boolean(state.selectedNodeId) ||
        state.seedIds.size > 0 ||
        state.selectedIds.size > 0 ||
        state.colorMode !== "type";
      state.drawerHistory = [];
      state.currentRightView = null;
      updateRightBackBtn();
      state.colorMode = "type";
      state.activeAuditTab = "overview";
      document.querySelectorAll(".color-mode-btn").forEach((b) => {
        b.classList.toggle("active", b.getAttribute("data-audit-tab") === "overview");
      });
      if (hadRightState) {
        clearGraphFocus();
        fitGraphToView();
      }
    }
    if (keep !== "mcp" && el("mcp-modal")) el("mcp-modal").classList.add("hidden-block");
    if (keep !== "project" && el("project-modal")) el("project-modal").classList.add("hidden-block");
    if (keep !== "legend" && el("ws-legend-popover")) el("ws-legend-popover").classList.add("hidden-block");
    if (keep !== "support" && el("support-widget")) el("support-widget").classList.add("hidden-block");
    if (!keep) setActiveActivityBtn(null);
  }

  function openLeftDrawer(open) {
    if (open) {
      closeAllWorkspacePanels("left");
      setActiveActivityBtn("btn-toggle-settings");
    } else {
      setActiveActivityBtn(null);
    }
    el("drawer-left").classList.toggle("closed", !open);
    el("btn-toggle-settings").classList.toggle("active", open);
  }

  function openRightDrawer(open) {
    if (open) {
      const keepKey = state.keepFilesDockOnce ? "right-keep-files" : "right";
      state.keepFilesDockOnce = false;
      closeAllWorkspacePanels(keepKey);
      if (el("drawer-right").classList.contains("drawer-side-left")) {
        document.body.classList.add("files-dock-open");
      }
    } else {
      el("drawer-right").classList.remove("fullscreen");
      el("drawer-right").classList.remove("drawer-side-left");
      if (!el("drawer-files") || el("drawer-files").classList.contains("closed")) {
        document.body.classList.remove("files-dock-open");
      }
      if (state.currentRightView && state.currentRightView.type === "health") {
        state.colorMode = "type";
        state.activeAuditTab = "overview";
        document.querySelectorAll(".color-mode-btn").forEach((b) => {
          b.classList.toggle("active", b.getAttribute("data-audit-tab") === "overview");
        });
        renderGraph2D();
      }
      setActiveActivityBtn(null);
    }
    el("drawer-right").classList.toggle("closed", !open);
    setTimeout(() => {
      resizeGraphCanvas();
      fitGraphToView();
    }, 50);
  }

  /* ---- Scroll Reveal & Sticky Chapter Tracking ---- */
  function initScrollChoreography() {
    const topbar = el("topbar");
    window.addEventListener(
      "scroll",
      () => {
        topbar.classList.toggle("scrolled", (window.scrollY || 0) > 24);
      },
      { passive: true }
    );

    const reducedMotion =
      window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    function runTypewriter(node) {
      if (node._typeTimer) {
        clearInterval(node._typeTimer);
        node._typeTimer = null;
      }
      const full = (node.dataset.fullText || node.textContent || "").trim();
      node.dataset.fullText = full;
      node.classList.add("visible");
      if (reducedMotion || !full) {
        node.textContent = full;
        return;
      }
      node.textContent = "";
      node.classList.add("typing");
      let idx = 0;
      const stepMs = Math.max(12, Math.min(24, Math.floor(700 / Math.max(1, full.length))));
      node._typeTimer = setInterval(() => {
        idx += 1;
        node.textContent = full.slice(0, idx);
        if (idx >= full.length) {
          clearInterval(node._typeTimer);
          node._typeTimer = null;
          node.classList.remove("typing");
        }
      }, stepMs);
    }

    const revealObserver = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          const target = entry.target;
          if (entry.isIntersecting) {
            if (target.classList.contains("reveal-type")) {
              runTypewriter(target);
            } else {
              target.classList.add("visible");
            }
          } else {
            if (target.classList.contains("reveal-type")) {
              if (target._typeTimer) {
                clearInterval(target._typeTimer);
                target._typeTimer = null;
              }
              target.classList.remove("visible", "typing");
              if (target.dataset.fullText) target.textContent = target.dataset.fullText;
            } else {
              target.classList.remove("visible");
            }
          }
        }
      },
      { threshold: 0.08, rootMargin: "0px 0px -24px 0px" }
    );
    document
      .querySelectorAll(".reveal, .reveal-left, .reveal-right, .reveal-type")
      .forEach((node) => revealObserver.observe(node));

    const stickyNum = el("sticky-num");
    const stickyTitle = el("sticky-title");
    const stickyDesc = el("sticky-desc");
    const stepObserver = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            const t = entry.target;
            if (stickyNum) stickyNum.textContent = t.getAttribute("data-step") || "01";
            const tKey = t.getAttribute("data-title-key");
            const dKey = t.getAttribute("data-desc-key");
            if (stickyTitle && stickyDesc) {
              if (window.GraphRAGI18n && tKey && dKey) {
                stickyTitle.textContent = window.GraphRAGI18n.t(tKey, state.lang);
                stickyDesc.textContent = window.GraphRAGI18n.t(dKey, state.lang);
              } else {
                stickyTitle.textContent = t.getAttribute("data-title") || "";
                stickyDesc.textContent = t.getAttribute("data-desc") || "";
              }
            }
          }
        }
      },
      { rootMargin: "-35% 0px -45% 0px", threshold: 0.1 }
    );
    document.querySelectorAll(".story-step").forEach((step) => stepObserver.observe(step));
  }

  /* ---- Fullscreen 2D Force-Directed Code Graph ---- */
  const graphCanvas = el("graph-canvas");
  const gctx = graphCanvas.getContext("2d");

  function resizeGraphCanvas() {
    const dpr = Math.max(2, Math.min(window.devicePixelRatio || 1, 3));
    const w = graphCanvas.clientWidth || window.innerWidth;
    const h = graphCanvas.clientHeight || window.innerHeight - 64;
    graphCanvas.width = Math.floor(w * dpr);
    graphCanvas.height = Math.floor(h * dpr);
    gctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  function getModuleKey(filePath) {
    const clean = (filePath || "").replace(/\\/g, "/");
    const parts = clean.split("/").filter(Boolean);
    if (parts.length >= 2) return parts[0] + "/" + parts[1];
    return parts[0] || "root";
  }

  function computeStarBfs(nodes, edges) {
    if (nodes.length === 0) return;
    // Pick glowing root star = highest PageRank class/hub
    const sorted = [...nodes].sort((a, b) => {
      const aScore = (a.pagerank || 0) + (a.entity_type === "class" ? 0.002 : 0);
      const bScore = (b.pagerank || 0) + (b.entity_type === "class" ? 0.002 : 0);
      return bScore - aScore;
    });
    const root = sorted[0];
    state.rootNodeId = root.id;

    // Map contains_method parent for clean class -> method ownership
    const ownerClass = new Map();
    const adj = new Map(nodes.map((nd) => [nd.id, []]));
    for (const e of edges) {
      if (e.edge_type === "contains_method") {
        ownerClass.set(e.target, e.source);
      }
      if (adj.has(e.source) && adj.has(e.target)) {
        adj.get(e.source).push(e.target);
        adj.get(e.target).push(e.source);
      }
    }

    for (const nd of nodes) {
      nd.bfsDepth = -1;
      nd.parentId = null;
      nd.childrenIds = [];
    }

    root.bfsDepth = 0;
    const queue = [root];
    while (queue.length > 0) {
      const cur = queue.shift();
      for (const nxtId of adj.get(cur.id) || []) {
        const nxt = state.nodeMap.get(nxtId);
        if (!nxt || nxt.bfsDepth !== -1) continue;
        nxt.bfsDepth = cur.bfsDepth + 1;
        nxt.parentId = cur.id;
        cur.childrenIds.push(nxt.id);
        queue.push(nxt);
      }
    }

    // Attach disconnected components cleanly to root star so every island blooms smoothly
    for (const nd of sorted) {
      if (nd.bfsDepth !== -1) continue;
      nd.bfsDepth = 1;
      nd.parentId = root.id;
      root.childrenIds.push(nd.id);
      const q2 = [nd];
      while (q2.length > 0) {
        const cur = q2.shift();
        for (const nxtId of adj.get(cur.id) || []) {
          const nxt = state.nodeMap.get(nxtId);
          if (!nxt || nxt.bfsDepth !== -1) continue;
          nxt.bfsDepth = cur.bfsDepth + 1;
          nxt.parentId = cur.id;
          cur.childrenIds.push(nxt.id);
          q2.push(nxt);
        }
      }
    }

    // Record semantic parent for LOD ray-extension (methods always extend from their class)
    let maxD = 1;
    for (const nd of nodes) {
      nd.lodParentId = ownerClass.get(nd.id) || nd.parentId || root.id;
      if (nd.bfsDepth > maxD) maxD = nd.bfsDepth;
    }
    state.maxBfsDepth = maxD;
  }

  function applyRadialStarLayout() {
    const root = state.nodeMap.get(state.rootNodeId);
    if (!root) return;

    // Compute subtree weights so dense branches get wider angular sectors (zero tangling)
    const weightMap = new Map();
    function calcWeight(nid) {
      const nd = state.nodeMap.get(nid);
      if (!nd) return 1;
      let w = 1;
      for (const cid of nd.childrenIds) {
        w += calcWeight(cid);
      }
      weightMap.set(nid, w);
      return w;
    }
    calcWeight(root.id);

    root.tx = 0;
    root.ty = 0;

    function placeChildren(nid, aStart, aEnd) {
      const nd = state.nodeMap.get(nid);
      if (!nd || nd.childrenIds.length === 0) return;
      const totalW = nd.childrenIds.reduce((acc, cid) => acc + (weightMap.get(cid) || 1), 0);
      let cursor = aStart;
      nd.childrenIds.forEach((cid, idx) => {
        const child = state.nodeMap.get(cid);
        if (!child) return;
        const w = weightMap.get(cid) || 1;
        const slice = ((aEnd - aStart) * w) / Math.max(1, totalW);
        const mid = cursor + slice * 0.5;
        const ringStep = child.bfsDepth === 1 ? 185 : 150;
        const stagger = (idx % 2 === 0 ? -1 : 1) * 18;
        const radius = child.bfsDepth * ringStep + stagger;
        child.tx = Math.cos(mid) * radius;
        child.ty = Math.sin(mid) * radius;
        placeChildren(cid, cursor, cursor + slice);
        cursor += slice;
      });
    }

    placeChildren(root.id, -Math.PI, Math.PI);

    // Gentle overlap relaxation so dense leaf clusters spread evenly without tangling
    const minDist = 62;
    for (let iter = 0; iter < 6; iter++) {
      for (let i = 0; i < state.nodes.length; i++) {
        const a = state.nodes[i];
        if (a.id === root.id) continue;
        for (let j = i + 1; j < state.nodes.length; j++) {
          const b = state.nodes[j];
          if (b.id === root.id) continue;
          const dx = b.tx - a.tx;
          const dy = b.ty - a.ty;
          const dist2 = dx * dx + dy * dy;
          if (dist2 > 0.01 && dist2 < minDist * minDist) {
            const dist = Math.sqrt(dist2);
            const push = ((minDist - dist) / dist) * 0.42;
            a.tx -= dx * push;
            a.ty -= dy * push;
            b.tx += dx * push;
            b.ty += dy * push;
          }
        }
      }
    }
  }

  function applyHierarchicalTreeLayout() {
    // Clean Left-to-Right Tree: Root Star (col 0) -> Top Hubs/Classes (col 1..k) -> Methods
    const root = state.nodeMap.get(state.rootNodeId);
    if (!root) return;

    const colWidth = 255;
    const rowGap = 38;
    let leafCursor = 0;

    function placeTree(nid, col) {
      const nd = state.nodeMap.get(nid);
      if (!nd) return 0;
      nd.tx = col * colWidth;
      if (nd.childrenIds.length === 0) {
        nd.ty = leafCursor * rowGap;
        leafCursor += 1;
        return nd.ty;
      }
      const ys = nd.childrenIds.map((cid) => placeTree(cid, col + 1));
      nd.ty = (ys[0] + ys[ys.length - 1]) * 0.5;
      return nd.ty;
    }

    placeTree(root.id, 0);

    // Center tree vertically around y=0
    let minY = Infinity, maxY = -Infinity;
    for (const nd of state.nodes) {
      if (nd.ty < minY) minY = nd.ty;
      if (nd.ty > maxY) maxY = nd.ty;
    }
    const midY = (minY + maxY) * 0.5;
    for (const nd of state.nodes) {
      nd.ty -= midY;
    }
  }

  function applyActiveLayout(animate) {
    if (state.nodes.length === 0) return;
    if (state.layoutMode === "tree") {
      applyHierarchicalTreeLayout();
    } else {
      applyRadialStarLayout();
    }
    for (const nd of state.nodes) {
      nd.x = nd.tx;
      nd.y = nd.ty;
    }
    if (state.workspaceOpen) {
      fitGraphToView();
      if (animate) {
        startBloomAnimation();
      } else {
        state.rayWaveActive = false;
        state.rayWaveProgress = 1.0;
        renderGraph2D();
      }
    }
  }

  function initGraphLayout(rawNodes, rawEdges) {
    const n = rawNodes.length;
    const maxPR = Math.max(0.0001, ...rawNodes.map((nd) => nd.pagerank || 0));
    const sortedPR = rawNodes.map((nd) => nd.pagerank || 0).sort((a, b) => b - a);

    state.nodes = rawNodes.map((nd) => {
      const pr = nd.pagerank || 0;
      const prRank = sortedPR.indexOf(pr) / Math.max(1, n);
      const baseR = nd.entity_type === "class" ? 7.0 : nd.entity_type === "function" ? 5.6 : 4.2;
      return {
        ...nd,
        x: 0,
        y: 0,
        tx: 0,
        ty: 0,
        bfsDepth: 0,
        parentId: null,
        lodParentId: null,
        childrenIds: [],
        modKey: getModuleKey(nd.file_path),
        prRank,
        radius: baseR + (pr / maxPR) * 9.0,
      };
    });
    state.nodeMap = new Map(state.nodes.map((nd) => [nd.id, nd]));
    state.edges = rawEdges.filter((e) => state.nodeMap.has(e.source) && state.nodeMap.has(e.target));

    computeStarBfs(state.nodes, state.edges);
    applyActiveLayout(true);
  }

  function startBloomAnimation() {
    if (state.bloomRaf) {
      cancelAnimationFrame(state.bloomRaf);
      state.bloomRaf = null;
    }
    const reducedMotion =
      window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reducedMotion || state.nodes.length === 0) {
      state.rayWaveActive = false;
      state.rayWaveProgress = 1.0;
      renderGraph2D();
      return;
    }

    state.rayWaveStart = performance.now();
    state.rayWaveActive = true;
    state.rayWaveProgress = 0.0;
    const duration = Math.min(4200, 2200 + state.maxBfsDepth * 420);

    function tick(now) {
      const p = Math.max(0, Math.min(1, (now - state.rayWaveStart) / duration));
      state.rayWaveProgress = p;
      renderGraph2D();
      if (p < 1 && state.workspaceOpen) {
        state.bloomRaf = requestAnimationFrame(tick);
      } else {
        state.rayWaveActive = false;
        state.rayWaveProgress = 1.0;
        state.bloomRaf = null;
        renderGraph2D();
      }
    }

    state.bloomRaf = requestAnimationFrame(tick);
  }

  function getZoomSpread() {
    if (state.zoom <= 0.85) return 1.0;
    return Math.min(2.1, 1.0 + (state.zoom - 0.85) * 0.34);
  }

  function getNodeLodAlpha(nd) {
    if (!state.semanticLod) return 1.0;
    if (
      state.layoutMode === "tree" ||
      state.searchText ||
      state.fileFilter ||
      state.onlySubgraph ||
      nd.id === state.rootNodeId ||
      nd.id === state.selectedNodeId ||
      nd.id === state.hoveredNodeId ||
      state.seedIds.has(nd.id) ||
      state.selectedIds.has(nd.id) ||
      state.candidateIds.has(nd.id)
    ) {
      return 1.0;
    }
    if (nd.entity_type === "class" || nd.prRank <= 0.22) return 1.0;
    if (nd.entity_type === "function") {
      if (state.zoom < 0.45) return 0.0;
      if (state.zoom < 0.74) return (state.zoom - 0.45) / 0.29;
      return 1.0;
    }
    if (state.zoom < 0.78) return 0.0;
    if (state.zoom < 1.08) return (state.zoom - 0.78) / 0.30;
    return 1.0;
  }

  function getNodeWaveState(nd) {
    // Returns { rayT, nodeAlpha } for Star -> Rays -> Nodes BFS cascade
    if (!state.rayWaveActive || state.rayWaveProgress >= 1.0) {
      return { rayT: 1.0, nodeAlpha: 1.0 };
    }
    if (nd.bfsDepth <= 0) {
      return { rayT: 1.0, nodeAlpha: Math.min(1.0, state.rayWaveProgress * 6.0) };
    }
    const levels = Math.max(1, state.maxBfsDepth);
    const waveSpan = 1.0 / (levels + 0.5);
    const startT = (nd.bfsDepth - 1) * waveSpan * 0.78;
    const local = (state.rayWaveProgress - startT) / (waveSpan * 1.15);
    const rayT = Math.max(0, Math.min(1, local));
    const nodeAlpha = rayT > 0.78 ? Math.min(1, (rayT - 0.78) / 0.22) : 0;
    return { rayT, nodeAlpha };
  }

  function getNodeDisplayPos(nd, lodA) {
    // When zooming in (LOD 0..1), child node extends outward along a ray from its parent!
    if (lodA < 0.99 && nd.lodParentId && nd.lodParentId !== nd.id) {
      const parent = state.nodeMap.get(nd.lodParentId);
      if (parent) {
        const ease = 1 - Math.pow(1 - lodA, 2);
        return {
          x: parent.x + (nd.x - parent.x) * ease,
          y: parent.y + (nd.y - parent.y) * ease,
        };
      }
    }
    return { x: nd.x, y: nd.y };
  }

  function updateLodBadge() {
    const badge = el("ws-lod-badge");
    if (!badge) return;
    const pct = Math.round(state.zoom * 100);
    const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
    if (state.layoutMode === "tree") {
      badge.textContent = pct + "% · " + tr("lod_tree", "Дерево");
      return;
    }
    if (!state.semanticLod) {
      badge.textContent = pct + "% · " + tr("lod_all", "Все узлы");
      return;
    }
    if (state.zoom < 0.75) {
      badge.textContent = pct + "% · " + tr("lod_hubs", "Обзор");
    } else if (state.zoom <= 1.4) {
      badge.textContent = pct + "% · " + tr("lod_arch", "Рабочий");
    } else {
      badge.textContent = pct + "% · " + tr("lod_details", "Детали");
    }
  }

  function fitGraphToView() {
    if (state.nodes.length === 0) return;
    const visible = state.nodes.filter(isNodeVisible);
    const list = visible.length > 0 ? visible : state.nodes;
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (const nd of list) {
      if (nd.tx < minX) minX = nd.tx;
      if (nd.tx > maxX) maxX = nd.tx;
      if (nd.ty < minY) minY = nd.ty;
      if (nd.ty > maxY) maxY = nd.ty;
    }
    const w = graphCanvas.clientWidth || window.innerWidth;
    const h = graphCanvas.clientHeight || window.innerHeight - 64;
    const gw = Math.max(200, maxX - minX + 240);
    const gh = Math.max(200, maxY - minY + 240);
    state.zoom = Math.max(0.05, Math.min(1.35, Math.min(w / gw, h / gh)));
    state.camX = -(minX + maxX) / 2;
    state.camY = -(minY + maxY) / 2 - 14;
    renderGraph2D();
  }

  function worldToScreen(wx, wy) {
    const w = graphCanvas.clientWidth || window.innerWidth;
    const h = graphCanvas.clientHeight || window.innerHeight - 64;
    const sp = getZoomSpread();
    return {
      x: (wx * sp + state.camX) * state.zoom + w / 2,
      y: (wy * sp + state.camY) * state.zoom + h / 2,
    };
  }

  function screenToWorld(sx, sy) {
    const w = graphCanvas.clientWidth || window.innerWidth;
    const h = graphCanvas.clientHeight || window.innerHeight - 64;
    const sp = getZoomSpread();
    return {
      x: ((sx - w / 2) / state.zoom - state.camX) / sp,
      y: ((sy - h / 2) / state.zoom - state.camY) / sp,
    };
  }

  function isNodeVisible(nd) {
    if (state.hideTests) {
      const fp = (nd.file_path || "").replace(/\\/g, "/");
      if (fp.startsWith("tests/") || fp.startsWith("diploma/") || fp.includes("/tests/")) {
        return false;
      }
    }
    if (state.onlySubgraph && (state.selectedIds.size > 0 || state.seedIds.size > 0)) {
      if (!state.selectedIds.has(nd.id) && !state.seedIds.has(nd.id) && !state.candidateIds.has(nd.id)) {
        return false;
      }
    }
    if (state.fileFilter && nd.file_path !== state.fileFilter) return false;
    if (state.searchText) {
      const q = state.searchText.toLowerCase();
      return nd.id.toLowerCase().includes(q) || nd.qualified_name.toLowerCase().includes(q);
    }
    return true;
  }

  function drawRoundedRect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.lineTo(x + w - r, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + r);
    ctx.lineTo(x + w, y + h - r);
    ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    ctx.lineTo(x + r, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - r);
    ctx.lineTo(x, y + r);
    ctx.quadraticCurveTo(x, y, x + r, y);
    ctx.closePath();
  }

  function boxesOverlap(a, b, pad) {
    return !(
      a.x + a.w + pad < b.x ||
      b.x + b.w + pad < a.x ||
      a.y + a.h + pad < b.y ||
      b.y + b.h + pad < a.y
    );
  }

  function drawArrowHead(ctx, x1, y1, x2, y2, targetR) {
    const dx = x2 - x1;
    const dy = y2 - y1;
    const len = Math.hypot(dx, dy);
    if (len < targetR + 14) return;
    const ux = dx / len;
    const uy = dy / len;
    const tipX = x2 - ux * (targetR + 3);
    const tipY = y2 - uy * (targetR + 3);
    const sz = 5.5;
    ctx.beginPath();
    ctx.moveTo(tipX, tipY);
    ctx.lineTo(tipX - ux * sz - uy * sz * 0.55, tipY - uy * sz + ux * sz * 0.55);
    ctx.lineTo(tipX - ux * sz + uy * sz * 0.55, tipY - uy * sz - ux * sz * 0.55);
    ctx.closePath();
    ctx.fill();
  }

  function renderGraph2D() {
    const dpr = Math.max(2, Math.min(window.devicePixelRatio || 1, 3));
    const w = graphCanvas.clientWidth || window.innerWidth;
    const h = graphCanvas.clientHeight || window.innerHeight - 64;
    if (graphCanvas.width !== Math.floor(w * dpr) || graphCanvas.height !== Math.floor(h * dpr)) {
      resizeGraphCanvas();
    }
    gctx.clearRect(0, 0, w, h);
    updateLodBadge();

    const hasHi = state.selectedIds.size > 0 || state.seedIds.size > 0;
    const colCalls = cssVar("--edge-calls");
    const colInherits = cssVar("--edge-inherits");
    const colContains = cssVar("--edge-contains");
    const cClass = cssVar("--node-class");
    const cMethod = cssVar("--node-method");
    const cFunc = cssVar("--node-function");
    const cSeed = cssVar("--node-seed");
    const cSel = cssVar("--node-selected");
    const cCand = cssVar("--node-candidate");
    const cInk = cssVar("--ink");
    const cGold = cssVar("--gold");
    const cGlass = cssVar("--bg-glass");
    const cLine = cssVar("--line");

    const screenPos = new Map();
    const lodMap = new Map();
    const waveMap = new Map();
    for (const nd of state.nodes) {
      if (!isNodeVisible(nd)) continue;
      const lodA = getNodeLodAlpha(nd);
      if (lodA <= 0.02) continue;
      const disp = getNodeDisplayPos(nd, lodA);
      screenPos.set(nd.id, worldToScreen(disp.x, disp.y));
      lodMap.set(nd.id, lodA);
      waveMap.set(nd.id, getNodeWaveState(nd));
    }

    const radiusScale = Math.max(0.65, Math.min(1.3, Math.pow(state.zoom, 0.4)));

    // Cluster hulls disabled for a clean, distraction-free graph canvas
    if (false && state.layoutMode === "graph" && !state.onlySubgraph && !hasHi) {
      const clusters = new Map();
      for (const nd of state.nodes) {
        const sp = screenPos.get(nd.id);
        if (!sp) continue;
        const parts = String(nd.file_path || "").replace(/\\/g, "/").split("/").filter(Boolean);
        const key = parts.length >= 3 && parts[0] === "src" ? parts[2] : parts[0] || "root";
        if (key === "tests" || key === "diploma") continue;
        if (!clusters.has(key)) clusters.set(key, []);
        clusters.get(key).push(sp);
      }
      gctx.save();
      gctx.font = "600 10.5px Inter, sans-serif";
      gctx.textBaseline = "bottom";
      for (const [cname, pts] of clusters.entries()) {
        if (pts.length < 4) continue;
        let cx = 0;
        let cy = 0;
        for (const p of pts) {
          cx += p.x;
          cy += p.y;
        }
        cx /= pts.length;
        cy /= pts.length;
        let maxR = 28;
        for (const p of pts) {
          const d = Math.hypot(p.x - cx, p.y - cy);
          if (d > maxR) maxR = d;
        }
        const hullR = Math.min(260, maxR + 24);
        gctx.globalAlpha = 0.045;
        gctx.fillStyle = cGold;
        gctx.beginPath();
        gctx.arc(cx, cy, hullR, 0, Math.PI * 2);
        gctx.fill();

        gctx.globalAlpha = 0.22;
        gctx.strokeStyle = cGold;
        gctx.lineWidth = 1;
        gctx.setLineDash([4, 4]);
        gctx.stroke();
        gctx.setLineDash([]);

        gctx.globalAlpha = 0.52;
        gctx.fillStyle = cGold;
        gctx.fillText(cname + " (" + pts.length + ")", cx - 24, cy - hullR + 14);
      }
      gctx.restore();
    }

    // Pass 1A: BFS Star-Rays (always connects every visible node to its nearest visible ancestor — zero floating islands)
    for (const nd of state.nodes) {
      if (!nd.parentId) continue;
      const pb = screenPos.get(nd.id);
      if (!pb) continue;
      let ancId = nd.parentId;
      let pa = screenPos.get(ancId);
      let guard = 0;
      while (!pa && ancId && guard < 12) {
        const ancNode = state.nodeMap.get(ancId);
        ancId = ancNode ? ancNode.parentId : null;
        pa = ancId ? screenPos.get(ancId) : null;
        guard += 1;
      }
      if (!pa && state.rootNodeId && state.rootNodeId !== nd.id) {
        ancId = state.rootNodeId;
        pa = screenPos.get(ancId);
      }
      if (!pa) continue;
      const wv = waveMap.get(nd.id);
      if (!wv || wv.rayT <= 0.01) continue;

      const lodEdge = Math.min(lodMap.get(ancId) || 1.0, lodMap.get(nd.id) || 1.0);
      const ex = pa.x + (pb.x - pa.x) * wv.rayT;
      const ey = pa.y + (pb.y - pa.y) * wv.rayT;

      gctx.lineWidth = state.rayWaveActive && wv.rayT < 0.99 ? 1.85 : 1.05;
      gctx.strokeStyle = state.rayWaveActive && wv.rayT < 0.99 ? cGold : colCalls;
      gctx.globalAlpha = (hasHi ? 0.14 : 0.48) * lodEdge;
      gctx.beginPath();
      gctx.moveTo(pa.x, pa.y);
      gctx.lineTo(ex, ey);
      gctx.stroke();

      // Bright glowing star-tip while ray is shooting outward
      if (state.rayWaveActive && wv.rayT > 0.03 && wv.rayT < 0.98) {
        gctx.globalAlpha = 0.95;
        gctx.fillStyle = cGold;
        gctx.beginPath();
        gctx.arc(ex, ey, 3.2, 0, Math.PI * 2);
        gctx.fill();
      }
    }

    // Pass 1B: Crisp straight semantic edges (calls / inherits / contains_method)
    for (const e of state.edges) {
      if (e.edge_type === "calls" && !state.showCalls) continue;
      if (e.edge_type === "inherits" && !state.showInherits) continue;
      if (e.edge_type === "contains_method" && !state.showContains) continue;

      const pa = screenPos.get(e.source);
      const pb = screenPos.get(e.target);
      if (!pa || !pb) continue;

      const wa = waveMap.get(e.source);
      const wb = waveMap.get(e.target);
      if (!wa || !wb || wa.nodeAlpha <= 0.1 || wb.nodeAlpha <= 0.1) continue;

      const lodEdge = Math.min(lodMap.get(e.source) || 0, lodMap.get(e.target) || 0);
      if (lodEdge <= 0.02) continue;

      const isHi =
        hasHi &&
        (state.selectedIds.has(e.source) || state.seedIds.has(e.source)) &&
        (state.selectedIds.has(e.target) || state.seedIds.has(e.target));

      const isActiveNodeEdge =
        e.source === state.hoveredNodeId ||
        e.target === state.hoveredNodeId ||
        e.source === state.selectedNodeId ||
        e.target === state.selectedNodeId;
      const hasHoverTrace = !hasHi && Boolean(state.hoveredNodeId);

      // In Tree mode, keep non-tree cross-calls subtle so the hierarchy stays ultra-clean
      const targetNode = state.nodeMap.get(e.target);
      const isTreeBranch = targetNode && targetNode.parentId === e.source;

      gctx.lineWidth = isHi || isActiveNodeEdge ? 2.0 : isTreeBranch ? 1.15 : 0.75;
      if (hasHoverTrace && !isActiveNodeEdge) gctx.strokeStyle = cssVar("--edge-dimmed");
      else if (e.edge_type === "inherits") gctx.strokeStyle = colInherits;
      else if (e.edge_type === "calls") gctx.strokeStyle = colCalls;
      else gctx.strokeStyle = colContains;

      const baseA = hasHi
        ? isHi
          ? 0.92
          : 0.07
        : hasHoverTrace
          ? isActiveNodeEdge
            ? 0.95
            : 0.12
          : isActiveNodeEdge
            ? 0.92
            : state.layoutMode === "tree" && !isTreeBranch
              ? 0.16
              : 0.44;
      gctx.globalAlpha = baseA * lodEdge * Math.min(wa.nodeAlpha, wb.nodeAlpha);

      gctx.beginPath();
      gctx.moveTo(pa.x, pa.y);
      gctx.lineTo(pb.x, pb.y);
      gctx.stroke();

      if (isHi || isActiveNodeEdge) {
        gctx.fillStyle = gctx.strokeStyle;
        const tr = (targetNode ? targetNode.radius : 5) * radiusScale;
        drawArrowHead(gctx, pa.x, pa.y, pb.x, pb.y, tr);
      }
    }

    // Pass 2: Luminous Root Star + Crisp Nodes
    const labelCandidates = [];

    for (const nd of state.nodes) {
      const pos = screenPos.get(nd.id);
      if (!pos) continue;
      if (pos.x < -60 || pos.x > w + 60 || pos.y < -60 || pos.y > h + 60) continue;

      const wv = waveMap.get(nd.id);
      if (!wv || wv.nodeAlpha <= 0.02) continue;

      const lodA = lodMap.get(nd.id) || 1.0;
      const isRootStar = nd.id === state.rootNodeId;
      const r = nd.radius * radiusScale * (isRootStar ? 1.25 : 1.0);

      let fill = cMethod;
      if (nd.entity_type === "class") fill = cClass;
      else if (nd.entity_type === "function") fill = cFunc;

      const hm = state.healthMetrics && state.healthMetrics[nd.id];
      if (state.colorMode === "risk" && hm) {
        fill = hm.risk >= 0.65 ? cssVar("--risk-high") : hm.risk >= 0.3 ? cssVar("--risk-med") : cssVar("--risk-low");
      } else if (state.colorMode === "hotspots" && hm) {
        fill = hm.hotspot >= 0.6 ? cssVar("--hotspot-high") : hm.hotspot > 0 ? cssVar("--hotspot-med") : cssVar("--hotspot-low");
      } else if (state.colorMode === "issues" && hm) {
        fill = hm.is_cycle ? cssVar("--risk-high") : hm.is_dead ? cssVar("--issue-node") : cssVar("--hotspot-low");
      }

      let alpha = 0.94 * lodA * wv.nodeAlpha;
      let stroke = null;
      let priority = (nd.pagerank || 0) * 100 + (nd.entity_type === "class" ? 25 : 0) + (isRootStar ? 200 : 0);

      if (hasHi) {
        if (state.seedIds.has(nd.id)) {
          fill = cSeed;
          stroke = cGold;
          alpha = 1.0;
          priority += 500;
        } else if (state.selectedIds.has(nd.id)) {
          fill = cSel;
          alpha = 1.0;
          priority += 400;
        } else if (state.candidateIds.has(nd.id)) {
          fill = cCand;
          alpha = 0.78 * lodA;
          priority += 100;
        } else {
          alpha = 0.14 * lodA;
          priority -= 100;
        }
      }

      const isFocus = nd.id === state.selectedNodeId || nd.id === state.hoveredNodeId;
      if (isFocus) {
        stroke = cGold;
        alpha = 1.0;
        priority += 1000;
      }

      const isLightTheme = document.documentElement.getAttribute("data-theme") === "light";

      // Radiant star-core flare on the primary root star (soft light gold in light theme, zero dark sphere/ring)
      if (isRootStar) {
        const grad = gctx.createRadialGradient(pos.x, pos.y, r * 0.4, pos.x, pos.y, r * (isLightTheme ? 2.8 : 3.8));
        grad.addColorStop(0, isLightTheme ? (cssVar("--root-halo-start") || "rgba(234, 210, 147, 0.32)") : cGold);
        grad.addColorStop(1, cssVar("--root-halo-end"));
        gctx.globalAlpha = (isLightTheme ? 0.28 : 0.42) * alpha;
        gctx.fillStyle = grad;
        gctx.beginPath();
        gctx.arc(pos.x, pos.y, r * (isLightTheme ? 2.8 : 3.8), 0, Math.PI * 2);
        gctx.fill();
      } else if (isFocus || state.seedIds.has(nd.id) || (nd.entity_type === "class" && alpha > 0.5)) {
        gctx.globalAlpha = isFocus ? 0.34 : 0.15 * alpha;
        gctx.fillStyle = fill;
        gctx.beginPath();
        gctx.arc(pos.x, pos.y, r * 1.9, 0, Math.PI * 2);
        gctx.fill();
      }

      gctx.globalAlpha = alpha;
      gctx.fillStyle = fill;
      gctx.beginPath();
      gctx.arc(pos.x, pos.y, r, 0, Math.PI * 2);
      gctx.fill();

      if (stroke || (isRootStar && !isLightTheme)) {
        gctx.lineWidth = isRootStar ? 2.4 : 2.0;
        gctx.strokeStyle = stroke || (isLightTheme ? (cssVar("--root-stroke") || "#d8b45a") : cInk);
        gctx.stroke();
      } else if (isRootStar && isLightTheme) {
        gctx.lineWidth = 1.4;
        gctx.strokeStyle = cssVar("--root-stroke") || "#d8b45a";
        gctx.stroke();
      }

      const wantsLabel =
        isRootStar ||
        isFocus ||
        state.seedIds.has(nd.id) ||
        state.selectedIds.has(nd.id) ||
        state.layoutMode === "tree" ||
        nd.entity_type === "class" ||
        (nd.entity_type === "function" && state.zoom >= 0.72) ||
        state.zoom >= 1.05;

      if (wantsLabel && alpha > 0.35) {
        labelCandidates.push({
          nd,
          pos,
          r,
          alpha,
          priority,
          forceShow: isFocus || isRootStar,
        });
      }
    }

    // Pass 3: Priority-sorted anti-collision labels with pill backdrops
    labelCandidates.sort((a, b) => b.priority - a.priority);
    const placedBoxes = [];
    gctx.font = "500 11px Inter, sans-serif";
    gctx.textBaseline = "middle";

    for (const item of labelCandidates) {
      const label =
        state.labelMode === "human" && item.nd.human_title
          ? item.nd.human_title
          : item.nd.qualified_name || item.nd.name;
      const textW = gctx.measureText(label).width;
      const padX = 6;
      const boxH = 19;
      const boxW = textW + padX * 2;
      const bx = item.pos.x + item.r + 6;
      const by = item.pos.y - boxH / 2;
      const box = { x: bx, y: by, w: boxW, h: boxH };

      if (!item.forceShow && placedBoxes.some((other) => boxesOverlap(box, other, 5))) {
        continue;
      }
      placedBoxes.push(box);

      gctx.globalAlpha = Math.min(0.96, item.alpha);
      gctx.fillStyle = cGlass;
      drawRoundedRect(gctx, bx, by, boxW, boxH, 6);
      gctx.fill();

      gctx.lineWidth = item.forceShow ? 1.2 : 0.75;
      gctx.strokeStyle = item.forceShow ? cGold : cLine;
      gctx.stroke();

      gctx.globalAlpha = item.alpha;
      gctx.fillStyle = item.forceShow ? cGold : cInk;
      gctx.fillText(label, bx + padX, item.pos.y + 0.5);
    }

    gctx.globalAlpha = 1.0;
  }

  function hitTestNode(sx, sy) {
    const radiusScale = Math.max(0.65, Math.min(1.3, Math.pow(state.zoom, 0.4)));

    // Cluster hulls disabled for a clean, distraction-free graph canvas
    if (false && state.layoutMode === "graph" && !state.onlySubgraph && !hasHi) {
      const clusters = new Map();
      for (const nd of state.nodes) {
        const sp = screenPos.get(nd.id);
        if (!sp) continue;
        const parts = String(nd.file_path || "").replace(/\\/g, "/").split("/").filter(Boolean);
        const key = parts.length >= 3 && parts[0] === "src" ? parts[2] : parts[0] || "root";
        if (key === "tests" || key === "diploma") continue;
        if (!clusters.has(key)) clusters.set(key, []);
        clusters.get(key).push(sp);
      }
      gctx.save();
      gctx.font = "600 10.5px Inter, sans-serif";
      gctx.textBaseline = "bottom";
      for (const [cname, pts] of clusters.entries()) {
        if (pts.length < 4) continue;
        let cx = 0;
        let cy = 0;
        for (const p of pts) {
          cx += p.x;
          cy += p.y;
        }
        cx /= pts.length;
        cy /= pts.length;
        let maxR = 28;
        for (const p of pts) {
          const d = Math.hypot(p.x - cx, p.y - cy);
          if (d > maxR) maxR = d;
        }
        const hullR = Math.min(260, maxR + 24);
        gctx.globalAlpha = 0.045;
        gctx.fillStyle = cGold;
        gctx.beginPath();
        gctx.arc(cx, cy, hullR, 0, Math.PI * 2);
        gctx.fill();

        gctx.globalAlpha = 0.22;
        gctx.strokeStyle = cGold;
        gctx.lineWidth = 1;
        gctx.setLineDash([4, 4]);
        gctx.stroke();
        gctx.setLineDash([]);

        gctx.globalAlpha = 0.52;
        gctx.fillStyle = cGold;
        gctx.fillText(cname + " (" + pts.length + ")", cx - 24, cy - hullR + 14);
      }
      gctx.restore();
    }
    for (let i = state.nodes.length - 1; i >= 0; i--) {
      const nd = state.nodes[i];
      const lodA = getNodeLodAlpha(nd);
      if (!isNodeVisible(nd) || lodA <= 0.15) continue;
      const disp = getNodeDisplayPos(nd, lodA);
      const pos = worldToScreen(disp.x, disp.y);
      const r = nd.radius * radiusScale;
      if (Math.hypot(pos.x - sx, pos.y - sy) <= r + 5) return nd;
    }
    return null;
  }

  /* ---- API Integration ---- */
  function syncProjectSelector(projectsData) {
    const sel = el("sel-project");
    if (!sel) return;
    state.projects = projectsData.projects || [];
    state.activeProjectId = projectsData.active_id || null;
    clearChildren(sel);
    const seen = new Set();
    for (const p of state.projects) {
      if (!p) continue;
      if (state.isDesktopApp && (p.name === ".graphrag_desktop" || String(p.path || "").endsWith(".graphrag_desktop")) && p.id !== state.activeProjectId) {
        continue;
      }
      const key = String(p.path || p.name || p.id).toLowerCase();
      if (seen.has(key) && p.id !== state.activeProjectId) continue;
      seen.add(key);
      const opt = document.createElement("option");
      opt.value = p.id;
      const tag = p.source_type === "github" ? "[Git] " : p.source_type === "zip" ? "[ZIP] " : "";
      opt.textContent = tag + p.name;
      sel.appendChild(opt);
    }
    if (state.activeProjectId) {
      sel.value = state.activeProjectId;
    }
    if (typeof renderDesktopRecentProjects === "function") {
      renderDesktopRecentProjects();
    }
  }

  function watchJobStream(jobId) {
    if (!jobId) return;
    if (state.jobStream) {
      state.jobStream.close();
      state.jobStream = null;
    }
    if (state.jobHideTimer) {
      clearTimeout(state.jobHideTimer);
      state.jobHideTimer = null;
    }
    if (state.jobClockTimer) {
      clearInterval(state.jobClockTimer);
      state.jobClockTimer = null;
    }

    const banner = el("job-progress-banner");
    const phaseEl = el("job-banner-phase");
    const pctEl = el("job-banner-pct");
    const countsEl = el("job-banner-counts");
    const barFill = el("job-bar-fill");
    banner.classList.remove("hidden-block");
    phaseEl.textContent = "Запуск индексации...";
    if (pctEl) pctEl.textContent = "8%";
    countsEl.textContent = "0.0s";
    barFill.style.width = "8%";

    let graphLoadedForJob = false;
    let jobPrefixText = "";
    let jobStartPerf = performance.now();
    let jobSyncedFromServer = false;

    const renderLiveClock = () => {
      const sec = Math.max(0, (performance.now() - jobStartPerf) / 1000).toFixed(1);
      countsEl.textContent = jobPrefixText ? jobPrefixText + " · " + sec + "s" : sec + "s";
    };

    const stopLiveClock = () => {
      if (state.jobClockTimer) {
        clearInterval(state.jobClockTimer);
        state.jobClockTimer = null;
      }
    };

    state.jobClockTimer = setInterval(renderLiveClock, 100);

    const es = new EventSource("/api/jobs/" + encodeURIComponent(jobId) + "/stream");
    state.jobStream = es;

    es.onmessage = async (ev) => {
      let data = null;
      try {
        data = JSON.parse(ev.data);
      } catch (_) {
        return;
      }
      if (!data) return;

      if (!jobSyncedFromServer && typeof data.elapsed_sec === "number" && data.elapsed_sec > 0) {
        jobStartPerf = performance.now() - data.elapsed_sec * 1000;
        jobSyncedFromServer = true;
      }

      phaseEl.textContent = data.phase || data.status || "Индексация...";
      if (data.status === "parsing") {
        barFill.style.width = "22%";
        if (pctEl) pctEl.textContent = "22%";
        jobPrefixText = "Парсинг AST";
        renderLiveClock();
      } else if (data.status === "graph_ready") {
        barFill.style.width = "45%";
        if (pctEl) pctEl.textContent = "45%";
        jobPrefixText = data.total_nodes + " узлов · " + data.total_edges + " рёбер";
        renderLiveClock();
        if (!graphLoadedForJob) {
          graphLoadedForJob = true;
          await loadHealthAndGraph();
        }
      } else if (data.status === "embedding") {
        const tot = Math.max(1, data.embedded_total || 1);
        const pct = Math.min(98, 45 + Math.round(((data.embedded_done || 0) / tot) * 53));
        barFill.style.width = pct + "%";
        if (pctEl) pctEl.textContent = pct + "%";
        jobPrefixText = (data.embedded_done || 0) + "/" + tot + " emb";
        renderLiveClock();
        if (!graphLoadedForJob && (data.total_nodes || 0) > 0) {
          graphLoadedForJob = true;
          await loadHealthAndGraph();
        }
      } else if (data.status === "completed") {
        stopLiveClock();
        barFill.style.width = "100%";
        if (pctEl) pctEl.textContent = "100%";
        countsEl.textContent =
          data.total_nodes + " узлов · " + (data.embedded_done || 0) + " emb · " + (data.elapsed_sec || 0) + "s";
        es.close();
        state.jobStream = null;
        await loadHealthAndGraph();
        state.jobHideTimer = setTimeout(() => {
          banner.classList.add("hidden-block");
        }, 4500);
      } else if (data.status === "failed" || data.status === "not_found") {
        stopLiveClock();
        barFill.style.width = "100%";
        if (pctEl) pctEl.textContent = "!";
        phaseEl.textContent = "Ошибка: " + (data.error || "задача не найдена");
        countsEl.textContent = "";
        es.close();
        state.jobStream = null;
      }
    };

    es.onerror = () => {
      stopLiveClock();
      es.close();
      state.jobStream = null;
    };
  }

  async function loadHealthAndGraph(includeIds) {
    let graphUrl =
      "/api/graph?top_n=" +
      encodeURIComponent(String(state.topN)) +
      "&lang=" +
      encodeURIComponent(state.lang || "ru");
    if (includeIds && includeIds.length > 0) {
      graphUrl += "&include_ids=" + encodeURIComponent(includeIds.join(","));
    }
    const [hResp, gResp, pResp] = await Promise.all([
      fetch("/api/health"),
      fetch(graphUrl),
      fetch("/api/projects"),
    ]);
    try {
      const gitResp = await fetch("/api/git/head");
      if (gitResp.ok) {
        const gd = await gitResp.json();
        state.branch = gd.branch || "local";
        state.shortSha = gd.short_sha || "";
        state.dirtyFiles = new Set((gd.dirty_files || []).map((p) => String(p).replace(/\\/g, "/")));
        const bPill = el("ws-branch-pill");
        if (bPill) {
          const bLabel = "@" + state.branch + (state.shortSha ? "/" + state.shortSha : "");
          bPill.textContent = bLabel;
          bPill.classList.remove("hidden-block");
          if (el("ws-sb-repo")) el("ws-sb-repo").textContent = "Repo: " + bLabel;
        }
      }
    } catch (_) {
      /* ignore git head probe */
    }
    const health = await hResp.json();
    const graph = await gResp.json();
    const projectsData = await pResp.json();

    if (el("ws-sb-indexer")) {
      el("ws-sb-indexer").textContent = "Indexer: " + (health.status === "ok" ? "Fresh" : (health.status || "Idle"));
    }
    if (el("ws-sb-scope")) {
      const nCount = graph.total_nodes_unfiltered ?? (graph.nodes ? graph.nodes.length : 0);
      const eCount = graph.total_edges_unfiltered ?? (graph.edges ? graph.edges.length : 0);
      el("ws-sb-scope").textContent = "Scope: " + nCount + " nodes · " + eCount + " edges";
    }
    if (el("ws-sb-account")) {
      el("ws-sb-account").textContent = state.currentUser
        ? (state.currentUser.email || state.currentUser.name) + " · " + String(state.currentUser.plan || "free").toUpperCase()
        : "Local · Zero-Code-Upload";
    }

    syncProjectSelector(projectsData);
    state.defaultProvider = health.default_provider || "gemini";
    state.activeProjectId = health.project_id || state.activeProjectId;
    state.activeProjectSource = health.source_type || "local";
    state.activeRepoPath = health.repo_path || "";
    if (el("ws-sb-byok")) {
      const spent = Number(health.byok_spent_usd || 0).toFixed(2);
      const cap = Number(health.byok_cap_usd || 10).toFixed(2);
      el("ws-sb-byok").textContent = "BYOK: $" + spent + " / $" + cap;
    }
    if (el("ws-bridge-detail")) {
      const dirtyN = state.dirtyFiles ? state.dirtyFiles.size : 0;
      el("ws-bridge-detail").textContent =
        dirtyN > 0
          ? "Stale (+" + dirtyN + " изменённых файлов)"
          : "Индекс актуален · " + (health.default_provider || "hash");
    }
    const repoEl = el("hero-repo-name");
    if (repoEl) repoEl.textContent = health.repo_name || "repository";

    const watchChk = el("chk-watch-project");
    const watchRow = el("watch-toggle-row");
    if (watchChk && watchRow) {
      watchChk.checked = Boolean(health.watching);
      watchChk.disabled = state.activeProjectSource !== "local";
      watchRow.style.opacity = state.activeProjectSource === "local" ? "1" : "0.5";
    }

    const s = graph.summary || {};
    const nodesTotal = s.nodes_total || 0;
    const edgesTotal = s.edges_total || 0;
    const exactEdges = (s.edges_by_confidence && s.edges_by_confidence.exact) || 0;
    const exactPct = edgesTotal > 0 ? Math.round((exactEdges / edgesTotal) * 100) : 100;

    if (el("hero-stat-nodes")) el("hero-stat-nodes").textContent = String(nodesTotal);
    if (el("hero-stat-edges")) el("hero-stat-edges").textContent = String(edgesTotal);
    if (el("hero-stat-exact")) el("hero-stat-exact").textContent = exactPct + "%";

    const capBadge = el("graph-cap-badge");
    if (capBadge) {
      const unfiltered = graph.total_nodes_unfiltered || nodesTotal;
      if (unfiltered > graph.nodes.length) {
        const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
        capBadge.textContent =
          tr("cap_shown", "Показано") +
          " " +
          graph.nodes.length +
          " " +
          tr("cap_of", "из") +
          " " +
          unfiltered +
          " " +
          tr("cap_nodes", "узлов");
        capBadge.classList.remove("hidden-block");
      } else {
        capBadge.classList.add("hidden-block");
      }
    }

    const files = Array.from(new Set(graph.nodes.map((nd) => nd.file_path))).sort();
    const fileSel = el("sel-file-filter");
    clearChildren(fileSel);
    const optAll = document.createElement("option");
    optAll.value = "";
    optAll.textContent = "Все файлы (" + files.length + ")";
    fileSel.appendChild(optAll);
    for (const fp of files) {
      const opt = document.createElement("option");
      opt.value = fp;
      opt.textContent = fp;
      fileSel.appendChild(opt);
    }
    if (state.fileFilter && !files.includes(state.fileFilter)) {
      state.fileFilter = "";
    }
    fileSel.value = state.fileFilter;

    initGraphLayout(graph.nodes, graph.edges);

    if (
      health.latest_job &&
      !state.jobStream &&
      ["queued", "parsing", "graph_ready", "embedding"].includes(health.latest_job.status)
    ) {
      watchJobStream(health.latest_job.job_id);
    }
  }

  async function loadModels() {
    const resp = await fetch("/api/models");
    const data = await resp.json();
    state.models = (data.models || []).filter((m) => m.kind === "embedding");

    const providers = Array.from(new Set(state.models.map((m) => m.provider)));
    const provSel = el("sel-provider");
    clearChildren(provSel);
    for (const p of providers) {
      const opt = document.createElement("option");
      opt.value = p;
      opt.textContent = p;
      provSel.appendChild(opt);
    }
    if (providers.includes(state.defaultProvider)) {
      provSel.value = state.defaultProvider;
    }
    syncModelOptions();
  }

  function syncModelOptions() {
    const prov = el("sel-provider").value;
    const modSel = el("sel-model");
    clearChildren(modSel);
    for (const m of state.models.filter((item) => item.provider === prov)) {
      const opt = document.createElement("option");
      opt.value = m.model;
      opt.textContent = m.recommended ? m.model + " ★" : m.model;
      modSel.appendChild(opt);
    }
  }

  function renderChipList(container, items) {
    clearChildren(container);
    if (!items || items.length === 0) {
      const empty = document.createElement("div");
      empty.className = "field-label";
      empty.textContent = "Нет связей";
      container.appendChild(empty);
      return;
    }
    for (const nid of items) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "node-chip";
      btn.textContent = nid;
      btn.addEventListener("click", () => inspectNode(nid));
      container.appendChild(btn);
    }
  }

  function updateRightBackBtn() {
    const btn = el("btn-back-right");
    if (btn) btn.classList.toggle("hidden-block", state.drawerHistory.length === 0 && !state.cameFromFiles);
  }

  function updateGraphFocusPill(label) {
    const pill = el("graph-focus-pill");
    const lbl = el("graph-focus-label");
    if (!pill || !lbl) return;
    if (!label) {
      pill.classList.add("hidden");
      lbl.textContent = "";
      return;
    }
    const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
    lbl.textContent = tr("graph_focused_prefix", "Фокус:") + " " + label;
    pill.classList.remove("hidden");
  }

  function clearGraphFocus() {
    state.selectedNodeId = null;
    state.seedIds.clear();
    state.selectedIds.clear();
    state.candidateIds.clear();
    updateGraphFocusPill(null);
    renderGraph2D();
  }

  function focusCameraOnNode(nodeId) {
    const nd = state.nodeMap.get(nodeId);
    if (!nd) return;
    if (state.zoom < 0.75) state.zoom = 0.85;
    const sp = getZoomSpread();
    const dr = el("drawer-right");
    const offsetPx = dr && !dr.classList.contains("closed")
      ? (dr.classList.contains("drawer-side-left") ? 190 : -190)
      : 0;
    state.camX = -(nd.tx * sp) + offsetPx / state.zoom;
    state.camY = -(nd.ty * sp);
  }

  function ensureNodeInGraph(nd, callers, callees) {
    if (!nd || !nd.id) return null;
    const existing = state.nodeMap.get(nd.id);
    if (existing) return existing;
    const neighborIds = []
      .concat(callers || [])
      .concat(callees || [])
      .filter((id) => state.nodeMap.has(id));
    let anchor = neighborIds.length > 0 ? state.nodeMap.get(neighborIds[0]) : null;
    if (!anchor && nd.file_path) {
      anchor = state.nodes.find((n) => n.file_path === nd.file_path) || null;
    }
    if (!anchor && state.rootNodeId) {
      anchor = state.nodeMap.get(state.rootNodeId) || null;
    }
    const angle = (state.nodes.length * 2.39996) % (Math.PI * 2);
    const dist = anchor ? 95 : 140;
    const ax = anchor ? anchor.tx : 0;
    const ay = anchor ? anchor.ty : 0;
    const gx = ax + Math.cos(angle) * dist;
    const gy = ay + Math.sin(angle) * dist;
    const injected = {
      id: nd.id,
      name: nd.name || nd.qualified_name || nd.id,
      qualified_name: nd.qualified_name || nd.id,
      entity_type: nd.entity_type || "class",
      file_path: nd.file_path || "",
      lineno: nd.lineno || 0,
      pagerank: nd.pagerank || 0,
      prRank: 0.1,
      bfsDepth: anchor ? (anchor.bfsDepth || 0) + 1 : 1,
      parentId: anchor ? anchor.id : state.rootNodeId || null,
      lodParentId: anchor ? anchor.id : state.rootNodeId || null,
      human_title: nd.human_title || nd.qualified_name || nd.id,
      human_summary: nd.human_summary || "",
      x: gx,
      y: gy,
      tx: gx,
      ty: gy,
      radius: 9,
      _injected: true,
    };
    state.nodes.push(injected);
    state.nodeMap.set(injected.id, injected);
    for (const cid of callers || []) {
      if (state.nodeMap.has(cid)) {
        state.edges.push({ source: cid, target: injected.id, edge_type: "calls" });
      }
    }
    for (const cid of callees || []) {
      if (state.nodeMap.has(cid)) {
        state.edges.push({ source: injected.id, target: cid, edge_type: "calls" });
      }
    }
    return injected;
  }

  async function inspectNode(nodeId, fromBack = false) {
    if (!fromBack && state.currentRightView && (state.currentRightView.type !== "node" || state.currentRightView.nodeId !== nodeId)) {
      state.drawerHistory.push(state.currentRightView);
      if (state.drawerHistory.length > 10) state.drawerHistory.shift();
    }
    state.currentRightView = { type: "node", nodeId };
    updateRightBackBtn();
    const dr = el("drawer-right");
    const cameFromLeft = dr.classList.contains("drawer-side-left") ||
      state.drawerHistory.some((h) => h.type === "health" || h.type === "brief");
    dr.classList.toggle("drawer-side-left", cameFromLeft);
    dr.classList.remove("wide");
    if (el("btn-brief-copy")) el("btn-brief-copy").classList.add("hidden-block");
    state.selectedNodeId = nodeId;
    state.seedIds = new Set([nodeId]);
    openRightDrawer(true);
    focusCameraOnNode(nodeId);
    renderGraph2D();

    const resp = await fetch(
      "/api/node?node_id=" + encodeURIComponent(nodeId) + "&lang=" + encodeURIComponent(state.lang || "ru")
    );
    if (!resp.ok) return;
    const data = await resp.json();
    const nd = data.node;
    const impact = (data.impact && data.impact.matches && data.impact.matches[0]) || null;
    const callersList = impact ? impact.upstream_callers : nd.callers || [];
    const calleesList = impact ? impact.downstream_callees : nd.callees || [];
    const wasMissing = !state.nodeMap.has(nd.id);
    ensureNodeInGraph(nd, callersList, calleesList);
    if (wasMissing) {
      focusCameraOnNode(nd.id);
      renderGraph2D();
    }

    const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
    const labelText =
      state.labelMode === "human" && nd.human_title
        ? nd.human_title
        : nd.qualified_name + " · " + nd.entity_type;
    el("insp-title").textContent = labelText;
    updateGraphFocusPill(nd.human_title || nd.qualified_name || nodeId);
    el("insp-human-title").textContent = nd.human_title || nd.qualified_name;
    el("insp-human-summary").textContent = nd.human_summary || "";
    const driftEl = el("insp-head-drift");
    if (driftEl) {
      const normFp = String(nd.file_path || "").replace(/\\/g, "/");
      const isDirty = Boolean(state.dirtyFiles && state.dirtyFiles.has(normFp));
      driftEl.classList.toggle("hidden-block", !isDirty);
    }
    const metaEl = el("insp-meta");
    while (metaEl.firstChild) metaEl.removeChild(metaEl.firstChild);
    const hasAst = (nd.callers && nd.callers.length > 0) || (nd.callees && nd.callees.length > 0) || nd.lineno > 0;
    const rawProv = String(nd.provenance || (hasAst ? "EXTRACTED" : "INFERRED")).toUpperCase();
    const provGlyphMap = { EXTRACTED: "●", INFERRED: "○", AMBIGUOUS: "▲", UNKNOWN: "◌" };
    const prov = provGlyphMap[rawProv] ? rawProv : "EXTRACTED";
    const provSpan = document.createElement("span");
    provSpan.className = "provenance-badge " + (prov === "EXTRACTED" ? "provenance-extracted" : "provenance-inferred");
    provSpan.textContent = provGlyphMap[prov] + " " + prov;
    const receiptText =
      nd.file_path +
      ":" +
      nd.lineno +
      (nd.end_lineno ? "-" + nd.end_lineno : "") +
      (state.shortSha ? " @" + state.shortSha : "");
    const receiptBtn = document.createElement("button");
    receiptBtn.type = "button";
    receiptBtn.className = "receipt-link";
    receiptBtn.title = "Открыть код и скопировать квитанцию";
    receiptBtn.textContent = receiptText;
    receiptBtn.addEventListener("click", () => {
      el("insp-code").classList.remove("hidden-block");
      if (navigator.clipboard) navigator.clipboard.writeText(receiptText).catch(() => {});
    });
    if (el("insp-ai-pre")) {
      const callersTxt = (callersList || []).slice(0, 8).map((c) => (typeof c === "string" ? c : c.node_id || c.id || "")).join(", ");
      el("insp-ai-pre").textContent =
        "Symbol: " +
        (nd.qualified_name || nd.name || nodeId) +
        "\nReceipt: " +
        receiptText +
        "\nProvenance: " +
        prov +
        "\nSignature: " +
        (nd.signature || "—") +
        (callersTxt ? "\nCallers: " + callersTxt : "");
    }
    if (el("btn-open-in-ide")) {
      const rel = String(nd.file_path || "").replace(/\\/g, "/").replace(/^\//, "");
      const line = nd.lineno || 1;
      el("btn-open-in-ide").onclick = async () => {
        if (!rel) return;
        const preferredIde = localStorage.getItem("graphrag_default_ide") || "auto";
        const overrideExe = localStorage.getItem("graphrag_ide_override") || "";
        try {
          const resp = await fetch("/api/system/open-in-ide", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              file_path: rel,
              line,
              preferred_ide: preferredIde,
              override_exe: overrideExe || null,
            }),
          });
          if (resp.ok) {
            const res = await resp.json();
            if (res.method === "uri" && res.uri) {
              window.open(res.uri, "_blank");
              return;
            }
            if (res.method === "cli") return;
            if (res.fallback_text && navigator.clipboard) {
              await navigator.clipboard.writeText(res.fallback_text);
            }
          }
        } catch (_) {
          const absBase = String(state.activeRepoPath || "").replace(/\\/g, "/").replace(/\/$/, "");
          if (absBase) window.open("vscode://file/" + absBase + "/" + rel + ":" + line, "_blank");
        }
      };
    }
    const metaRest = document.createElement("span");
    metaRest.textContent = " · " + nd.qualified_name + " · PR " + nd.pagerank;
    metaEl.appendChild(provSpan);
    metaEl.appendChild(document.createTextNode(" "));
    metaEl.appendChild(receiptBtn);
    metaEl.appendChild(metaRest);
    el("insp-code").textContent = nd.code || "";
    const extraSt = el("insp-extra-status");
    if (extraSt) extraSt.classList.add("hidden-block");
    const testsPre = el("insp-tests-code");
    if (testsPre) testsPre.classList.add("hidden-block");

    const showCodeNow = state.labelMode === "code";
    el("insp-code").classList.toggle("hidden-block", !showCodeNow);
    el("btn-toggle-code").textContent = tr(showCodeNow ? "btn_hide_code" : "btn_show_code", "Показать исходный код");

    el("insp-brief-block").classList.add("hidden-block");
    el("insp-health-block").classList.add("hidden-block");
    el("insp-flow-block").classList.add("hidden-block");
    el("insp-node-block").classList.remove("hidden-block");

    renderChipList(el("insp-callers"), impact ? impact.upstream_callers : nd.callers || []);
    renderChipList(el("insp-callees"), impact ? impact.downstream_callees : nd.callees || []);
  }

  async function runIndex(e) {
    e.preventDefault();
    const btn = el("btn-reindex");
    const st = el("index-status");
    btn.disabled = true;
    const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
    st.textContent = tr("status_indexing", "Indexing...");
    st.classList.remove("hidden-block");
    try {
      const resp = await fetch("/api/index", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          provider: el("sel-provider").value,
          model: el("sel-model").value,
          api_key: el("inp-api-key").value.trim() || null,
          force: false,
          async_mode: true,
        }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        const msg = humanizeApiError(resp.status, data.detail);
        st.textContent = msg;
        showToast(msg, "error");
        return;
      }
      if (data.job_id) {
        st.textContent = "Запущена фоновая индексация (" + data.job_id + ")";
        watchJobStream(data.job_id);
      } else {
        st.textContent =
          "Готово: " + data.total_nodes + " узлов (" + data.newly_embedded + " новых) · " + data.elapsed_sec + "s";
        await loadHealthAndGraph();
      }
    } catch (err) {
      st.textContent = "Ошибка: " + String(err);
    } finally {
      btn.disabled = false;
    }
  }

  function renderFlowSteps(flowData) {
    const list = el("flow-steps-list");
    clearChildren(list);
    el("flow-title").textContent = flowData.title || "Сценарий работы";
    for (const st of flowData.steps || []) {
      const card = document.createElement("div");
      card.className = "flow-step-card";

      const num = document.createElement("span");
      num.className = "flow-step-num";
      num.textContent = String(st.step || "");

      const body = document.createElement("div");
      body.className = "flow-step-body";

      const lbl = document.createElement("div");
      lbl.className = "flow-step-label";
      lbl.textContent = st.label || "";

      const desc = document.createElement("div");
      desc.className = "flow-step-desc";
      desc.textContent = st.description || "";

      body.appendChild(lbl);
      if (st.description) body.appendChild(desc);
      card.appendChild(num);
      card.appendChild(body);
      list.appendChild(card);
    }
    el("insp-flow-block").classList.remove("hidden-block");
    el("insp-node-block").classList.add("hidden-block");
    el("insp-results-block").classList.add("hidden-block");
    el("insp-title").textContent = "Бизнес-сценарий";
  }

  async function runQuery(e) {
    e.preventDefault();
    const qText = el("txt-query").value.trim();
    if (!qText) return;

    const btn = el("btn-run-query");
    const meta = el("spotlight-meta");
    btn.disabled = true;
    meta.textContent =
      state.layoutMode === "schema"
        ? "Строим схему..."
        : state.searchMode === "flow"
          ? "Собираем пошаговый сценарий..."
          : "Поиск по топологии графа...";
    meta.classList.remove("hidden-block");
    try {
      if (state.layoutMode === "schema") {
        await loadAndRenderDiagram(qText);
        meta.classList.add("hidden-block");
        return;
      }
      if (state.searchMode === "flow") {
        const resp = await fetch("/api/flow", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            query: qText,
            provider: el("sel-provider").value,
            model: el("sel-model").value,
            api_key: el("inp-api-key").value.trim() || null,
            lang: state.lang || "ru",
            hops: Number(el("inp-hops").value) || 1,
            max_nodes: Number(el("inp-max-nodes").value) || 7,
            generate: el("chk-generate").checked,
          }),
        });
        const data = await resp.json();
        if (!resp.ok) {
          const msg = humanizeApiError(resp.status, data.detail);
          meta.textContent = msg;
          showToast(msg, "error");
          return;
        }
        state.seedIds = new Set((data.seed_nodes || []).map((s) => s[0]));
        state.selectedIds = new Set(data.selected_nodes || []);
        state.candidateIds = new Set(data.candidate_nodes || []);

        const matchedAll = Array.from(new Set([...state.seedIds, ...state.selectedIds, ...state.candidateIds]));
        const missingFromCanvas = matchedAll.some((nid) => !state.nodeMap.has(nid));
        if (missingFromCanvas && matchedAll.length > 0) {
          await loadHealthAndGraph(matchedAll);
        } else {
          renderGraph2D();
        }
        meta.textContent =
          "Сценарий: " + (data.steps ? data.steps.length : 0) + " шагов (без имён кода) · " + data.elapsed_sec + "s";
        renderFlowSteps(data);
        openRightDrawer(true);
        return;
      }

      const resp = await fetch("/api/query", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          query: qText,
          provider: el("sel-provider").value,
          model: el("sel-model").value,
          api_key: el("inp-api-key").value.trim() || null,
          hops: Number(el("inp-hops").value) || 1,
          max_nodes: Number(el("inp-max-nodes").value) || 8,
          alpha: Math.max(0, Math.min(1, (Number(el("inp-alpha").value) || 70) / 100)),
          generate: el("chk-generate").checked,
        }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        const msg = humanizeApiError(resp.status, data.detail);
        meta.textContent = msg;
        showToast(msg, "error");
        return;
      }

      state.seedIds = new Set((data.seed_nodes || []).map((s) => s[0]));
      state.selectedIds = new Set(data.selected_nodes || []);
      state.candidateIds = new Set(data.candidate_nodes || []);

      const matchedAll = Array.from(new Set([...state.seedIds, ...state.selectedIds, ...state.candidateIds]));
      const missingFromCanvas = matchedAll.some((nid) => !state.nodeMap.has(nid));
      if (missingFromCanvas && matchedAll.length > 0) {
        await loadHealthAndGraph(matchedAll);
      } else {
        renderGraph2D();
      }

      meta.textContent =
        "Отобрано: " + data.selected_nodes.length + " узлов · Сжатие " +
        data.compression_ratio + "× (-" + data.savings_pct + "%) · " + data.elapsed_sec + "s";

      el("insp-brief-block").classList.add("hidden-block");
      el("insp-health-block").classList.add("hidden-block");
      el("insp-flow-block").classList.add("hidden-block");
      el("insp-results-block").classList.remove("hidden-block");
      renderChipList(el("query-selected-list"), data.selected_nodes || []);
      if (data.llm_answer) {
        el("query-answer-wrap").classList.remove("hidden-block");
        el("query-answer").textContent = data.llm_answer;
      } else {
        el("query-answer-wrap").classList.add("hidden-block");
      }
      openRightDrawer(true);
    } catch (err) {
      meta.textContent = "Ошибка: " + String(err);
    } finally {
      btn.disabled = false;
    }
  }

  /* ---- Boot ---- */
  document.addEventListener("DOMContentLoaded", async () => {
    const isDesktopApp = false;
    state.isDesktopApp = isDesktopApp;
    applyTheme(localStorage.getItem("graphrag_theme") || "dark");
    initScrollChoreography();

    const isMobileViewport = window.innerWidth <= 768;
    const liquidGold =
      !isDesktopApp && !isMobileViewport && el("gold-gl-canvas") && window.LiquidGoldGL
        ? new window.LiquidGoldGL(el("gold-gl-canvas"))
        : null;
    if (liquidGold) liquidGold.start();
    const livingWeb = !isDesktopApp && el("hero-canvas") && window.LivingWebCanvas ? new window.LivingWebCanvas(el("hero-canvas")) : null;
    if (livingWeb) livingWeb.start();
    function renderDesktopRecentProjects() {
      const list = el("wlc-recent-list");
      if (!list) return;
      clearChildren(list);
      const seenKeys = new Set();
      const realProjects = (state.projects || []).filter((p) => {
        if (!p || p.name === ".graphrag_desktop" || String(p.path || "").endsWith(".graphrag_desktop")) return false;
        const key = String(p.path || p.name || p.id).toLowerCase();
        if (seenKeys.has(key)) return false;
        seenKeys.add(key);
        return true;
      });
      if (realProjects.length === 0) {
        const empty = document.createElement("div");
        empty.className = "wlc-recent-empty";
        empty.textContent = window.GraphRAGI18n
          ? window.GraphRAGI18n.t("wlc_no_recent", state.lang)
          : "Недавних проектов пока нет. Откройте папку с кодом (Ctrl+O), чтобы построить граф.";
        list.appendChild(empty);
        return;
      }
      for (const p of realProjects) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "wlc-recent-item";
        const left = document.createElement("div");
        const nameEl = document.createElement("div");
        nameEl.className = "wlc-recent-name";
        nameEl.textContent = p.name || p.id;
        const pathEl = document.createElement("div");
        pathEl.className = "wlc-recent-path";
        pathEl.textContent = (p.branch ? "@" + p.branch + " · " : "") + (p.path || p.source_type || "");
        left.appendChild(nameEl);
        left.appendChild(pathEl);
        const right = document.createElement("span");
        right.style.fontSize = "11.5px";
        right.style.color = "var(--text-2)";
        right.textContent = p.status || "Ready →";
        btn.appendChild(left);
        btn.appendChild(right);
        btn.addEventListener("click", async () => {
          btn.disabled = true;
          try {
            const resp = await fetch("/api/projects/" + encodeURIComponent(p.id) + "/activate", { method: "POST" });
            if (resp.ok) {
              try { localStorage.setItem("graphrag_last_project_id", p.id); } catch (_) {}
              state.selectedNodeId = null;
              state.drawerHistory = [];
              state.currentRightView = null;
              state.cameFromFiles = false;
              state.seedIds.clear();
              state.selectedIds.clear();
              state.candidateIds.clear();
              closeAllWorkspacePanels(null);
              state.desktopProjectEntered = true;
              state.desktopHasEnteredOnce = true;
              updateDesktopOnboarding();
              await loadHealthAndGraph();
              if (el("chk-wlc-mcp") && el("chk-wlc-mcp").checked) {
                el("chk-wlc-mcp").checked = false;
                el("btn-open-mcp-modal")?.click();
              }
            }
          } finally {
            btn.disabled = false;
          }
        });
        list.appendChild(btn);
      }
    }

    function updateDesktopOnboarding() {
      if (!state.isDesktopApp) return;
      const welcome = el("desktop-welcome");
      const stepAuth = el("welcome-step-auth");
      const stepProj = el("welcome-step-projects");
      if (!welcome) return;

      if (state.desktopProjectEntered) {
        document.body.classList.remove("desktop-onboarding");
        welcome.classList.add("hidden-view");
        if (!state.workspaceOpen) toggleWorkspace(true, livingWeb, liquidGold);
        return;
      }

      document.body.classList.add("desktop-onboarding");
      if (state.workspaceOpen) toggleWorkspace(false, livingWeb, liquidGold);
      if (el("landing-story")) el("landing-story").classList.add("hidden-view");
      welcome.classList.remove("hidden-view");

      const hasAuthOrGuest = Boolean(state.currentUser || state.desktopGuestMode);
      if (stepAuth) stepAuth.classList.toggle("hidden-block", hasAuthOrGuest);
      if (stepProj) stepProj.classList.toggle("hidden-block", !hasAuthOrGuest);
      if (el("btn-wlc-return-ws")) {
        el("btn-wlc-return-ws").classList.toggle("hidden-block", !state.desktopHasEnteredOnce);
      }
      if (hasAuthOrGuest) {
        renderDesktopRecentProjects();
      }
    }

    function setWlcStatus(msg, isError) {
      const st = el("wlc-action-status");
      if (!st) return;
      if (!msg) {
        st.classList.add("hidden-block");
        st.textContent = "";
        return;
      }
      st.textContent = msg;
      st.classList.toggle("error-line", Boolean(isError));
      st.classList.remove("hidden-block");
    }

    async function enterDesktopProjectFromResp(resp) {
      const data = await resp.json();
      if (!resp.ok) {
        throw new Error(humanizeApiError(resp.status, data.detail));
      }
      state.seedIds.clear();
      state.selectedIds.clear();
      state.candidateIds.clear();
      state.selectedNodeId = null;
      state.drawerHistory = [];
      state.currentRightView = null;
      state.cameFromFiles = false;
      closeAllWorkspacePanels(null);
      state.desktopProjectEntered = true;
      state.desktopHasEnteredOnce = true;
      updateDesktopOnboarding();
      await loadHealthAndGraph();
      if (state.activeProjectId) {
        try { localStorage.setItem("graphrag_last_project_id", state.activeProjectId); } catch (_) {}
      }
      if (el("chk-wlc-mcp") && el("chk-wlc-mcp").checked) {
        el("chk-wlc-mcp").checked = false;
        el("btn-open-mcp-modal")?.click();
      }
      if (data.job_id) watchJobStream(data.job_id);
    }

    if (isDesktopApp) {
      document.body.classList.add("desktop-app");
      if (el("topbar-mode-badge")) el("topbar-mode-badge").classList.remove("hidden-block");
      if (el("btn-ws-switch-project")) el("btn-ws-switch-project").classList.remove("hidden-block");
      if (el("btn-toggle-workspace")) el("btn-toggle-workspace").classList.add("hidden-block");
      if (el("desktop-win-controls")) el("desktop-win-controls").classList.remove("hidden-block");
      const winApi =
        window.__TAURI__ && window.__TAURI__.window && typeof window.__TAURI__.window.getCurrentWindow === "function"
          ? window.__TAURI__.window.getCurrentWindow()
          : null;
      const tauriInvoke = (cmd) => {
        if (window.__TAURI_INTERNALS__ && typeof window.__TAURI_INTERNALS__.invoke === "function") {
          return window.__TAURI_INTERNALS__.invoke(cmd).catch(() => {});
        }
        return Promise.resolve();
      };
      if (el("btn-win-min")) {
        el("btn-win-min").addEventListener("click", () => {
          if (winApi && typeof winApi.minimize === "function") return winApi.minimize().catch(() => tauriInvoke("win_minimize"));
          return tauriInvoke("win_minimize");
        });
      }
      if (el("btn-win-max")) {
        const syncMaxIcon = async () => {
          if (!winApi || typeof winApi.isMaximized !== "function") return;
          try {
            const isMax = await winApi.isMaximized();
            if (el("icon-win-max")) el("icon-win-max").classList.toggle("hidden-block", isMax);
            if (el("icon-win-restore")) el("icon-win-restore").classList.toggle("hidden-block", !isMax);
          } catch (_) {}
        };
        el("btn-win-max").addEventListener("click", async () => {
          if (winApi && typeof winApi.toggleMaximize === "function") {
            try {
              await winApi.toggleMaximize();
              await syncMaxIcon();
              return;
            } catch (_) {}
          }
          await tauriInvoke("win_toggle_max");
        });
        window.addEventListener("resize", () => { setTimeout(syncMaxIcon, 40); });
      }
      if (el("btn-wlc-return-ws")) {
        el("btn-wlc-return-ws").addEventListener("click", () => {
          state.desktopProjectEntered = true;
          updateDesktopOnboarding();
        });
      }
      if (el("btn-win-close")) {
        el("btn-win-close").addEventListener("click", () => {
          if (winApi && typeof winApi.close === "function") return winApi.close().catch(() => tauriInvoke("win_close"));
          return tauriInvoke("win_close");
        });
      }

      if (el("btn-wlc-login")) {
        el("btn-wlc-login").addEventListener("click", () => {
          document.querySelector('.auth-tab[data-auth-tab="login"]')?.click();
          el("auth-modal")?.classList.remove("hidden-block");
        });
      }
      if (el("btn-wlc-register")) {
        el("btn-wlc-register").addEventListener("click", () => {
          document.querySelector('.auth-tab[data-auth-tab="register"]')?.click();
          el("auth-modal")?.classList.remove("hidden-block");
        });
      }
      if (el("btn-wlc-guest")) {
        el("btn-wlc-guest").addEventListener("click", () => {
          state.desktopGuestMode = true;
          updateDesktopOnboarding();
        });
      }
      if (el("btn-wlc-back-auth")) {
        el("btn-wlc-back-auth").addEventListener("click", async () => {
          if (state.currentUser) {
            await fetch("/api/auth/logout", { method: "POST" });
            state.currentUser = null;
            renderAuthUI();
          }
          state.desktopGuestMode = false;
          updateDesktopOnboarding();
        });
      }

      if (el("btn-wlc-open-folder")) {
        el("btn-wlc-open-folder").addEventListener("click", async () => {
          setWlcStatus("Открытие проводника...", false);
          try {
            const pickResp = await fetch("/api/system/pick-folder", { method: "POST" });
            const pickData = await pickResp.json();
            if (!pickResp.ok) throw new Error(pickData.detail || "Не удалось открыть проводник.");
            if (!pickData.path) {
              setWlcStatus("", false);
              return;
            }
            setWlcStatus("Подключение проекта...", false);
            const resp = await fetch("/api/projects/local", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                path: pickData.path,
                provider: state.defaultProvider || "hash",
                parse_mode: "auto",
                watch: true,
              }),
            });
            await enterDesktopProjectFromResp(resp);
            setWlcStatus("", false);
          } catch (err) {
            setWlcStatus(String(err.message || err), true);
          }
        });
      }
      if (el("btn-wlc-open-github")) {
        el("btn-wlc-open-github").addEventListener("click", () => {
          el("btn-open-project-modal")?.click();
          document.querySelector('.modal-tab[data-tab="github"]')?.click();
        });
      }
      if (el("btn-wlc-open-zip") && el("wlc-zip-input")) {
        el("btn-wlc-open-zip").addEventListener("click", () => {
          el("wlc-zip-input").value = "";
          el("wlc-zip-input").click();
        });
        el("wlc-zip-input").addEventListener("change", async (e) => {
          const file = e.target.files && e.target.files[0];
          if (!file) return;
          setWlcStatus("Загрузка ZIP-архива...", false);
          try {
            const fd = new FormData();
            fd.append("file", file);
            fd.append("provider", state.defaultProvider || "hash");
            fd.append("parse_mode", "auto");
            const resp = await fetch("/api/projects/zip", { method: "POST", body: fd });
            await enterDesktopProjectFromResp(resp);
            setWlcStatus("", false);
          } catch (err) {
            setWlcStatus(String(err.message || err), true);
          }
        });
      }
      if (el("btn-wlc-import-ctx")) {
        el("btn-wlc-import-ctx").addEventListener("click", async () => {
          setWlcStatus("Открытие проводника...", false);
          try {
            const pickResp = await fetch("/api/system/pick-folder", { method: "POST" });
            const pickData = await pickResp.json();
            if (!pickResp.ok) throw new Error(pickData.detail || "Не удалось открыть проводник.");
            if (!pickData.path) {
              setWlcStatus("", false);
              return;
            }
            setWlcStatus("Импорт контекста...", false);
            const resp = await fetch("/api/projects/local", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                path: pickData.path,
                provider: state.defaultProvider || "hash",
                parse_mode: "docs",
                watch: false,
              }),
            });
            await enterDesktopProjectFromResp(resp);
            setWlcStatus("", false);
          } catch (err) {
            setWlcStatus(String(err.message || err), true);
          }
        });
      }
      if (el("btn-wlc-network-paths") && el("wlc-network-info")) {
        el("btn-wlc-network-paths").addEventListener("click", () => {
          el("wlc-network-info").classList.toggle("hidden-block");
        });
      }
      if (el("btn-ws-switch-project")) {
        el("btn-ws-switch-project").addEventListener("click", () => {
          state.desktopProjectEntered = false;
          updateDesktopOnboarding();
        });
      }
      window.addEventListener("keydown", (e) => {
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "o") {
          e.preventDefault();
          if (!state.desktopProjectEntered && el("btn-wlc-open-folder")) {
            el("btn-wlc-open-folder").click();
          } else {
            el("btn-open-project-modal")?.click();
            document.querySelector('.modal-tab[data-tab="local"]')?.click();
          }
        }
      });
      if (el("landing-story")) el("landing-story").classList.add("hidden-view");
    }

    function applyLanguage(lang) {
      if (window.GraphRAGI18n) {
        document.querySelectorAll(".reveal-type").forEach((n) => {
          delete n.dataset.fullText;
          n.classList.remove("typing");
        });
        state.lang = window.GraphRAGI18n.apply(lang);
        const inp = el("txt-query");
        if (inp) {
          inp.placeholder = window.GraphRAGI18n.t(
            state.searchMode === "flow" ? "ph_query_flow" : "ph_query_code",
            state.lang
          );
        }
        el("btn-toggle-workspace").textContent = window.GraphRAGI18n.t(
          state.workspaceOpen ? "btn_overview" : "btn_workspace",
          state.lang
        );
        if (!state.currentUser) {
          el("btn-auth").textContent = window.GraphRAGI18n.t("btn_login", state.lang);
        }
        document.querySelectorAll(".ws-act-btn[data-tip-i18n]").forEach((btn) => {
          const k = btn.getAttribute("data-tip-i18n");
          const txt = k ? window.GraphRAGI18n.t(k, state.lang) : "";
          if (txt && txt !== k) {
            btn.setAttribute("data-tooltip", txt);
            btn.removeAttribute("title");
          }
        });
        updateLodBadge();
        if (typeof syncQuickSearchChips === "function") syncQuickSearchChips();
        if (state.nodes.length > 0) {
          loadHealthAndGraph();
        }
        // Reset AI support welcome/suggestions when UI language changes
        state.supportLoaded = false;
        const supMsgs = el("support-messages");
        if (supMsgs && supMsgs.children.length <= 1) {
          clearChildren(supMsgs);
          const supWidget = el("support-widget");
          if (supWidget && !supWidget.classList.contains("hidden-block")) {
            ensureSupportLoaded();
          }
        }
        // Auto-refresh currently open right drawer in the newly selected language!
        if (!el("drawer-right").classList.contains("closed")) {
          if (!el("insp-health-block").classList.contains("hidden-block")) {
            openHealthAudit();
          } else if (!el("insp-brief-block").classList.contains("hidden-block")) {
            openProjectBrief();
          } else if (!el("insp-node-block").classList.contains("hidden-block") && state.selectedNodeId) {
            inspectNode(state.selectedNodeId);
          }
        }
      }
    }

    document.querySelectorAll(".lang-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const lang = btn.getAttribute("data-lang") || "ru";
        applyLanguage(lang);
        const menuBtn = el("btn-lang-menu");
        if (menuBtn) menuBtn.textContent = lang.toUpperCase() + " ▾";
        if (el("lang-dropdown")) el("lang-dropdown").classList.add("hidden-block");
      });
    });
    if (el("btn-lang-menu") && el("lang-dropdown")) {
      el("btn-lang-menu").addEventListener("click", (e) => {
        e.stopPropagation();
        el("lang-dropdown").classList.toggle("hidden-block");
      });
      document.addEventListener("click", () => el("lang-dropdown").classList.add("hidden-block"));
    }
    const initLang = window.GraphRAGI18n ? window.GraphRAGI18n.getLang() : "ru";
    applyLanguage(initLang);
    if (el("btn-lang-menu")) el("btn-lang-menu").textContent = initLang.toUpperCase() + " ▾";

    el("btn-theme").addEventListener("click", () => {
      const cur = document.documentElement.getAttribute("data-theme") || "dark";
      applyTheme(cur === "dark" ? "light" : "dark");
    });

    el("btn-brand").addEventListener("click", () => {
      if (state.isDesktopApp) {
        fitGraphToView();
        return;
      }
      if (state.workspaceOpen) toggleWorkspace(false, livingWeb, liquidGold);
      window.scrollTo({ top: 0, behavior: "smooth" });
    });

    el("btn-toggle-workspace").addEventListener("click", () =>
      toggleWorkspace(!state.workspaceOpen, livingWeb, liquidGold)
    );
    el("btn-hero-workspace").addEventListener("click", () => toggleWorkspace(true, livingWeb, liquidGold));
    const btnCopyCli = el("btn-copy-cli");
    if (btnCopyCli) {
      btnCopyCli.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText("pip install graphrag-code-analyzer");
          const badge = el("cli-copy-badge");
          const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
          if (badge) {
            badge.textContent = tr("btn_copied", "Скопировано ✓");
            setTimeout(() => {
              badge.textContent = tr("btn_copy", "Копировать");
            }, 1800);
          }
        } catch {
          /* clipboard unavailable */
        }
      });
    }
    el("btn-closing-workspace").addEventListener("click", () => toggleWorkspace(true, livingWeb, liquidGold));
    document.querySelectorAll(".local-cmd-copy").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const cmd = btn.getAttribute("data-copy") || "";
        if (!cmd) return;
        try {
          await navigator.clipboard.writeText(cmd);
          const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
          btn.textContent = tr("btn_copied", "Скопировано ✓");
          setTimeout(() => {
            btn.textContent = tr("btn_copy", "Копировать");
          }, 1800);
        } catch {
          /* clipboard unavailable */
        }
      });
    });

    const heroGitForm = el("hero-github-form");
    if (heroGitForm) {
      heroGitForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const url = (el("inp-hero-github").value || "").trim();
        const errEl = el("hero-github-error");
        const btn = el("btn-hero-analyze");
        errEl.classList.add("hidden-block");
        if (!url) return;
        btn.disabled = true;
        try {
          const resp = await fetch("/api/projects/github", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              url,
              provider: el("sel-provider").value || state.defaultProvider || "hash",
            }),
          });
          const data = await resp.json();
          if (!resp.ok) {
            throw new Error(humanizeApiError(resp.status, data.detail));
          }
          el("inp-hero-github").value = "";
          toggleWorkspace(true, livingWeb, liquidGold);
          await loadHealthAndGraph();
          if (data.job_id) watchJobStream(data.job_id);
        } catch (err) {
          errEl.textContent = String(err.message || err);
          errEl.classList.remove("hidden-block");
        } finally {
          btn.disabled = false;
        }
      });
    }

    function syncQuickSearchChips() {
      const l = state.lang || "en";
      const pick = (ru, uk, en) => (l === "uk" ? uk : l === "en" ? en : ru);
      const hops = Math.max(0, Math.min(3, Number(el("inp-hops")?.value) || 1));
      const gen = Boolean(el("chk-generate")?.checked);
      if (el("btn-quick-depth")) {
        el("btn-quick-depth").textContent = pick("Глубина: ", "Глибина: ", "Depth: ") + hops;
      }
      if (el("btn-quick-ai")) {
        el("btn-quick-ai").textContent = gen
          ? pick("ИИ: Вкл", "AI: Увімк.", "AI: On")
          : pick("ИИ: Выкл", "AI: Вимк.", "AI: Off");
        el("btn-quick-ai").classList.toggle("active", gen);
      }
    }
    if (el("btn-quick-depth")) {
      el("btn-quick-depth").addEventListener("click", () => {
        if (!el("inp-hops")) return;
        const cur = Number(el("inp-hops").value) || 1;
        el("inp-hops").value = String(cur >= 3 ? 1 : cur + 1);
        syncQuickSearchChips();
      });
    }
    if (el("btn-quick-ai")) {
      el("btn-quick-ai").addEventListener("click", () => {
        if (!el("chk-generate")) return;
        el("chk-generate").checked = !el("chk-generate").checked;
        syncQuickSearchChips();
      });
    }
    if (el("inp-hops")) el("inp-hops").addEventListener("change", syncQuickSearchChips);
    if (el("chk-generate")) el("chk-generate").addEventListener("change", syncQuickSearchChips);
    if (el("inp-budget-tokens")) {
      const savedBudget = localStorage.getItem("graphrag_budget_tokens");
      if (savedBudget) el("inp-budget-tokens").value = savedBudget;
      el("inp-budget-tokens").addEventListener("change", (e) => {
        localStorage.setItem("graphrag_budget_tokens", String(Number(e.target.value) || 4000));
      });
    }
    if (el("sel-llm-model")) {
      const savedLlm = localStorage.getItem("graphrag_llm_model");
      if (savedLlm) el("sel-llm-model").value = savedLlm;
      el("sel-llm-model").addEventListener("change", (e) => {
        localStorage.setItem("graphrag_llm_model", e.target.value);
      });
    }
    if (el("chk-offline-mode")) {
      el("chk-offline-mode").checked = localStorage.getItem("graphrag_offline_mode") === "1";
      el("chk-offline-mode").addEventListener("change", (e) => {
        localStorage.setItem("graphrag_offline_mode", e.target.checked ? "1" : "0");
      });
    }
    syncQuickSearchChips();

    el("btn-toggle-settings").addEventListener("click", () => {
      openSettingsShell(state.currentUser ? "profile" : "general");
    });
    if (el("btn-topbar-settings")) {
      el("btn-topbar-settings").addEventListener("click", () => {
        openSettingsShell(state.currentUser ? "profile" : "general");
      });
    }
    if (el("btn-view-options") && el("ws-view-options-popover")) {
      el("btn-view-options").addEventListener("click", (e) => {
        e.stopPropagation();
        if (el("ws-export-popover")) el("ws-export-popover").classList.add("hidden-block");
        el("ws-view-options-popover").classList.toggle("hidden-block");
      });
      document.addEventListener("click", (e) => {
        const pop = el("ws-view-options-popover");
        const btn = el("btn-view-options");
        if (pop && !pop.classList.contains("hidden-block") && !pop.contains(e.target) && e.target !== btn) {
          pop.classList.add("hidden-block");
        }
      });
    }
    if (el("btn-view-options-reset")) {
      el("btn-view-options-reset").addEventListener("click", async () => {
        state.topN = 120;
        state.semanticLod = true;
        state.showCalls = true;
        state.showInherits = true;
        state.showContains = true;
        state.hideTests = false;
        state.onlySubgraph = false;
        state.fileFilter = "";
        state.searchText = "";
        if (el("sel-top-n")) el("sel-top-n").value = "120";
        if (el("chk-semantic-lod")) el("chk-semantic-lod").checked = true;
        if (el("chk-calls")) el("chk-calls").checked = true;
        if (el("chk-inherits")) el("chk-inherits").checked = true;
        if (el("chk-contains")) el("chk-contains").checked = true;
        if (el("chk-hide-tests")) el("chk-hide-tests").checked = false;
        if (el("chk-only-subgraph")) el("chk-only-subgraph").checked = false;
        if (el("sel-file-filter")) el("sel-file-filter").value = "";
        if (el("inp-node-search")) el("inp-node-search").value = "";
        await loadHealthAndGraph();
      });
    }
    el("btn-close-left").addEventListener("click", () => openLeftDrawer(false));
    el("btn-close-right").addEventListener("click", () => {
      el("drawer-right").classList.remove("fullscreen");
      state.drawerHistory = [];
      state.currentRightView = null;
      updateRightBackBtn();
      openRightDrawer(false);
      clearGraphFocus();
    });
    const btnBackRight = el("btn-back-right");
    if (btnBackRight) {
      btnBackRight.addEventListener("click", () => {
        const prev = state.drawerHistory.pop();
        if (!prev && state.cameFromFiles) {
          state.cameFromFiles = false;
          updateRightBackBtn();
          el("btn-open-files")?.click();
          return;
        }
        updateRightBackBtn();
        if (!prev) return;
        if (prev.type === "health") openHealthAudit();
        else if (prev.type === "brief") openProjectBrief();
        else if (prev.type === "node") inspectNode(prev.nodeId, true);
      });
    }
    const btnResetFocus = el("btn-reset-graph-focus");
    if (btnResetFocus) btnResetFocus.addEventListener("click", clearGraphFocus);
    document.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") return;
      const dr = el("drawer-right");
      if (dr && !dr.classList.contains("closed")) {
        if (state.currentRightView && state.currentRightView.type === "node" && state.drawerHistory.length > 0) {
          const prev = state.drawerHistory.pop();
          updateRightBackBtn();
          clearGraphFocus();
          if (prev && prev.type === "health") {
            openHealthAudit();
            return;
          }
          if (prev && prev.type === "brief") {
            openProjectBrief();
            return;
          }
          if (prev && prev.type === "node") {
            inspectNode(prev.nodeId, true);
            return;
          }
        }
        dr.classList.remove("fullscreen");
        state.drawerHistory = [];
        state.currentRightView = null;
        updateRightBackBtn();
        openRightDrawer(false);
        clearGraphFocus();
      } else if (state.selectedNodeId || state.seedIds.size > 0) {
        clearGraphFocus();
      }
    });
    function toggleLeftDockWide(drawerEl) {
      if (!drawerEl) return;
      drawerEl.classList.remove("fullscreen");
      if (drawerEl.classList.contains("drawer-docked") || drawerEl.classList.contains("drawer-side-left")) {
        const curW = parseInt(getComputedStyle(document.body).getPropertyValue("--left-dock-w"), 10) || 270;
        const nextW = curW > 340 ? 270 : 440;
        document.body.style.setProperty("--left-dock-w", nextW + "px");
        setTimeout(() => {
          resizeGraphCanvas();
          fitGraphToView();
        }, 30);
      } else {
        drawerEl.classList.toggle("wide");
      }
    }
    el("btn-wide-right").addEventListener("click", () => toggleLeftDockWide(el("drawer-right")));
    el("btn-expand-right").addEventListener("click", () => {
      el("drawer-right").classList.toggle("fullscreen");
    });
    if (el("btn-wide-files")) {
      el("btn-wide-files").addEventListener("click", () => toggleLeftDockWide(el("drawer-files")));
    }
    if (el("btn-expand-files")) {
      el("btn-expand-files").addEventListener("click", () => {
        el("drawer-files")?.classList.toggle("fullscreen");
      });
    }
    function closeNodeSubPanels(except) {
      const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
      if (except !== "code") {
        el("insp-code").classList.add("hidden-block");
        el("btn-toggle-code").textContent = tr("btn_show_code", "Показать исходный код");
        el("btn-toggle-code").classList.remove("active");
      }
      if (except !== "tests") {
        const tp = el("insp-tests-code");
        if (tp) tp.classList.add("hidden-block");
        if (el("btn-node-gen-tests")) el("btn-node-gen-tests").classList.remove("active");
      }
      if (except !== "whatif" && except !== "tests") {
        const st = el("insp-extra-status");
        if (st) st.classList.add("hidden-block");
      }
      if (except !== "whatif" && el("btn-node-whatif")) {
        el("btn-node-whatif").classList.remove("active");
      }
    }

    el("btn-toggle-code").addEventListener("click", () => {
      closeNodeSubPanels("code");
      const pre = el("insp-code");
      const nowHidden = pre.classList.toggle("hidden-block");
      const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
      el("btn-toggle-code").textContent = tr(nowHidden ? "btn_show_code" : "btn_hide_code", "Показать исходный код");
      el("btn-toggle-code").classList.toggle("active", !nowHidden);
    });

    const btnWhatIf = el("btn-node-whatif");
    if (btnWhatIf) {
      btnWhatIf.addEventListener("click", async () => {
        if (!state.selectedNodeId) return;
        closeNodeSubPanels("whatif");
        btnWhatIf.classList.add("active");
        const st = el("insp-extra-status");
        st.textContent = "Анализ радиуса влияния (что затронет изменение этого блока)...";
        st.classList.remove("hidden-block");
        const resp = await fetch("/api/what-if?node_id=" + encodeURIComponent(state.selectedNodeId) + "&depth=3");
        const data = await resp.json();
        if (!resp.ok) {
          st.textContent = data.detail || "Неверный или просроченный код.";
          st.classList.add("error-line");
          return;
        }
        st.classList.remove("error-line");
        state.seedIds = new Set([state.selectedNodeId]);
        state.selectedIds = new Set(data.upstream_ids || []);
        state.candidateIds = new Set(data.downstream_ids || []);
        renderGraph2D();
        const filesList = (data.affected_files || []).slice(0, 3).join(", ");
        st.textContent =
          "Если изменить этот блок — риск " +
          String(data.risk_level || "low").toUpperCase() +
          ": затронет " +
          data.affected_callers_count +
          " вызывающих узлов в " +
          (data.affected_files ? data.affected_files.length : 0) +
          " файлах и " +
          (data.affected_tests ? data.affected_tests.length : 0) +
          " тестах" +
          (filesList ? " (" + filesList + ")" : "") +
          ". Зависимости подсвечены на графе.";
      });
    }

    const btnGenTests = el("btn-node-gen-tests");
    if (btnGenTests) {
      btnGenTests.addEventListener("click", async () => {
        if (!state.selectedNodeId) return;
        closeNodeSubPanels("tests");
        btnGenTests.classList.add("active");
        const st = el("insp-extra-status");
        const pre = el("insp-tests-code");
        st.textContent = "Генерация тестов...";
        st.classList.remove("hidden-block");
        const resp = await fetch("/api/generate-tests", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ node_id: state.selectedNodeId, lang: state.lang || "ru" }),
        });
        const data = await resp.json();
        if (!resp.ok) {
          st.textContent = data.detail || "Неверный или просроченный код.";
          st.classList.add("error-line");
          return;
        }
        st.classList.remove("error-line");
        pre.textContent = data.test_code || "";
        pre.classList.remove("hidden-block");
        st.textContent = "Тест (" + data.framework + " · " + data.source + ") готов ✓";
      });
    }

    /* ---- Stage 8.1–8.3: Presets, Human/Code Label Toggle & Project Brief ---- */
    document.querySelectorAll(".preset-btn[data-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const prov = btn.getAttribute("data-preset") || "hash";
        document.querySelectorAll(".preset-btn[data-preset]").forEach((b) => b.classList.toggle("active", b === btn));
        const provSel = el("sel-provider");
        if (provSel) {
          provSel.value = prov;
          syncModelOptions();
        }
        const descEl = el("preset-mode-desc");
        if (descEl) {
          const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
          descEl.textContent = tr("preset_desc_" + prov, descEl.textContent);
        }
      });
    });

    document.querySelectorAll(".detail-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const topN = Number(btn.getAttribute("data-topn")) || 0;
        document.querySelectorAll(".detail-btn").forEach((b) => b.classList.toggle("active", b === btn));
        state.topN = topN;
        if (el("sel-top-n")) el("sel-top-n").value = String(topN);
        await loadHealthAndGraph();
      });
    });

    function setLabelMode(mode) {
      state.labelMode = mode;
      el("btn-label-human").classList.toggle("active", mode === "human");
      el("btn-label-code").classList.toggle("active", mode === "code");
      renderGraph2D();
      if (state.layoutMode === "schema" && typeof loadAndRenderDiagram === "function") {
        loadAndRenderDiagram();
      }
    }
    el("btn-label-human").addEventListener("click", () => setLabelMode("human"));
    el("btn-label-code").addEventListener("click", () => setLabelMode("code"));

    async function openProjectBrief() {
      state.drawerHistory = [];
      state.currentRightView = { type: "brief" };
      updateRightBackBtn();
      el("drawer-right").classList.add("wide");
      el("drawer-right").classList.add("drawer-side-left");
      openRightDrawer(true);
      setActiveActivityBtn("btn-open-brief");
      el("insp-node-block").classList.add("hidden-block");
      el("insp-flow-block").classList.add("hidden-block");
      el("insp-results-block").classList.add("hidden-block");
      const hb = el("insp-health-block");
      if (hb) hb.classList.add("hidden-block");
      el("insp-brief-block").classList.remove("hidden-block");
      if (el("btn-brief-copy")) el("btn-brief-copy").classList.remove("hidden-block");
      el("brief-copy-status").classList.add("hidden-block");

      const content = el("brief-content");
      clearChildren(content);
      el("insp-title").textContent = window.GraphRAGI18n ? window.GraphRAGI18n.t("btn_brief", state.lang) : "Обзор проекта";
      el("brief-stats").textContent = "...";

      const resp = await fetch("/api/brief?lang=" + encodeURIComponent(state.lang || "ru"));
      if (!resp.ok) {
        el("brief-stats").textContent = "Error: " + resp.status;
        return;
      }
      const data = await resp.json();
      state.lastBriefMd = data.markdown || "";
      state.lastBriefMermaid = data.mermaid || "";
      el("insp-title").textContent = window.GraphRAGI18n ? window.GraphRAGI18n.t("btn_brief", state.lang) : "Code Passport";
      const briefStatsEl = el("brief-stats");
      if (briefStatsEl) {
        clearChildren(briefStatsEl);
        const parts = String(data.stats || "").split("·").map((s) => s.trim()).filter(Boolean);
        if (parts.length > 0) {
          const grid = document.createElement("div");
          grid.className = "brief-metrics-3col";
          for (const part of parts) {
            const idx = part.indexOf(":");
            const chip = document.createElement("div");
            chip.className = "health-metric-chip";
            if (idx > 0) {
              const lbl = document.createElement("span");
              lbl.textContent = part.slice(0, idx).trim();
              const val = document.createElement("strong");
              val.textContent = part.slice(idx + 1).trim();
              chip.appendChild(lbl);
              chip.appendChild(val);
            } else {
              chip.textContent = part;
            }
            grid.appendChild(chip);
          }
          briefStatsEl.appendChild(grid);
        }
      }

      for (const sub of data.subsystems || []) {
        const card = document.createElement("div");
        card.className = "brief-card";
        const t = document.createElement("div");
        t.className = "brief-card-title";
        t.textContent = sub.title + " (" + sub.count + ")";
        const d = document.createElement("div");
        d.className = "brief-card-desc";
        d.textContent = sub.description || "";
        card.appendChild(t);
        card.appendChild(d);
        if (sub.highlights && sub.highlights.length > 0) {
          const tags = document.createElement("div");
          tags.className = "brief-tags";
          for (const h of sub.highlights) {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "brief-tag";
            btn.textContent = h;
            btn.addEventListener("click", () => {
              const q = String(h || "").toLowerCase();
              const match = (state.nodes || []).find((nd) => {
                const ht = (nd.human_title || "").toLowerCase();
                const qn = (nd.qualified_name || "").toLowerCase();
                return ht === q || qn === q || ht.includes(q) || qn.includes(q);
              });
              if (match) {
                inspectNode(match.id);
              } else if (el("txt-query")) {
                el("txt-query").value = h;
                el("spotlight-form")?.dispatchEvent(new Event("submit"));
              }
            });
            tags.appendChild(btn);
          }
          card.appendChild(tags);
        }
        content.appendChild(card);
      }

      if (data.core_hubs && data.core_hubs.length > 0) {
        const hubCard = document.createElement("div");
        hubCard.className = "brief-card";
        const ht = document.createElement("div");
        ht.className = "brief-card-title";
        ht.textContent =
          state.lang === "en"
            ? "Key Hubs & High-Impact Zones"
            : state.lang === "uk"
              ? "Ключові вузли та зони впливу"
              : "Ключевые узлы и зоны риска";
        hubCard.appendChild(ht);
        for (const hub of data.core_hubs) {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "node-chip";
          btn.textContent = hub.human_title + " (" + hub.technical_name + ")";
          btn.addEventListener("click", () => inspectNode(hub.node_id));
          hubCard.appendChild(btn);
        }
        content.appendChild(hubCard);
      }

      if (data.top_flows && data.top_flows.length > 0) {
        const flCard = document.createElement("div");
        flCard.className = "brief-card";
        const flt = document.createElement("div");
        flt.className = "brief-card-title";
        flt.textContent =
          state.lang === "en"
            ? "Key Execution Flows (" + data.top_flows.length + ")"
            : state.lang === "uk"
              ? "Ключові ланцюжки виконання (" + data.top_flows.length + ")"
              : "Ключевые цепочки выполнения (" + data.top_flows.length + ")";
        flCard.appendChild(flt);
        for (const fl of data.top_flows) {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "audit-finding-btn";
          btn.textContent = fl.steps.map((s) => s.human_title).slice(0, 5).join(" → ");
          btn.addEventListener("click", () => {
            state.seedIds = new Set([fl.entry_id]);
            state.selectedIds = new Set(fl.node_ids || []);
            state.selectedNodeId = fl.entry_id;
            focusCameraOnNode(fl.entry_id);
            renderGraph2D();
          });
          flCard.appendChild(btn);
        }
        content.appendChild(flCard);
      }

      if (data.mermaid) {
        const mCard = document.createElement("div");
        mCard.className = "brief-card";
        const det = document.createElement("details");
        det.className = "adv-settings";
        const sum = document.createElement("summary");
        sum.className = "adv-summary mermaid-toolbar";
        const sumTitle = document.createElement("span");
        sumTitle.textContent =
          (window.GraphRAGI18n
            ? window.GraphRAGI18n.t("brief_mermaid_title", state.lang)
            : "Диаграмма архитектуры (Mermaid)") + " ▾";
        const copyMmd = document.createElement("button");
        copyMmd.type = "button";
        copyMmd.className = "ws-chip-btn";
        copyMmd.title = "Копировать Mermaid";
        copyMmd.textContent = window.GraphRAGI18n ? window.GraphRAGI18n.t("btn_copy", state.lang) : "Копировать";
        copyMmd.addEventListener("click", async (ev) => {
          ev.preventDefault();
          ev.stopPropagation();
          try {
            await navigator.clipboard.writeText(data.mermaid);
            copyMmd.textContent = "Mermaid ✓";
            setTimeout(() => {
              copyMmd.textContent = window.GraphRAGI18n ? window.GraphRAGI18n.t("btn_copy", state.lang) : "Копировать";
            }, 1600);
          } catch (_) {}
        });
        sum.appendChild(sumTitle);
        sum.appendChild(copyMmd);
        const pre = document.createElement("pre");
        pre.className = "code-block";
        pre.textContent = data.mermaid;
        const mmdPreview = document.createElement("div");
        mmdPreview.className = "brief-mermaid-preview";
        det.appendChild(sum);
        det.appendChild(mmdPreview);
        det.appendChild(pre);
        mCard.appendChild(det);
        content.appendChild(mCard);
        if (window.GraphRAGDiagrams) {
          window.GraphRAGDiagrams.renderMermaidInto(mmdPreview, data.mermaid);
        }
      }
    }

    el("btn-open-brief").addEventListener("click", openProjectBrief);

    async function openHealthAudit() {
      state.drawerHistory = [];
      state.currentRightView = { type: "health" };
      updateRightBackBtn();
      el("drawer-right").classList.add("wide");
      el("drawer-right").classList.add("drawer-side-left");
      openRightDrawer(true);
      setActiveActivityBtn("btn-open-health");
      el("insp-node-block").classList.add("hidden-block");
      el("insp-flow-block").classList.add("hidden-block");
      el("insp-results-block").classList.add("hidden-block");
      el("insp-brief-block").classList.add("hidden-block");
      el("insp-health-block").classList.remove("hidden-block");
      if (el("btn-brief-copy")) el("btn-brief-copy").classList.add("hidden-block");

      const content = el("health-content");
      clearChildren(content);
      el("insp-title").textContent = window.GraphRAGI18n ? window.GraphRAGI18n.t("btn_health", state.lang) : "Здоровье";
      state.auditCache = state.auditCache || {};
      const cacheKey = (state.activeProjectId || "default") + ":" + (state.lang || "ru");
      let data;
      let audit;
      if (state.auditCache[cacheKey]) {
        data = state.auditCache[cacheKey].data;
        audit = state.auditCache[cacheKey].audit;
      } else {
        el("health-score-line").textContent = "...";
        const [resp, auditResp] = await Promise.all([
          fetch("/api/health-report?lang=" + encodeURIComponent(state.lang || "ru")),
          fetch("/api/audit/report?lang=" + encodeURIComponent(state.lang || "ru")),
        ]);
        if (!resp.ok) {
          el("health-score-line").textContent = "Error: " + resp.status;
          return;
        }
        data = await resp.json();
        audit = auditResp.ok ? await auditResp.json() : null;
        state.auditCache[cacheKey] = { data, audit };
      }
      state.healthMetrics = data.node_metrics || {};
      state.lastHealthData = data;
      state.lastAuditReport = audit;
      const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
      const scoreEl = el("health-score-line");
      if (scoreEl) {
        clearChildren(scoreEl);
        const grid = document.createElement("div");
        grid.className = "health-metrics-grid";
        const items = [
          [tr("audit_summary_health", "Здоровье"), String(data.health_score) + "/100"],
          [tr("audit_summary_issues", "Проблемы"), String(audit ? audit.findings_count : 0)],
          [tr("audit_summary_cycles", "Циклы"), String(data.cycles_count || 0)],
          [tr("audit_summary_dups", "Дубликаты"), String(audit && audit.duplicates ? audit.duplicates.length : 0)],
        ];
        for (const [k, v] of items) {
          const chip = document.createElement("div");
          chip.className = "health-metric-chip";
          const lbl = document.createElement("span");
          lbl.textContent = k;
          const val = document.createElement("strong");
          val.textContent = v;
          chip.appendChild(lbl);
          chip.appendChild(val);
          grid.appendChild(chip);
        }
        scoreEl.appendChild(grid);
      }

      renderAuditTab();
      renderGraph2D();
    }

    function appendInlineAuditItem(parent, label, detailText, nodeId, actionOpt) {
      const wrap = document.createElement("div");
      wrap.className = "audit-finding-row";
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "audit-finding-btn";
      btn.textContent = label;
      if (detailText) btn.title = detailText;
      btn.addEventListener("click", () => {
        if (actionOpt && typeof actionOpt.onClick === "function") {
          actionOpt.onClick();
        } else if (nodeId) {
          inspectNode(nodeId);
        }
      });
      wrap.appendChild(btn);
      parent.appendChild(wrap);
    }

    function renderAuditColorLegend(tab) {
      const leg = el("audit-color-legend");
      if (!leg) return;
      clearChildren(leg);
      const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
      let items = [];
      if (tab === "risk") {
        items = [
          { color: "var(--risk-high)", label: tr("legend_risk_high", "Высокий риск (≥65%)") },
          { color: "var(--risk-med)", label: tr("legend_risk_med", "Средний риск (30–64%)") },
          { color: "var(--risk-low)", label: tr("legend_risk_low", "Низкий риск (<30%)") },
        ];
      } else if (tab === "hotspots") {
        items = [
          { color: "var(--hotspot-high)", label: tr("legend_hot_high", "Частые правки (≥60%)") },
          { color: "var(--hotspot-med)", label: tr("legend_hot_med", "Есть изменения") },
          { color: "var(--hotspot-low)", label: tr("legend_hot_low", "Стабильный файл") },
        ];
      } else if (tab === "cycles" || tab === "findings") {
        items = [
          { color: "var(--risk-high)", label: tr("legend_cyc", "Цикл зависимостей") },
          { color: "var(--issue-node)", label: tr("legend_dead", "Кандидат в мёртвый код") },
          { color: "var(--hotspot-low)", label: tr("legend_clean", "Без структурных аномалий") },
        ];
      }
      if (items.length === 0) {
        leg.classList.add("hidden-block");
        return;
      }
      leg.classList.remove("hidden-block");
      for (const it of items) {
        const span = document.createElement("span");
        span.className = "audit-legend-item";
        const dot = document.createElement("span");
        dot.className = "audit-legend-dot";
        dot.style.backgroundColor = it.color;
        const txt = document.createElement("span");
        txt.textContent = it.label;
        span.appendChild(dot);
        span.appendChild(txt);
        leg.appendChild(span);
      }
    }

    function appendShowAllToggle(card, totalCount, limit, expandKey) {
      if (totalCount <= limit) return;
      state.auditExpanded = state.auditExpanded || {};
      const isExp = !!state.auditExpanded[expandKey];
      const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "ws-chip-btn audit-show-all-btn";
      btn.textContent = isExp
        ? tr("btn_collapse", "Свернуть") + " (" + totalCount + ")"
        : tr("btn_show_all", "Показать все") + " (" + totalCount + ")";
      btn.addEventListener("click", () => {
        state.auditExpanded[expandKey] = !isExp;
        renderAuditTab();
      });
      card.appendChild(btn);
    }

    function renderAuditTab() {
      const content = el("health-content");
      if (!content || !state.lastHealthData) return;
      clearChildren(content);
      const data = state.lastHealthData;
      const audit = state.lastAuditReport;
      const tab = state.activeAuditTab || "overview";
      state.auditExpanded = state.auditExpanded || {};
      renderAuditColorLegend(tab);
      const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);

      if (tab === "overview") {
        const sumCard = document.createElement("div");
        sumCard.className = "brief-card";
        const st = document.createElement("div");
        st.className = "brief-card-title";
        st.textContent = tr("audit_tab_overview", "Overview") + " — " + data.health_score + "/100";
        const kvList = document.createElement("div");
        kvList.className = "audit-kv-list";
        const kvRows = [
          [tr("audit_summary_issues", "Issues"), audit ? audit.findings_count : 0],
          [tr("audit_hot_title", "Git Hotspots"), data.hotspots_count || 0],
          [tr("audit_cyc_title", "Circular Dependencies"), data.cycles_count || 0],
          [tr("audit_dead_title", "Dead Code"), data.dead_code_count || 0],
        ];
        for (const [k, v] of kvRows) {
          const row = document.createElement("div");
          row.className = "audit-kv-row";
          const lbl = document.createElement("span");
          lbl.textContent = k;
          const val = document.createElement("strong");
          val.textContent = String(v);
          row.appendChild(lbl);
          row.appendChild(val);
          kvList.appendChild(row);
        }
        sumCard.appendChild(st);
        sumCard.appendChild(kvList);
        content.appendChild(sumCard);

        if (audit && audit.duplicates && audit.duplicates.length > 0) {
          const dupCard = document.createElement("div");
          dupCard.className = "brief-card";
          const dt = document.createElement("div");
          dt.className = "brief-card-title";
          dt.textContent = tr("audit_dup_title", "Semantic Duplicates") + " (" + audit.duplicates.length + ")";
          dupCard.appendChild(dt);
          const dupList = state.auditExpanded.duplicates ? audit.duplicates : audit.duplicates.slice(0, 6);
          for (const d of dupList) {
            appendInlineAuditItem(
              dupCard,
              d.name_a + " ≈ " + d.name_b + " (" + Math.round(d.similarity * 100) + "%)",
              "Потенциальное дублирование логики (" + Math.round(d.similarity * 100) + "% совпадения).",
              d.node_a
            );
          }
          appendShowAllToggle(dupCard, audit.duplicates.length, 6, "duplicates");
          content.appendChild(dupCard);
        }

        if (audit && audit.bus_factor && audit.bus_factor.length > 0) {
          const bfCard = document.createElement("div");
          bfCard.className = "brief-card";
          const bt = document.createElement("div");
          bt.className = "brief-card-title";
          bt.textContent = tr("audit_bf_title", "Bus Factor") + " (" + audit.bus_factor.length + ")";
          bfCard.appendChild(bt);
          const bfList = state.auditExpanded.bus_factor ? audit.bus_factor : audit.bus_factor.slice(0, 6);
          for (const bf of bfList) {
            appendInlineAuditItem(
              bfCard,
              bf.file_path,
              bf.ownership_pct + "% — " + bf.primary_author,
              bf.top_node_id
            );
          }
          appendShowAllToggle(bfCard, audit.bus_factor.length, 6, "bus_factor");
          content.appendChild(bfCard);
        }

        if (audit && audit.taint_flows && audit.taint_flows.length > 0) {
          const tfCard = document.createElement("div");
          tfCard.className = "brief-card";
          const tt = document.createElement("div");
          tt.className = "brief-card-title";
          tt.textContent = tr("audit_taint_title", "Taint Attack Paths") + " (" + audit.taint_flows.length + ")";
          tfCard.appendChild(tt);
          const tfList = state.auditExpanded.taint_flows ? audit.taint_flows : audit.taint_flows.slice(0, 6);
          for (const tf of tfList) {
            appendInlineAuditItem(
              tfCard,
              tf.path.map((p) => p.split("::").pop()).join(" → "),
              "Путь передачи потенциально недоверенных данных от точки входа к уязвимой операции (" + tf.path.length + " шагов). Проверьте валидацию на входе.",
              tf.entry_id,
              {
                label: "Подсветить путь на графе",
                onClick: () => {
                  state.seedIds = new Set([tf.entry_id, tf.sink_id]);
                  state.selectedIds = new Set(tf.path);
                  renderGraph2D();
                },
              }
            );
          }
          appendShowAllToggle(tfCard, audit.taint_flows.length, 6, "taint_flows");
          content.appendChild(tfCard);
        }
        return;
      }

      if (tab === "risk") {
        const rCard = document.createElement("div");
        rCard.className = "brief-card";
        const rt = document.createElement("div");
        rt.className = "brief-card-title";
        rt.textContent = tr("color_risk", "Риск");
        rCard.appendChild(rt);
        const allRisky = Object.entries(state.healthMetrics || {})
          .filter(([, m]) => (m.risk || 0) >= 0.25)
          .sort((a, b) => (b[1].risk || 0) - (a[1].risk || 0));
        const risky = state.auditExpanded.risk ? allRisky : allRisky.slice(0, 15);
        if (risky.length === 0) {
          const ok = document.createElement("div");
          ok.className = "brief-card-desc";
          ok.textContent = tr("audit_no_risk", "Узлов с повышенным риском не обнаружено ✓");
          rCard.appendChild(ok);
        } else {
          for (const [nid, m] of risky) {
            const nd = state.nodeMap.get(nid);
            const label = nd ? (nd.human_title || nd.qualified_name) : nid;
            const loc = nd ? (nd.file_path + ":" + nd.lineno) : nid;
            appendInlineAuditItem(
              rCard,
              label + " · risk " + Math.round((m.risk || 0) * 100) + "%",
              loc + " · высокий риск изменений по сложности и связям.",
              nid
            );
          }
          appendShowAllToggle(rCard, allRisky.length, 15, "risk");
        }
        content.appendChild(rCard);
        return;
      }

      if (tab === "hotspots") {
        const hCard = document.createElement("div");
        hCard.className = "brief-card";
        const ht = document.createElement("div");
        ht.className = "brief-card-title";
        ht.textContent = tr("audit_hot_title", "Git Hotspots") + " (" + (data.hotspots_count || 0) + ")";
        hCard.appendChild(ht);
        if (!data.hotspots || data.hotspots.length === 0) {
          const d = document.createElement("div");
          d.className = "brief-card-desc";
          d.textContent = tr("audit_no_hot", "No git history detected for this workspace.");
          hCard.appendChild(d);
        } else {
          const hsList = state.auditExpanded.hotspots ? data.hotspots : data.hotspots.slice(0, 12);
          for (const hs of hsList) {
            appendInlineAuditItem(
              hCard,
              hs.file_path + " · " + hs.commits + " commits (score " + hs.risk_score + ")",
              "Часто изменяемый файл в Git (" + hs.commits + " коммитов, оценка риска " + hs.risk_score + ").",
              hs.top_node_id
            );
          }
          appendShowAllToggle(hCard, data.hotspots.length, 12, "hotspots");
        }
        content.appendChild(hCard);
        return;
      }

      if (tab === "cycles") {
        const cCard = document.createElement("div");
        cCard.className = "brief-card";
        const ct = document.createElement("div");
        ct.className = "brief-card-title";
        ct.textContent = tr("audit_cyc_title", "Circular Dependencies") + " (" + (data.cycles_count || 0) + ")";
        cCard.appendChild(ct);
        if (!data.cycles || data.cycles.length === 0) {
          const ok = document.createElement("div");
          ok.className = "brief-card-desc";
          ok.textContent = tr("audit_no_cyc", "No circular dependencies detected ✓");
          cCard.appendChild(ok);
        } else {
          const cycList = state.auditExpanded.cycles ? data.cycles : data.cycles.slice(0, 12);
          for (const cyc of cycList) {
            const firstId = cyc.nodes[0] ? cyc.nodes[0].node_id : null;
            appendInlineAuditItem(
              cCard,
              cyc.nodes.map((n) => n.human_title).join(" → "),
              "Взаимная зависимость между элементами (" + cyc.nodes.length + " узл.). Вынесите общий интерфейс или разорвите обратный вызов.",
              firstId
            );
          }
          appendShowAllToggle(cCard, data.cycles.length, 12, "cycles");
        }
        content.appendChild(cCard);

        const dCard = document.createElement("div");
        dCard.className = "brief-card";
        const dt = document.createElement("div");
        dt.className = "brief-card-title";
        dt.textContent = tr("audit_dead_title", "Unused / Dead-Code Candidates") + " (" + (data.dead_code_count || 0) + ")";
        dCard.appendChild(dt);
        if (!data.dead_code || data.dead_code.length === 0) {
          const d = document.createElement("div");
          d.className = "brief-card-desc";
          d.textContent = tr("audit_no_dead", "No dead-code candidates detected ✓");
          dCard.appendChild(d);
        } else {
          const dcList = state.auditExpanded.dead_code ? data.dead_code : data.dead_code.slice(0, 12);
          for (const dc of dcList) {
            appendInlineAuditItem(
              dCard,
              dc.human_title + " (" + dc.technical_name + ")",
              "Кандидат на неиспользуемый код: нет входящих вызовов в графе.",
              dc.node_id
            );
          }
          appendShowAllToggle(dCard, data.dead_code.length, 12, "dead_code");
        }
        content.appendChild(dCard);
        return;
      }

      if (tab === "findings") {
        const fCard = document.createElement("div");
        fCard.className = "brief-card";
        const allFindings = (audit && audit.findings) ? audit.findings : [];
        const getSevType = (f) => {
          const s = String(f.severity || "info").toLowerCase();
          return s === "critical" || s === "high" ? "critical" : s === "warning" || s === "medium" ? "warning" : "info";
        };
        const ft = document.createElement("div");
        ft.className = "brief-card-title";
        ft.textContent = tr("audit_sec_title", "Security & Reliability Issues") + " (" + allFindings.length + ")";
        fCard.appendChild(ft);

        if (allFindings.length > 0) {
          state.auditSeverityFilter = state.auditSeverityFilter || "all";
          const counts = { all: allFindings.length, critical: 0, warning: 0, info: 0 };
          for (const f of allFindings) counts[getSevType(f)]++;
          const filterRow = document.createElement("div");
          filterRow.className = "audit-filter-row";
          const filterDefs = [
            { key: "all", label: tr("filter_all", "Все") + " (" + counts.all + ")" },
            { key: "critical", label: "Critical (" + counts.critical + ")" },
            { key: "warning", label: "Warning (" + counts.warning + ")" },
            { key: "info", label: "Info (" + counts.info + ")" },
          ];
          for (const fd of filterDefs) {
            const fb = document.createElement("button");
            fb.type = "button";
            fb.className = "ws-chip-btn" + (state.auditSeverityFilter === fd.key ? " active" : "");
            fb.textContent = fd.label;
            fb.addEventListener("click", () => {
              state.auditSeverityFilter = fd.key;
              renderAuditTab();
            });
            filterRow.appendChild(fb);
          }
          fCard.appendChild(filterRow);
        }

        const activeFilter = state.auditSeverityFilter || "all";
        const filteredFindings = activeFilter === "all"
          ? allFindings
          : allFindings.filter((f) => getSevType(f) === activeFilter);

        if (filteredFindings.length === 0) {
          const ok = document.createElement("div");
          ok.className = "brief-card-desc";
          ok.textContent = allFindings.length === 0
            ? tr("audit_no_findings", "Проблем безопасности и надёжности не обнаружено ✓")
            : tr("audit_no_findings_cat", "В этой категории критичности проблем нет ✓");
          fCard.appendChild(ok);
        } else {
          const shownFindings = state.auditExpanded.findings ? filteredFindings : filteredFindings.slice(0, 15);
          for (const f of shownFindings) {
            const row = document.createElement("div");
            row.className = "audit-finding-row";
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "audit-finding-btn";
            const sevType = getSevType(f);
            const badge = document.createElement("span");
            badge.className = "status-badge status-badge--" + sevType;
            badge.textContent = tr("sev_" + sevType, sevType);
            const titleSpan = document.createElement("span");
            titleSpan.textContent = " " + f.title + " · " + f.file_path + ":" + f.lineno;
            btn.appendChild(badge);
            btn.appendChild(titleSpan);
            const detailBox = document.createElement("div");
            detailBox.className = "audit-inline-detail hidden-block";
            const dFile = document.createElement("div");
            dFile.className = "setting-desc";
            dFile.textContent = f.file_path + ":" + f.lineno + " · " + (f.rule_id || "audit");
            const dRec = document.createElement("div");
            dRec.textContent = f.recommendation || "";
            const dGraphBtn = document.createElement("button");
            dGraphBtn.type = "button";
            dGraphBtn.className = "ws-chip-btn ws-chip-gold";
            dGraphBtn.textContent = tr("btn_show_on_graph", "Показать на графе");
            dGraphBtn.addEventListener("click", () => inspectNode(f.node_id));
            detailBox.appendChild(dFile);
            detailBox.appendChild(dRec);
            detailBox.appendChild(dGraphBtn);
            btn.addEventListener("click", () => detailBox.classList.toggle("hidden-block"));
            row.appendChild(btn);
            row.appendChild(detailBox);
            const act = document.createElement("div");
            act.className = "audit-finding-actions";
            const ign = document.createElement("button");
            ign.type = "button";
            ign.className = "ws-chip-btn";
            ign.textContent = tr("btn_ignore", "Ignore");
            ign.addEventListener("click", async () => {
              await fetch("/api/audit/ignore", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ rule_id: f.rule_id, node_id: f.node_id }),
              });
              state.auditCache = {};
              showToast(f.rule_id + " → .graphrag/rules.md ✓", "success");
              openHealthAudit();
            });
            act.appendChild(ign);
            row.appendChild(act);
            fCard.appendChild(row);
          }
          appendShowAllToggle(fCard, filteredFindings.length, 15, "findings");
        }
        content.appendChild(fCard);
      }
    }

    el("btn-open-health").addEventListener("click", openHealthAudit);
    if (el("btn-refresh-health")) {
      el("btn-refresh-health").addEventListener("click", () => {
        const cacheKey = (state.activeProjectId || "default") + ":" + (state.lang || "ru");
        if (state.auditCache) delete state.auditCache[cacheKey];
        openHealthAudit();
      });
    }
    document.querySelectorAll(".color-mode-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.activeAuditTab = btn.getAttribute("data-audit-tab") || "overview";
        state.colorMode = btn.getAttribute("data-colormode") || "type";
        document.querySelectorAll(".color-mode-btn").forEach((b) => b.classList.toggle("active", b === btn));
        renderAuditTab();
        renderGraph2D();
      });
    });
    el("btn-brief-copy").addEventListener("click", async () => {
      if (!state.lastBriefMd) return;
      const st = el("brief-copy-status");
      try {
        await navigator.clipboard.writeText(state.lastBriefMd);
        st.textContent = "OK ✓";
        st.classList.remove("hidden-block");
      } catch (_) {}
    });
    el("btn-brief-dl").addEventListener("click", () => {
      if (!state.lastBriefMd) return;
      const blob = new Blob([state.lastBriefMd], { type: "text/markdown;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "architecture_brief.md";
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    });
    if (el("btn-brief-mermaid")) {
      el("btn-brief-mermaid").addEventListener("click", async () => {
        if (!state.lastBriefMermaid) return;
        const st = el("brief-copy-status");
        try {
          await navigator.clipboard.writeText(state.lastBriefMermaid);
          st.textContent = "Mermaid ✓";
          st.classList.remove("hidden-block");
        } catch (_) {}
      });
    }
    el("btn-brief-llm-pack").addEventListener("click", async () => {
      const st = el("brief-copy-status");
      st.textContent = "...";
      st.classList.remove("hidden-block");
      try {
        const resp = await fetch("/api/export/llm-pack?lang=" + encodeURIComponent(state.lang || "ru"));
        if (!resp.ok) {
          st.textContent = "Error: " + resp.status;
          return;
        }
        const pack = await resp.json();
        try {
          await navigator.clipboard.writeText(pack.markdown || "");
        } catch (_) {}
        const blob = new Blob([pack.markdown || ""], { type: "text/markdown;charset=utf-8" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = (pack.repo_name || "project") + "_llm_context.md";
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
        st.textContent = "~" + pack.estimated_tokens + " tok · " + pack.compression_ratio + "× ✓";
      } catch (err) {
        st.textContent = "Error: " + String(err);
      }
    });

    /* ---- Stage 5.2: Account, Sessions & Billing Plans ---- */
    function renderAuthUI() {
      const btnAuth = el("btn-auth");
      const guestView = el("auth-guest-view");
      const user = state.currentUser;
      const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);

      if (user) {
        const planUpper = String(user.plan || "free").toUpperCase();
        btnAuth.textContent = (user.display_name || user.email) + " (" + planUpper + ")";
        btnAuth.removeAttribute("title");
        if (guestView) guestView.classList.add("hidden-block");
        if (el("auth-modal")) el("auth-modal").classList.add("hidden-block");
        if (el("popover-name")) {
          el("popover-name").textContent = user.display_name || user.email;
          el("popover-name").title = user.display_name || user.email;
        }
        if (el("popover-email")) {
          el("popover-email").textContent = user.email;
          el("popover-email").title = user.email;
        }
        if (el("popover-plan")) el("popover-plan").textContent = planUpper;
        if (el("settings-profile-email")) el("settings-profile-email").textContent = user.email;
        if (el("settings-email-verified-badge")) {
          el("settings-email-verified-badge").textContent = user.email_verified ? "✓ email_verified" : tr("email_unverified", "не подтверждён");
        }
        if (el("inp-profile-name")) el("inp-profile-name").value = user.display_name || "";
        if (el("settings-billing-summary")) {
          el("settings-billing-summary").textContent = planUpper;
        }
        const vbox = el("verify-email-box");
        if (vbox) vbox.classList.toggle("hidden-block", Boolean(user.email_verified));
        renderProfileExtras();
        renderBillingPlans();
        renderSettingsShellData();
      } else {
        btnAuth.textContent = tr("btn_login", "Войти");
        if (guestView) guestView.classList.remove("hidden-block");
        if (el("auth-popover")) el("auth-popover").classList.add("hidden-block");
        if (el("settings-profile-shell")) el("settings-profile-shell").classList.add("hidden-block");
      }
    }

    async function renderSettingsShellData() {
      if (!state.currentUser) return;
      // Quota bar
      if (state.currentQuota && el("spaces-quota-numbers")) {
        const q = state.currentQuota;
        const used = Number(q.projects_used || 0);
        const lim = Number(q.cloud_spaces_limit || 0);
        el("spaces-quota-numbers").textContent = lim > 0 ? `${used} / ${lim}` : `${used} / 0 (Local unlimited)`;
        const bar = el("spaces-quota-bar");
        const hint = el("spaces-quota-hint");
        if (bar) {
          const pct = lim > 0 ? Math.min(100, Math.round((used / lim) * 100)) : 0;
          bar.style.width = pct + "%";
          bar.classList.toggle("warn", pct >= 80 && pct < 100);
          bar.classList.toggle("full", pct >= 100);
        }
        if (hint) {
          hint.textContent = lim === 0 ? "На Free Local локальные репозитории безлимитны; облачные пространства отключены." : "";
        }
      }
      // Auth methods
      const mList = el("auth-methods-list");
      if (mList) {
        try {
          const r = await fetch("/api/auth/methods");
          if (r.ok) {
            const md = await r.json();
            mList.textContent = "";
            if (md.has_password) {
              const row = document.createElement("div");
              row.className = "settings-item-row";
              const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
              row.textContent = tr("method_email_pw", "Email + Пароль");
              mList.appendChild(row);
            }
            for (const prov of md.oauth_providers || []) {
              const row = document.createElement("div");
              row.className = "settings-item-row";
              const lbl = document.createElement("span");
              lbl.textContent = prov.toUpperCase() + " OAuth";
              const btn = document.createElement("button");
              btn.type = "button";
              btn.className = "ws-chip-btn";
              btn.textContent = "Отвязать";
              btn.disabled = Boolean(md.single_method_locked);
              if (md.single_method_locked) btn.title = "Задайте пароль или привяжите второй OAuth-провайдер";
              btn.addEventListener("click", async () => {
                const dr = await fetch("/api/auth/oauth/" + encodeURIComponent(prov), { method: "DELETE" });
                const dd = await dr.json();
                const st = el("auth-methods-status");
                if (st) {
                  st.textContent = dr.ok ? "Отвязано" : dd.detail;
                  st.classList.remove("hidden-block");
                  st.classList.toggle("error-line", !dr.ok);
                }
                if (dr.ok) renderSettingsShellData();
              });
              row.appendChild(lbl);
              row.appendChild(btn);
              mList.appendChild(row);
            }
          }
        } catch { /* ignore */ }
      }
      // Sudo status
      try {
        const rs = await fetch("/api/auth/sudo");
        if (rs.ok) {
          const sd = await rs.json();
          if (el("sudo-status-text")) {
            const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
            el("sudo-status-text").textContent = sd.sudo_active
              ? tr("sudo_active", "Активен (до 15 мин)")
              : tr("sudo_inactive", "Не подтверждён");
          }
          if (el("btn-sudo-exit")) el("btn-sudo-exit").classList.toggle("hidden-block", !sd.sudo_active);
          if (el("sudo-verify-form")) el("sudo-verify-form").classList.toggle("hidden-block", Boolean(sd.sudo_active));
        }
      } catch { /* ignore */ }
      // Sessions list
      const sList = el("sessions-list");
      if (sList) {
        try {
          const r = await fetch("/api/auth/sessions");
          if (r.ok) {
            const d = await r.json();
            sList.textContent = "";
            for (const s of d.sessions || []) {
              const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
              const row = document.createElement("div");
              row.className = "settings-item-row";
              const info = document.createElement("span");
              info.textContent = `${s.device_label} · ${s.ip_addr} · ${s.auth_method}` + (s.is_current ? " " + tr("sess_current", "(Текущая)") : "");
              row.appendChild(info);
              if (!s.is_current) {
                const btn = document.createElement("button");
                btn.type = "button";
                btn.className = "ws-chip-btn";
                btn.textContent = tr("sess_revoke", "Завершить");
                btn.addEventListener("click", async () => {
                  await fetch("/api/auth/sessions/" + encodeURIComponent(s.id), { method: "DELETE" });
                  renderSettingsShellData();
                });
                row.appendChild(btn);
              }
              sList.appendChild(row);
            }
          }
        } catch { /* ignore */ }
      }
      // PAT list
      const pList = el("pat-list");
      if (pList) {
        try {
          const r = await fetch("/api/auth/tokens");
          if (r.ok) {
            const d = await r.json();
            pList.textContent = "";
            for (const t of d.tokens || []) {
              const row = document.createElement("div");
              row.className = "settings-item-row";
              const info = document.createElement("span");
              info.textContent = `${t.name} (${t.prefix}) · ${t.status}`;
              row.appendChild(info);
              if (t.status !== "revoked") {
                const btn = document.createElement("button");
                btn.type = "button";
                btn.className = "ws-chip-btn";
                btn.textContent = "Отозвать";
                btn.addEventListener("click", async () => {
                  await fetch("/api/auth/tokens/" + encodeURIComponent(t.id), { method: "DELETE" });
                  renderSettingsShellData();
                });
                row.appendChild(btn);
              }
              pList.appendChild(row);
            }
          }
        } catch { /* ignore */ }
      }
      // Preferences
      try {
        const rp = await fetch("/api/auth/preferences");
        if (rp.ok) {
          const pd = await rp.json();
          if (el("chk-pref-cost80")) el("chk-pref-cost80").checked = Boolean(pd.cost_cap_80_email);
          if (el("chk-pref-marketing")) el("chk-pref-marketing").checked = Boolean(pd.marketing_opt_in);
          const telChk = el("chk-pref-telemetry");
          if (telChk) {
            telChk.checked = Boolean(pd.telemetry_opt_in);
            telChk.disabled = Boolean(pd.dnt_enforced || pd.offline_enforced);
          }
          if (el("pref-dnt-note")) {
            el("pref-dnt-note").textContent = pd.dnt_enforced
              ? "Заблокировано переменной окружения DO_NOT_TRACK"
              : pd.offline_enforced
                ? "Заблокировано режимом --offline"
                : "";
          }
        }
      } catch { /* ignore */ }
    }

    async function renderProfileExtras() {
      const pList = el("profile-projects-list");
      const sLine = el("profile-sentinel-status");
      if (pList) {
        try {
          const r = await fetch("/api/projects");
          if (r.ok) {
            const d = await r.json();
            const projs = d.projects || [];
            pList.textContent = "";
            if (!projs.length) {
              pList.textContent = "Проекты ещё не добавлены";
            } else {
              for (const p of projs.slice(0, 5)) {
                const row = document.createElement("div");
                row.className = "profile-project-row";
                const lbl = document.createElement("span");
                lbl.textContent = "• " + (p.name || p.id) + " (" + (p.source_type || "local") + ")";
                const openBtn = document.createElement("button");
                openBtn.type = "button";
                openBtn.className = "link-btn";
                const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
                openBtn.textContent = tr("btn_open_graph_short", "Открыть ↗");
                openBtn.addEventListener("click", async () => {
                  await fetch("/api/projects/select", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ project_id: p.id }),
                  });
                  el("auth-modal").classList.add("hidden-block");
                  toggleWorkspace(true, livingWeb, liquidGold);
                  await loadHealthAndGraph();
                });
                row.appendChild(lbl);
                row.appendChild(openBtn);
                pList.appendChild(row);
              }
            }
          }
        } catch { /* ignore */ }
      }
      if (sLine) {
        try {
          const rs = await fetch("/api/sentinel/status");
          if (rs.ok) {
            const sd = await rs.json();
            const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
            sLine.textContent = sd.ok
              ? tr("sentinel_ok", "Защита активна · нарушения не обнаружены")
              : tr("sentinel_warn", "Обнаружено срабатывание защиты · локальный режим активен");
          }
        } catch { /* ignore */ }
      }
    }

    document.querySelectorAll(".profile-tab").forEach((tabBtn) => {
      tabBtn.addEventListener("click", () => {
        const target = tabBtn.getAttribute("data-profile-tab");
        document.querySelectorAll(".profile-tab").forEach((b) => b.classList.toggle("active", b === tabBtn));
        const pAcc = el("profile-panel-account");
        const pBil = el("profile-panel-billing");
        if (pAcc) pAcc.classList.toggle("hidden-block", target !== "profile");
        if (pBil) pBil.classList.toggle("hidden-block", target !== "billing");
      });
    });

    const _FREE_BASE = [
      { text: "Безлимит локальных репозиториев, веток и worktree", isNew: false },
      { text: "MCP-сервер для Cursor, Claude Code, Antigravity и VS Code", isNew: false },
      { text: "Свои API-ключи (BYOK 0% наценки) и локальный Ollama / офлайн", isNew: false },
      { text: "Быстрый AST-граф, PageRank и контроль бюджета токенов", isNew: false },
    ];
    const _SOLO_ADDED = [
      { text: "+ Лимиты бюджета (hard cost-cap) по каждому проекту", isNew: true },
      { text: "+ Полный аудит кода, риски изменений, taint и дельта-ревью", isNew: true },
      { text: "+ Облачный бэкап правил и памяти: до 3 проектов (100 МБ)", isNew: true },
    ];
    const _CLOUD_ADDED = [
      { text: "+ Изолированные профили заказчиков и отдельные бюджеты", isNew: true },
      { text: "+ Песочница для чужих репо и готовые HTML-отчёты", isNew: true },
      { text: "+ Облако до 15 проектов (2 ГБ) + GitHub / Linear / Jira", isNew: true },
    ];
    const _TEAM_ADDED = [
      { text: "+ Общая память решений и единый реестр контрактов", isNew: true },
      { text: "+ Общие правила и квоты бюджета на команду (до 10 мест)", isNew: true },
      { text: "+ Синхронизация веток без передачи исходного кода", isNew: true },
    ];
    const FULL_PLAN_FEATURES = {
      free: _FREE_BASE,
      solo_pro: [..._FREE_BASE.map((f) => ({ ...f, isNew: false })), ..._SOLO_ADDED],
      cloud_freelance: [
        ..._FREE_BASE.map((f) => ({ ...f, isNew: false })),
        ..._SOLO_ADDED.map((f) => ({ text: f.text.replace(/^\+\s*/, ""), isNew: false })),
        ..._CLOUD_ADDED,
      ],
      small_team: [
        ..._FREE_BASE.map((f) => ({ ...f, isNew: false })),
        ..._SOLO_ADDED.map((f) => ({ text: f.text.replace(/^\+\s*/, ""), isNew: false })),
        ..._CLOUD_ADDED.map((f) => ({ text: f.text.replace(/^\+\s*/, ""), isNew: false })),
        ..._TEAM_ADDED,
      ],
    };

    function renderBillingPlans() {
      const wrap = el("billing-plans-list");
      clearChildren(wrap);
      const userPlan = (state.currentUser && state.currentUser.plan) || "free";
      const canonicalFallback = [
        { id: "free", name: "Free Local", price_monthly_usd: 0 },
        { id: "solo_pro", name: "Solo Pro", price_monthly_usd: 15 },
        { id: "cloud_freelance", name: "Cloud & Freelance", price_monthly_usd: 29 },
        { id: "small_team", name: "Small Team", price_monthly_usd: 19 },
      ];
      const basePlans = state.billingPlans && state.billingPlans.length ? state.billingPlans : canonicalFallback;
      const allPlans = [...basePlans];
      if (!allPlans.some((p) => p.id === "small_team")) {
        allPlans.push({ id: "small_team", name: "Small Team", price_monthly_usd: 19 });
      }
      for (const plan of allPlans) {
        const card = document.createElement("div");
        card.className = "plan-card" + (plan.id === "solo_pro" ? " plan-pro" : "");

        const head = document.createElement("div");
        head.className = "plan-head";
        const title = document.createElement("span");
        title.className = "plan-title";
        title.textContent = plan.name;
        const price = document.createElement("span");
        price.className = "plan-price";
        price.textContent =
          plan.id === "small_team"
            ? "+$19/место"
            : plan.price_monthly_usd > 0
              ? "$" + plan.price_monthly_usd + "/мес"
              : "$0";
        head.appendChild(title);
        head.appendChild(price);
        card.appendChild(head);

        const details = document.createElement("details");
        details.className = "plan-details";
        const summary = document.createElement("summary");
        summary.textContent = "Что входит в тариф ▾";
        details.appendChild(summary);
        const ul = document.createElement("ul");
        ul.className = "plan-features";
        const feats = FULL_PLAN_FEATURES[plan.id] || (plan.features || []).map((t) => ({ text: t, isNew: false }));
        for (const f of feats) {
          const li = document.createElement("li");
          li.textContent = f.text;
          if (f.isNew) li.className = "plan-feature-new";
          ul.appendChild(li);
        }
        details.appendChild(ul);
        card.appendChild(details);

        const btn = document.createElement("button");
        btn.type = "button";
        if (plan.id === userPlan) {
          btn.className = "ws-chip-btn";
          btn.textContent = "Текущий тариф";
          btn.disabled = true;
        } else {
          btn.className = "pill-btn pill-gold";
          btn.textContent = "Перейти на " + plan.name;
          btn.addEventListener("click", async () => {
            const st = el("billing-status");
            st.textContent = "Проверка тарифа...";
            st.classList.remove("hidden-block");
            const resp = await fetch("/api/billing/checkout-preview", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ plan_id: plan.id }),
            });
            const data = await resp.json();
            if (resp.ok && data.status === "paddle_ready" && data.client_token && data.price_id) {
              st.textContent = "Открытие Paddle Checkout (Apple Pay / Google Pay / Карты)...";
              const openPaddle = () => {
                if (!window.Paddle) return;
                if (data.environment === "sandbox") window.Paddle.Environment.set("sandbox");
                window.Paddle.Initialize({ token: data.client_token });
                window.Paddle.Checkout.open({
                  items: [{ priceId: data.price_id, quantity: 1 }],
                  customer: { email: data.user_email },
                  customData: {
                    user_id: state.currentUser ? state.currentUser.id : "",
                    user_email: data.user_email,
                    plan_id: plan.id,
                  },
                });
              };
              if (window.Paddle) {
                openPaddle();
              } else {
                const s = document.createElement("script");
                s.src = "https://cdn.paddle.com/paddle/v2/paddle.js";
                s.onload = openPaddle;
                document.head.appendChild(s);
              }
            } else {
              st.textContent = resp.ok ? data.message : humanizeApiError(resp.status, data.detail);
            }
          });
        }
        card.appendChild(btn);
        wrap.appendChild(card);
      }
    }

    async function loadAuthAndPlans() {
      const [meResp, plansResp, oauthResp] = await Promise.all([
        fetch("/api/auth/me"),
        fetch("/api/billing/plans"),
        fetch("/api/auth/oauth/providers"),
      ]);
      if (meResp.ok) {
        const meData = await meResp.json();
        state.currentUser = meData.user || null;
        state.currentQuota = meData.quota || null;
      }
      if (plansResp.ok) {
        const plansData = await plansResp.json();
        state.billingPlans = plansData.plans || [];
      }
      if (oauthResp.ok) {
        const od = await oauthResp.json();
        state.oauthProviders = od.providers || [];
      }
      renderAuthUI();
    }

    function handleOAuthClick(providerId) {
      const hint = el("oauth-hint");
      const info = (state.oauthProviders || []).find((p) => p.id === providerId);
      if (info && info.configured) {
        window.location.href = "/api/auth/oauth/" + encodeURIComponent(providerId) + "/start";
        return;
      }
      const envKey = providerId === "github" ? "GITHUB_OAUTH_CLIENT_ID / SECRET" : "GOOGLE_OAUTH_CLIENT_ID / SECRET";
      hint.textContent =
        "OAuth через " +
        (providerId === "github" ? "GitHub" : "Google") +
        " готов на бэкенде: добавьте " +
        envKey +
        " в .env, чтобы активировать вход в 1 клик.";
      hint.classList.remove("hidden-block");
    }

    el("btn-oauth-github").addEventListener("click", () => handleOAuthClick("github"));
    el("btn-oauth-google").addEventListener("click", () => handleOAuthClick("google"));

    const btnActivateLic = el("btn-activate-license");
    if (btnActivateLic) {
      btnActivateLic.addEventListener("click", async () => {
        const inp = el("inp-license-key");
        const st = el("license-status");
        const key = inp ? inp.value.trim() : "";
        if (!key) return;
        st.textContent = "Проверка ключа...";
        st.classList.remove("hidden-block");
        try {
          const resp = await fetch("/api/license/verify", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ license_key: key }),
          });
          const data = await resp.json();
          if (!resp.ok) {
            st.textContent = data.detail || "Недействительный ключ.";
            return;
          }
          st.textContent = "Лицензия активирована (" + String(data.plan || "scale").toUpperCase() + ")!";
          if (inp) inp.value = "";
          /* ---- Stage 15.10: Modular Pricing Config, Hero Live Slice, Bridge Status, Legend & Keyboard ---- */
    window.GRAPHRAG_PRICING_CONFIG = window.GRAPHRAG_PRICING_CONFIG || [
      { id: "free", tier: "Free Local", price: "$0", periodKey: "price_mo" },
      { id: "pro", tier: "Pro Cloud", price: "$24", periodKey: "price_mo", featured: true },
      { id: "lifetime", tier: "Local Lifetime", price: "$149", periodKey: "price_once" },
    ];

    const SLICE_NODES = [
      { id: "auth_mw", x: 78, y: 58, label: "AuthMiddleware", prov: "EXTRACTED", receipt: "src/middleware/auth.py:18 · callers: 2 · tests: 1" },
      { id: "billing", x: 78, y: 122, label: "BillingController", prov: "EXTRACTED", receipt: "src/billing/routes.py:64 · callers: 4 · tests: 2" },
      { id: "oauth", x: 78, y: 184, label: "OAuthCallback", prov: "INFERRED", receipt: "src/api/oauth.py:88 · callers: 1 · tests: 1" },
      { id: "verify", x: 240, y: 122, label: "verify_token()", prov: "EXTRACTED", receipt: "src/auth.py:42 · callers: 3 · tests: 2", primary: true },
      { id: "session", x: 402, y: 58, label: "SessionStore", prov: "EXTRACTED", receipt: "src/session/store.py:29 · callees: 2 · tests: 1" },
      { id: "users", x: 402, y: 122, label: "UserRepo", prov: "EXTRACTED", receipt: "src/db/users.py:104 · callees: 3 · tests: 2" },
      { id: "t_auth", x: 402, y: 184, label: "test_auth.py", prov: "EXTRACTED", receipt: "tests/test_auth.py:15 · covers verify_token()" },
    ];
    const SLICE_EDGES = [
      ["auth_mw", "verify"],
      ["billing", "verify"],
      ["oauth", "verify"],
      ["verify", "session"],
      ["verify", "users"],
      ["t_auth", "verify"],
    ];
    let activeSliceNode = "verify";

    function renderHeroSlice(focusId) {
      const svg = el("hero-slice-svg");
      if (!svg) return;
      activeSliceNode = focusId || "verify";
      while (svg.firstChild) svg.removeChild(svg.firstChild);
      const ns = "http://www.w3.org/2000/svg";
      const nodeMap = new Map(SLICE_NODES.map((n) => [n.id, n]));
      const neighbors = new Set([activeSliceNode]);
      for (const [a, b] of SLICE_EDGES) {
        if (a === activeSliceNode) neighbors.add(b);
        if (b === activeSliceNode) neighbors.add(a);
      }

      for (const [a, b] of SLICE_EDGES) {
        const na = nodeMap.get(a);
        const nb = nodeMap.get(b);
        const hit = a === activeSliceNode || b === activeSliceNode;
        const line = document.createElementNS(ns, "line");
        line.setAttribute("x1", String(na.x));
        line.setAttribute("y1", String(na.y));
        line.setAttribute("x2", String(nb.x));
        line.setAttribute("y2", String(nb.y));
        line.setAttribute("stroke", hit ? "var(--gold)" : "var(--line)");
        line.setAttribute("stroke-width", hit ? "2" : "1");
        line.setAttribute("opacity", hit ? "1" : "0.25");
        svg.appendChild(line);
      }

      for (const nd of SLICE_NODES) {
        const isFocus = nd.id === activeSliceNode;
        const isRel = neighbors.has(nd.id);
        const g = document.createElementNS(ns, "g");
        g.style.cursor = "pointer";
        const w = Math.max(106, nd.label.length * 7.2 + 16);
        const h = 28;
        const rect = document.createElementNS(ns, "rect");
        rect.setAttribute("x", String(nd.x - w / 2));
        rect.setAttribute("y", String(nd.y - h / 2));
        rect.setAttribute("width", String(w));
        rect.setAttribute("height", String(h));
        rect.setAttribute("rx", "6");
        rect.setAttribute("fill", isFocus ? "var(--gold-glow)" : "var(--bg-soft)");
        rect.setAttribute("stroke", isFocus ? "var(--gold)" : isRel ? "var(--line-interactive)" : "var(--line)");
        rect.setAttribute("stroke-width", isFocus ? "1.6" : "1");
        rect.setAttribute("opacity", isRel ? "1" : "0.4");
        g.appendChild(rect);

        const text = document.createElementNS(ns, "text");
        text.setAttribute("x", String(nd.x));
        text.setAttribute("y", String(nd.y + 4));
        text.setAttribute("text-anchor", "middle");
        text.setAttribute("fill", "var(--ink)");
        text.setAttribute("font-size", "11.5");
        text.setAttribute("font-family", "JetBrains Mono, monospace");
        text.textContent = nd.label;
        g.appendChild(text);

        g.addEventListener("click", () => renderHeroSlice(nd.id));
        svg.appendChild(g);
      }

      const cur = nodeMap.get(activeSliceNode) || SLICE_NODES[3];
      const badge = el("hero-receipt-badge");
      const link = el("hero-receipt-link");
      if (badge) {
        badge.textContent = cur.prov;
        badge.className = "provenance-badge " + (cur.prov === "EXTRACTED" ? "provenance-extracted" : "provenance-inferred");
      }
      if (link) link.textContent = cur.receipt;
    }

    renderHeroSlice("verify");
    if (el("btn-hero-demo-impact")) {
      el("btn-hero-demo-impact").addEventListener("click", () => {
        const order = ["verify", "billing", "auth_mw", "oauth"];
        const next = order[(order.indexOf(activeSliceNode) + 1) % order.length];
        renderHeroSlice(next);
      });
    }
    if (el("hero-receipt-link")) {
      el("hero-receipt-link").addEventListener("click", () => toggleWorkspace(true, livingWeb, liquidGold));
    }

    if (el("btn-open-spotlight") && el("txt-query")) {
      el("btn-open-spotlight").addEventListener("click", () => el("txt-query").focus());
    }
    if (el("btn-toggle-legend") && el("ws-legend-popover")) {
      el("btn-toggle-legend").addEventListener("click", () => {
        const willOpen = el("ws-legend-popover").classList.contains("hidden-block");
        closeAllWorkspacePanels(willOpen ? "legend" : null);
        el("ws-legend-popover").classList.toggle("hidden-block", !willOpen);
        setActiveActivityBtn(willOpen ? "btn-toggle-legend" : null);
      });
    }
    if (el("btn-empty-connect") && el("btn-open-project-modal")) {
      el("btn-empty-connect").addEventListener("click", () => el("btn-open-project-modal").click());
    }
    if (el("btn-ws-error-close") && el("ws-error-banner")) {
      el("btn-ws-error-close").addEventListener("click", () => el("ws-error-banner").classList.add("hidden-block"));
    }
    if (el("btn-ws-error-action")) {
      el("btn-ws-error-action").addEventListener("click", () => {
        if (el("ws-error-banner")) el("ws-error-banner").classList.add("hidden-block");
        openLeftDrawer(true);
      });
    }

    window.addEventListener("keydown", (e) => {
      const tag = (document.activeElement && document.activeElement.tagName) || "";
      const inInput = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        if (!state.workspaceOpen) toggleWorkspace(true, livingWeb, liquidGold);
        if (el("txt-query")) el("txt-query").focus();
      } else if (e.key === "Escape") {
        if (el("ws-legend-popover")) el("ws-legend-popover").classList.add("hidden-block");
        if (el("lang-dropdown")) el("lang-dropdown").classList.add("hidden-block");
        if (state.workspaceOpen && (state.selectedIds.size > 0 || state.seedIds.size > 0)) {
          el("btn-clear-highlight")?.click();
        }
      } else if (state.workspaceOpen && !inInput) {
        if (e.key === "Enter" && (state.hoveredNodeId || state.selectedNodeId)) {
          inspectNode(state.hoveredNodeId || state.selectedNodeId);
        } else if (e.key === "+" || e.key === "=") {
          state.zoom = Math.min(3.5, state.zoom * 1.12);
          renderGraph2D();
        } else if (e.key === "-") {
          state.zoom = Math.max(0.04, state.zoom * 0.88);
          renderGraph2D();
        } else if (e.key === "0") {
          fitGraphToView();
        }
      }
    });

    await loadAuthAndPlans();
        } catch (err) {
          st.textContent = "Ошибка: " + String(err);
        }
      });
    }

    function setAuthMode(mode) {
      state.authMode = mode;
      document.querySelectorAll(".auth-tab").forEach((b) => {
        b.classList.toggle("active", b.getAttribute("data-auth-tab") === mode);
      });
      const isReg = mode === "register";
      el("auth-name-wrap").classList.toggle("hidden-block", !isReg);
      const nameInp = el("inp-auth-name");
      if (nameInp) nameInp.required = isReg;
      const confWrap = el("auth-confirm-wrap");
      if (confWrap) confWrap.classList.toggle("hidden-block", !isReg);
      const confInp = el("inp-auth-password-confirm");
      if (confInp) confInp.required = isReg;
      const termsWrap = el("auth-terms-wrap");
      if (termsWrap) termsWrap.classList.toggle("hidden-block", !isReg);
      const forgotBtn = el("btn-forgot-password");
      if (forgotBtn) forgotBtn.classList.toggle("hidden-block", isReg);
      const forgotView = el("auth-forgot-view");
      if (forgotView) forgotView.classList.add("hidden-block");
      const formAuth = el("form-auth");
      if (formAuth) formAuth.classList.remove("hidden-block");
      const oauthSec = el("auth-oauth-section");
      if (oauthSec) oauthSec.classList.remove("hidden-block");
      const pwWrap = el("pw-strength-wrap");
      if (pwWrap) pwWrap.classList.toggle("hidden-block", !isReg);
      const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
      el("btn-auth-submit").textContent = tr(isReg ? "btn_create_acc" : "tab_login", isReg ? "Create account" : "Sign in");
      el("inp-auth-password").setAttribute("autocomplete", isReg ? "new-password" : "current-password");
      el("auth-error").classList.add("hidden-block");
      if (isReg) updatePwChecklist();
    }

    document.querySelectorAll(".auth-tab").forEach((b) => {
      b.addEventListener("click", () => setAuthMode(b.getAttribute("data-auth-tab") || "login"));
    });

    function openSettingsShell(section) {
      if (!el("settings-profile-shell")) return;
      if (el("auth-popover")) el("auth-popover").classList.add("hidden-block");
      if (el("settings-guest-banner")) {
        el("settings-guest-banner").classList.toggle("hidden-block", Boolean(state.currentUser));
      }
      if (el("sel-settings-lang")) el("sel-settings-lang").value = state.lang || "en";
      if (el("sel-settings-theme")) {
        el("sel-settings-theme").value = document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark";
      }
      if (el("sel-settings-startup")) {
        el("sel-settings-startup").value = localStorage.getItem("graphrag_startup_mode") || "hub";
      }
      if (el("sel-default-ide")) {
        el("sel-default-ide").value = localStorage.getItem("graphrag_default_ide") || "auto";
      }
      if (el("inp-ide-cli-override")) {
        el("inp-ide-cli-override").value = localStorage.getItem("graphrag_ide_override") || "";
      }
      state.settingsDirty = false;
      el("settings-profile-shell").classList.remove("hidden-block");
      if (window.location.pathname !== "/settings/profile") {
        window.history.pushState({ settings: true }, "", "/settings/profile");
      }
      if (section) {
        document.querySelectorAll(".settings-nav-btn").forEach((b) => b.classList.toggle("active", b.getAttribute("data-sec") === section));
        document.querySelectorAll(".settings-panel").forEach((p) => p.classList.toggle("hidden-block", p.getAttribute("data-panel") !== section));
      }
      if (state.currentUser) renderSettingsShellData();
    }

    function closeSettingsShell(force) {
      if (!el("settings-profile-shell")) return;
      if (!force && state.settingsDirty && el("settings-dirty-dialog")) {
        el("settings-dirty-dialog").classList.remove("hidden-block");
        return;
      }
      state.settingsDirty = false;
      if (el("settings-dirty-dialog")) el("settings-dirty-dialog").classList.add("hidden-block");
      el("settings-profile-shell").classList.add("hidden-block");
      if (window.location.pathname === "/settings/profile") {
        window.history.pushState({}, "", "/");
      }
    }

    ["inp-profile-name", "inp-ide-cli-override"].forEach((id) => {
      if (el(id)) el(id).addEventListener("input", () => { state.settingsDirty = true; });
    });
    if (el("btn-dirty-keep")) {
      el("btn-dirty-keep").addEventListener("click", () => el("settings-dirty-dialog")?.classList.add("hidden-block"));
    }
    if (el("btn-dirty-discard")) {
      el("btn-dirty-discard").addEventListener("click", () => closeSettingsShell(true));
    }
    if (el("btn-dirty-save")) {
      el("btn-dirty-save").addEventListener("click", async () => {
        if (el("btn-save-ide-prefs")) el("btn-save-ide-prefs").click();
        if (state.currentUser && el("btn-save-profile-name")) el("btn-save-profile-name").click();
        closeSettingsShell(true);
      });
    }
    if (el("btn-settings-signin")) {
      el("btn-settings-signin").addEventListener("click", () => {
        closeSettingsShell(true);
        el("auth-modal")?.classList.remove("hidden-block");
      });
    }
    if (el("sel-settings-lang")) {
      el("sel-settings-lang").addEventListener("change", (e) => applyLanguage(e.target.value));
    }
    if (el("sel-settings-theme")) {
      el("sel-settings-theme").addEventListener("change", (e) => applyTheme(e.target.value));
    }
    if (el("sel-settings-startup")) {
      el("sel-settings-startup").addEventListener("change", (e) => {
        localStorage.setItem("graphrag_startup_mode", e.target.value);
      });
    }
    if (el("btn-settings-open-mcp")) {
      el("btn-settings-open-mcp").addEventListener("click", () => {
        closeSettingsShell(true);
        el("btn-open-mcp-modal")?.click();
      });
    }
    if (el("btn-save-ide-prefs")) {
      el("btn-save-ide-prefs").addEventListener("click", () => {
        if (el("sel-default-ide")) localStorage.setItem("graphrag_default_ide", el("sel-default-ide").value);
        if (el("inp-ide-cli-override")) localStorage.setItem("graphrag_ide_override", el("inp-ide-cli-override").value.trim());
        state.settingsDirty = false;
        const st = el("ide-prefs-status");
        if (st) {
          st.textContent = "Saved";
          st.classList.remove("hidden-block", "error-line");
        }
      });
    }
    if (el("btn-detect-ides")) {
      el("btn-detect-ides").addEventListener("click", async () => {
        const list = el("ide-detect-list");
        const btn = el("btn-detect-ides");
        if (!list) return;
        btn.disabled = true;
        clearChildren(list);
        try {
          const resp = await fetch("/api/system/ides");
          const data = resp.ok ? await resp.json() : { ides: [] };
          for (const item of data.ides || []) {
            const row = document.createElement("div");
            row.className = "settings-row-between";
            const left = document.createElement("div");
            const nm = document.createElement("div");
            nm.className = "field-label";
            nm.textContent = item.name;
            const p = document.createElement("div");
            p.className = "field-hint";
            p.textContent = item.mcp_config;
            left.appendChild(nm);
            left.appendChild(p);
            const badge = document.createElement("span");
            badge.className = "fact-badge";
            badge.textContent = item.installed ? "Detected" : "Not found";
            row.appendChild(left);
            row.appendChild(badge);
            list.appendChild(row);
          }
        } finally {
          btn.disabled = false;
        }
      });
    }
    if (el("btn-refresh-entitlements")) {
      el("btn-refresh-entitlements").addEventListener("click", async () => {
        await loadAuthAndPlans();
        if (state.currentUser) renderSettingsShellData();
      });
    }

    document.querySelectorAll(".settings-nav-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const sec = btn.getAttribute("data-sec");
        document.querySelectorAll(".settings-nav-btn").forEach((b) => b.classList.toggle("active", b === btn));
        document.querySelectorAll(".settings-panel").forEach((p) => p.classList.toggle("hidden-block", p.getAttribute("data-panel") !== sec));
      });
    });

    if (el("btn-settings-back")) el("btn-settings-back").addEventListener("click", () => closeSettingsShell(false));
    if (el("btn-settings-theme")) el("btn-settings-theme").addEventListener("click", () => el("btn-theme") && el("btn-theme").click());
    if (el("btn-popover-settings")) el("btn-popover-settings").addEventListener("click", () => openSettingsShell("profile"));
    if (el("btn-popover-billing")) {
      el("btn-popover-billing").addEventListener("click", () => {
        if (el("auth-popover")) el("auth-popover").classList.add("hidden-block");
        renderBillingPlans();
        if (el("billing-modal")) el("billing-modal").classList.remove("hidden-block");
      });
    }
    async function performLogout() {
      await fetch("/api/auth/logout", { method: "POST" });
      state.currentUser = null;
      if (el("inp-auth-name")) el("inp-auth-name").value = "";
      if (el("inp-auth-email")) el("inp-auth-email").value = "";
      if (el("inp-auth-password")) el("inp-auth-password").value = "";
      if (el("billing-status")) el("billing-status").classList.add("hidden-block");
      if (el("oauth-hint")) el("oauth-hint").classList.add("hidden-block");
      closeSettingsShell();
      renderAuthUI();
      state.desktopGuestMode = false;
      state.desktopProjectEntered = false;
      try { sessionStorage.removeItem("graphrag_desktop_guest"); } catch (_) {}
      if (typeof updateDesktopOnboarding === "function") updateDesktopOnboarding();
      await loadHealthAndGraph();
    }

    if (el("btn-popover-logout")) {
      el("btn-popover-logout").addEventListener("click", performLogout);
    }

    document.addEventListener("click", (e) => {
      const pop = el("auth-popover");
      const btn = el("btn-auth");
      if (pop && !pop.classList.contains("hidden-block") && !pop.contains(e.target) && e.target !== btn) {
        pop.classList.add("hidden-block");
      }
    });
    document.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === ",") {
        e.preventDefault();
        openSettingsShell("profile");
      } else if (e.key === "Escape") {
        if (el("auth-popover")) el("auth-popover").classList.add("hidden-block");
        if (el("settings-profile-shell") && !el("settings-profile-shell").classList.contains("hidden-block")) {
          closeSettingsShell();
        }
      }
    });

    let _hoverPopTimer = null;
    const btnAuthEl = el("btn-auth");
    const popEl = el("auth-popover");
    if (btnAuthEl && popEl) {
      const showPop = () => {
        if (!state.currentUser) return;
        clearTimeout(_hoverPopTimer);
        renderAuthUI();
        popEl.classList.remove("hidden-block");
      };
      const hidePopSoon = () => {
        clearTimeout(_hoverPopTimer);
        _hoverPopTimer = setTimeout(() => popEl.classList.add("hidden-block"), 180);
      };
      btnAuthEl.addEventListener("mouseenter", showPop);
      btnAuthEl.addEventListener("mouseleave", hidePopSoon);
      popEl.addEventListener("mouseenter", () => clearTimeout(_hoverPopTimer));
      popEl.addEventListener("mouseleave", hidePopSoon);
      btnAuthEl.addEventListener("click", () => {
        el("auth-error").classList.add("hidden-block");
        el("billing-status").classList.add("hidden-block");
        renderAuthUI();
        if (state.currentUser) {
          openSettingsShell("profile");
        } else {
          el("auth-modal").classList.remove("hidden-block");
        }
      });
    }
    document.querySelectorAll(".btn-open-auth-cta").forEach((cta) => {
      cta.addEventListener("click", () => {
        el("auth-error").classList.add("hidden-block");
        el("billing-status").classList.add("hidden-block");
        renderAuthUI();
        if (state.currentUser && el("billing-modal")) {
          el("billing-modal").classList.remove("hidden-block");
        } else {
          el("auth-modal").classList.remove("hidden-block");
        }
      });
    });
    const btnTogglePlansTable = el("btn-toggle-plans-table");
    if (btnTogglePlansTable) {
      btnTogglePlansTable.addEventListener("click", () => {
        const rows = document.querySelectorAll("#plans-compare-table .plans-extra-row");
        const expanded = btnTogglePlansTable.getAttribute("data-expanded") === "1";
        rows.forEach((r) => r.classList.toggle("hidden-block", expanded));
        btnTogglePlansTable.setAttribute("data-expanded", expanded ? "0" : "1");
        const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
        btnTogglePlansTable.textContent = expanded
          ? tr("plans_expand_btn", "Показать все функции ▾")
          : tr("plans_collapse_btn", "Свернуть ▴");
      });
    }
    const btnOpenBilling = el("btn-open-billing-modal");
    if (btnOpenBilling && el("billing-modal")) {
      btnOpenBilling.addEventListener("click", () => {
        el("auth-modal").classList.add("hidden-block");
        renderBillingPlans();
        el("billing-modal").classList.remove("hidden-block");
      });
    }
    const btnCloseBilling = el("btn-close-billing-modal");
    if (btnCloseBilling && el("billing-modal")) {
      btnCloseBilling.addEventListener("click", () => {
        el("billing-modal").classList.add("hidden-block");
      });
      el("billing-modal").addEventListener("click", (e) => {
        if (e.target === el("billing-modal")) el("billing-modal").classList.add("hidden-block");
      });
    }
    if (el("btn-auth-continue-local")) {
      el("btn-auth-continue-local").addEventListener("click", () => {
        el("auth-modal")?.classList.add("hidden-block");
      });
    }
    el("btn-close-auth-modal").addEventListener("click", () => {
      el("auth-modal").classList.add("hidden-block");
    });
    el("auth-modal").addEventListener("click", (e) => {
      if (e.target === el("auth-modal")) el("auth-modal").classList.add("hidden-block");
    });

    el("form-auth").addEventListener("submit", async (e) => {
      e.preventDefault();
      const errEl = el("auth-error");
      const btn = el("btn-auth-submit");
      errEl.classList.add("hidden-block");
      btn.disabled = true;
      try {
        const endpoint = state.authMode === "register" ? "/api/auth/register" : "/api/auth/login";
        const body = {
          email: el("inp-auth-email").value.trim(),
          password: el("inp-auth-password").value,
        };
        if (state.authMode === "register") {
          const dispName = el("inp-auth-name").value.trim();
          const pw1 = body.password;
          const pw2 = (el("inp-auth-password-confirm") && el("inp-auth-password-confirm").value) || "";
          const termsOk = Boolean(el("chk-auth-terms") && el("chk-auth-terms").checked);
          if (dispName.length < 2 || dispName.length > 60) {
            throw new Error("Имя должно содержать от 2 до 60 символов.");
          }
          if (/(https?:\/\/|www\.|[<>])/i.test(dispName)) {
            throw new Error("Имя не должно содержать ссылки или HTML.");
          }
          if (pw1 !== pw2) {
            throw new Error("Пароли не совпадают.");
          }
          if (!termsOk) {
            throw new Error("Необходимо принять Условия использования и Политику конфиденциальности.");
          }
          body.display_name = dispName;
          body.accept_terms = true;
        }
        const resp = await fetch(endpoint, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        const data = await resp.json();
        if (!resp.ok) {
          throw new Error(data.detail || "Ошибка авторизации (" + resp.status + ")");
        }
        state.currentUser = data.user || null;
        state.isFreshRegistration = state.authMode === "register";
        if (state.isFreshRegistration) {
          try { localStorage.removeItem("graphrag_tour_done"); } catch (_) {}
        } else {
          try { localStorage.setItem("graphrag_tour_done", "1"); } catch (_) {}
        }
        el("inp-auth-password").value = "";
        renderAuthUI();
        if (state.isDesktopApp && !state.desktopProjectEntered) {
          el("auth-modal")?.classList.add("hidden-block");
          if (typeof updateDesktopOnboarding === "function") updateDesktopOnboarding();
        }
        if (data.dev_verification_code) {
          const vst = el("verify-code-status");
          if (vst) {
            vst.textContent = "Dev-код подтверждения (SMTP не задан): " + data.dev_verification_code;
            vst.classList.remove("hidden-block");
          }
        }
        await loadHealthAndGraph();
      } catch (err) {
        const raw = String(err.message || err);
        const low = raw.toLowerCase();
        const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
        if (low.includes("invalid email") || low.includes("invalid credentials") || low.includes("неверный email")) {
          errEl.textContent = tr("err_invalid_creds", raw);
        } else if (low.includes("already exists") || low.includes("already registered")) {
          errEl.textContent = tr("err_email_taken", raw);
        } else if (low.includes("too many") || low.includes("rate limit")) {
          errEl.textContent = tr("err_rate_limit", raw);
        } else {
          errEl.textContent = raw;
        }
        errEl.classList.remove("hidden-block");
      } finally {
        btn.disabled = false;
      }
    });

    const btnSaveProfName = el("btn-save-profile-name");
    if (btnSaveProfName) {
      btnSaveProfName.addEventListener("click", async () => {
        const st = el("profile-name-status");
        const name = ((el("inp-profile-name") && el("inp-profile-name").value) || "").trim();
        st.classList.remove("hidden-block", "error-line");
        try {
          const r = await fetch("/api/auth/profile", {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ display_name: name }),
          });
          const d = await r.json();
          if (!r.ok) throw new Error(d.detail || "Ошибка сохранения");
          state.currentUser = d.user;
          st.textContent = "OK ✓";
          renderAuthUI();
        } catch (err) {
          st.textContent = err.message;
          st.classList.add("error-line");
        }
      });
    }

    const btnChangePw = el("btn-change-pw");
    if (btnChangePw) {
      btnChangePw.addEventListener("click", async () => {
        const st = el("profile-pw-status");
        const curPw = (el("inp-cur-pw") && el("inp-cur-pw").value) || "";
        const newPw = (el("inp-new-pw") && el("inp-new-pw").value) || "";
        st.classList.remove("hidden-block", "error-line");
        try {
          const r = await fetch("/api/auth/change-password", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ current_password: curPw, new_password: newPw }),
          });
          const d = await r.json();
          if (!r.ok) throw new Error(d.detail || "Ошибка смены пароля");
          if (el("inp-cur-pw")) el("inp-cur-pw").value = "";
          if (el("inp-new-pw")) el("inp-new-pw").value = "";
          st.textContent = d.message;
        } catch (err) {
          st.textContent = err.message;
          st.classList.add("error-line");
        }
      });
    }

    const btnSudoVerify = el("btn-sudo-verify");
    if (btnSudoVerify) {
      btnSudoVerify.addEventListener("click", async () => {
        const val = (el("inp-sudo-secret") && el("inp-sudo-secret").value) || "";
        const st = el("sudo-msg");
        st.classList.remove("hidden-block", "error-line");
        const body = /^\d{6}$/.test(val.trim()) ? { code: val.trim() } : { password: val };
        const r = await fetch("/api/auth/sudo/verify", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        const d = await r.json();
        if (!r.ok) {
          st.textContent = d.detail || "Ошибка sudo";
          st.classList.add("error-line");
          return;
        }
        if (el("inp-sudo-secret")) el("inp-sudo-secret").value = "";
        st.textContent = "Защищённый режим активен (15 мин)";
        renderSettingsShellData();
      });
    }
    if (el("btn-sudo-exit")) {
      el("btn-sudo-exit").addEventListener("click", async () => {
        await fetch("/api/auth/sudo/exit", { method: "POST" });
        renderSettingsShellData();
      });
    }
    if (el("btn-revoke-other-sessions")) {
      el("btn-revoke-other-sessions").addEventListener("click", async () => {
        const st = el("sessions-status");
        const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
        const r = await fetch("/api/auth/sessions/revoke-others", { method: "POST" });
        const d = await r.json();
        st.textContent = r.ok
          ? `OK (${d.revoked})`
          : r.status === 403
            ? tr("err_need_sudo", "Сначала подтвердите доступ в разделе «Безопасность и сессии» (15 мин).")
            : d.detail;
        st.classList.remove("hidden-block");
        st.classList.toggle("error-line", !r.ok);
        if (r.ok) renderSettingsShellData();
      });
    }
    if (el("btn-create-pat")) {
      el("btn-create-pat").addEventListener("click", async () => {
        const name = ((el("inp-pat-name") && el("inp-pat-name").value) || "").trim();
        const kind = (el("sel-pat-kind") && el("sel-pat-kind").value) || "cli";
        const ttl = Number((el("sel-pat-ttl") && el("sel-pat-ttl").value) || 90);
        const st = el("pat-secret-once");
        const r = await fetch("/api/auth/tokens", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name, kind, ttl_days: ttl }),
        });
        const d = await r.json();
        st.textContent = r.ok ? `Сохраните токен сейчас (повторный показ невозможен): ${d.token}` : d.detail;
        st.classList.remove("hidden-block");
        st.classList.toggle("error-line", !r.ok);
        if (r.ok && el("inp-pat-name")) el("inp-pat-name").value = "";
        if (r.ok) renderSettingsShellData();
      });
    }
    if (el("btn-revoke-all-pats")) {
      el("btn-revoke-all-pats").addEventListener("click", async () => {
        const st = el("pat-secret-once");
        const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
        const r = await fetch("/api/auth/tokens/revoke-all", { method: "POST" });
        const d = await r.json();
        st.textContent = r.ok
          ? `OK (${d.revoked})`
          : r.status === 403
            ? tr("err_need_sudo", "Сначала подтвердите доступ в разделе «Безопасность и сессии» (15 мин).")
            : d.detail;
        st.classList.remove("hidden-block");
        st.classList.toggle("error-line", !r.ok);
        if (r.ok) renderSettingsShellData();
      });
    }
    let selectedByokProv = "gemini";
    document.querySelectorAll(".byok-provider-card").forEach((card) => {
      card.addEventListener("click", () => {
        selectedByokProv = card.getAttribute("data-byok-prov") || "gemini";
        document.querySelectorAll(".byok-provider-card").forEach((c) => c.classList.toggle("active", c === card));
        const lbl = el("byok-selected-label");
        const title = card.querySelector(".byok-prov-name");
        if (lbl && title) lbl.textContent = title.textContent + " · API Key";
        if (el("byok-check-status")) el("byok-check-status").classList.add("hidden-block");
      });
    });

    if (el("btn-byok-check")) {
      el("btn-byok-check").addEventListener("click", async () => {
        const prov = selectedByokProv;
        const key = (el("inp-byok-check-key") && el("inp-byok-check-key").value) || "";
        const st = el("byok-check-status");
        const r = await fetch("/api/providers/verify", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ provider: prov, api_key: key }),
        });
        const d = await r.json();
        const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
        let msg = "";
        if (!r.ok) {
          msg = d.detail || "Error";
        } else if (d.provider === "ollama") {
          msg = tr("byok_ollama_ok", "Ollama работает локально без API-ключа.");
        } else if (d.error_code === "bad_prefix") {
          msg = tr("byok_err_prefix", "Неверный формат: ключ должен начинаться с") + " " + d.expected_prefix + "...";
        } else if (d.error_code === "too_short") {
          msg = tr("byok_err_short", "Ключ слишком короткий — проверьте, что скопировали его полностью.");
        } else {
          msg = tr("byok_fmt_ok", "Формат ключа корректен.");
        }
        st.textContent = msg;
        st.classList.remove("hidden-block");
        st.classList.toggle("error-line", !r.ok || !d.ok);
      });
    }
    const savePrefs = async () => {
      await fetch("/api/auth/preferences", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          cost_cap_80_email: Boolean(el("chk-pref-cost80") && el("chk-pref-cost80").checked),
          marketing_opt_in: Boolean(el("chk-pref-marketing") && el("chk-pref-marketing").checked),
          telemetry_opt_in: Boolean(el("chk-pref-telemetry") && el("chk-pref-telemetry").checked),
        }),
      });
      renderSettingsShellData();
    };
    if (el("chk-pref-cost80")) el("chk-pref-cost80").addEventListener("change", savePrefs);
    if (el("chk-pref-marketing")) el("chk-pref-marketing").addEventListener("change", savePrefs);
    if (el("chk-pref-telemetry")) el("chk-pref-telemetry").addEventListener("change", savePrefs);
    if (el("btn-paddle-portal")) {
      el("btn-paddle-portal").addEventListener("click", async () => {
        const st = el("portal-status");
        const r = await fetch("/api/billing/customer-portal");
        const d = await r.json();
        if (d.configured && d.url) {
          window.open(d.url, "_blank", "noopener");
        } else {
          st.textContent = d.message;
          st.classList.remove("hidden-block");
        }
      });
    }
    if (el("btn-gdpr-export")) {
      el("btn-gdpr-export").addEventListener("click", () => {
        window.location.href = "/api/auth/gdpr-export";
      });
    }
    if (el("btn-open-delete-dialog") && el("delete-account-alertdialog")) {
      el("btn-open-delete-dialog").addEventListener("click", () => {
        el("delete-account-alertdialog").classList.remove("hidden-block");
        if (el("btn-cancel-delete-dialog")) el("btn-cancel-delete-dialog").focus();
      });
    }
    if (el("btn-cancel-delete-dialog") && el("delete-account-alertdialog")) {
      el("btn-cancel-delete-dialog").addEventListener("click", () => {
        el("delete-account-alertdialog").classList.add("hidden-block");
      });
    }

    const btnDeleteAcc = el("btn-delete-account");
    if (btnDeleteAcc) {
      btnDeleteAcc.addEventListener("click", async () => {
        const st = el("profile-delete-status");
        const confirmEmail = ((el("inp-delete-confirm-email") && el("inp-delete-confirm-email").value) || "").trim();
        const irrev = Boolean(el("chk-del-irreversible") && el("chk-del-irreversible").checked);
        const subMode = (el("sel-del-sub-mode") && el("sel-del-sub-mode").value) || "end_of_period";
        st.classList.remove("hidden-block", "error-line");
        if (!irrev) {
          st.textContent = "Подтвердите чекбокс необратимости удаления.";
          st.classList.add("error-line");
          return;
        }
        try {
          const r = await fetch("/api/auth/delete-account", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ confirm_email: confirmEmail, cancel_subscription_mode: subMode }),
          });
          const d = await r.json();
          if (!r.ok) throw new Error(d.detail || "Ошибка удаления");
          if (el("delete-account-alertdialog")) el("delete-account-alertdialog").classList.add("hidden-block");
          closeSettingsShell();
          state.currentUser = null;
          state.currentQuota = null;
          renderAuthUI();
          await loadHealthAndGraph();
        } catch (err) {
          st.textContent = err.message;
          st.classList.add("error-line");
        }
      });
    }

    if (window.location.pathname === "/settings/profile" && state.currentUser) {
      openSettingsShell("profile");
    }

    if (el("btn-auth-logout")) {
      el("btn-auth-logout").addEventListener("click", performLogout);
    }

    /* ---- Stage 10B: Password Strength Meter, Eye Toggles, Checklist & Password Reset ---- */
    document.addEventListener("click", (e) => {
      const eye = e.target && e.target.closest ? e.target.closest(".pw-eye-btn") : null;
      if (!eye) return;
      e.preventDefault();
      const targetId = eye.getAttribute("data-toggle-pw");
      const inp = targetId ? el(targetId) : null;
      if (!inp) return;
      const nextType = inp.type === "password" ? "text" : "password";
      inp.type = nextType;
      eye.classList.toggle("active", nextType === "text");
    });

    function updatePwChecklist() {
      if (state.authMode !== "register") return;
      const pw = (el("inp-auth-password") && el("inp-auth-password").value) || "";
      const pw2 = (el("inp-auth-password-confirm") && el("inp-auth-password-confirm").value) || "";
      const email = ((el("inp-auth-email") && el("inp-auth-email").value) || "").trim().toLowerCase();
      const emailPrefix = email.split("@")[0] || "";

      const lenOk = pw.length >= 8;
      const mixOk = /\d/.test(pw) && /[A-Za-zА-Яа-яЁёІіЇїЄє]/.test(pw);
      const notEmailOk = pw.length > 0 && (emailPrefix.length < 3 || !pw.toLowerCase().includes(emailPrefix));
      const matchOk = pw.length > 0 && pw === pw2;

      let score = 0;
      if (lenOk) score++;
      if (pw.length >= 10 && /[A-ZА-ЯЁІЇЄ]/.test(pw)) score++;
      if (mixOk) score++;
      if (/[^A-Za-z0-9\s]/.test(pw)) score++;
      const bar = el("pw-strength-bar");
      const lbl = el("pw-strength-label");
      const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
      const colors = [
        "var(--status-error-text, #ef4444)",
        "var(--status-error-text, #ef4444)",
        "var(--status-warning-text, #f59e0b)",
        "var(--status-success-text, #22c55e)",
        "var(--status-success-text, #10b981)",
      ];
      const names = [
        tr("pw_lvl_0", "Слабый"),
        tr("pw_lvl_1", "Слабый (нужны буквы + цифры)"),
        tr("pw_lvl_2", "Средний"),
        tr("pw_lvl_3", "Хороший"),
        tr("pw_lvl_4", "Надёжный ✓"),
      ];
      if (bar) {
        bar.style.width = (score * 25) + "%";
        bar.style.background = colors[score];
      }
      if (lbl) lbl.textContent = names[score];

      const map = { len: lenOk, mix: mixOk, email: notEmailOk, match: matchOk };
      document.querySelectorAll("#pw-checklist li").forEach((li) => {
        const key = li.getAttribute("data-check");
        li.classList.toggle("ok", Boolean(key && map[key]));
      });
    }

    const emailInp = el("inp-auth-email");
    if (emailInp) {
      emailInp.addEventListener("input", () => {
        const val = emailInp.value.trim();
        const hint = el("auth-email-hint");
        if (hint) {
          const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
          const valid = !val || /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(val);
          hint.textContent = valid ? "" : tr("err_email_fmt", "Проверьте формат email (например, name@company.com)");
          hint.classList.toggle("hidden-block", valid);
        }
        updatePwChecklist();
      });
    }
    const pwInp = el("inp-auth-password");
    if (pwInp) pwInp.addEventListener("input", updatePwChecklist);
    const pwConfInp = el("inp-auth-password-confirm");
    if (pwConfInp) pwConfInp.addEventListener("input", updatePwChecklist);

    const btnForgot = el("btn-forgot-password");
    const btnBackLogin = el("btn-back-to-login");
    if (btnForgot) {
      btnForgot.addEventListener("click", () => {
        el("form-auth").classList.add("hidden-block");
        if (el("auth-oauth-section")) el("auth-oauth-section").classList.add("hidden-block");
        el("auth-forgot-view").classList.remove("hidden-block");
        if (el("inp-forgot-email") && el("inp-auth-email")) {
          el("inp-forgot-email").value = el("inp-auth-email").value.trim();
        }
      });
    }
    if (btnBackLogin) {
      btnBackLogin.addEventListener("click", () => {
        el("auth-forgot-view").classList.add("hidden-block");
        el("form-auth").classList.remove("hidden-block");
        if (el("auth-oauth-section")) el("auth-oauth-section").classList.remove("hidden-block");
      });
    }
    const btnSendReset = el("btn-send-reset-code");
    if (btnSendReset) {
      btnSendReset.addEventListener("click", async () => {
        const st = el("forgot-status");
        const email = ((el("inp-forgot-email") && el("inp-forgot-email").value) || "").trim();
        if (!email) return;
        st.textContent = "Отправка кода...";
        st.classList.remove("hidden-block", "error-line");
        try {
          const r = await fetch("/api/auth/forgot-password", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ email }),
          });
          const d = await r.json();
          if (!r.ok) throw new Error(d.detail || "Ошибка отправки");
          st.textContent = d.dev_reset_code ? d.message + " (Dev-код: " + d.dev_reset_code + ")" : d.message;
          if (el("forgot-step-2")) el("forgot-step-2").classList.remove("hidden-block");
        } catch (err) {
          st.textContent = err.message;
          st.classList.add("error-line");
        }
      });
    }
    const btnConfirmReset = el("btn-confirm-reset");
    if (btnConfirmReset) {
      btnConfirmReset.addEventListener("click", async () => {
        const st = el("forgot-status");
        const email = ((el("inp-forgot-email") && el("inp-forgot-email").value) || "").trim();
        const code = ((el("inp-reset-code") && el("inp-reset-code").value) || "").trim();
        const pw1 = (el("inp-reset-new-pw") && el("inp-reset-new-pw").value) || "";
        const pw2 = (el("inp-reset-new-pw2") && el("inp-reset-new-pw2").value) || "";
        st.classList.remove("hidden-block", "error-line");
        if (pw1 !== pw2) {
          st.textContent = "Пароли не совпадают.";
          st.classList.add("error-line");
          return;
        }
        try {
          const r = await fetch("/api/auth/reset-password", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ email, code, new_password: pw1 }),
          });
          const d = await r.json();
          if (!r.ok) throw new Error(d.detail || "Ошибка сброса пароля");
          st.textContent = d.message;
          if (el("inp-auth-email")) el("inp-auth-email").value = email;
          setTimeout(() => {
            if (btnBackLogin) btnBackLogin.click();
          }, 1200);
        } catch (err) {
          st.textContent = err.message;
          st.classList.add("error-line");
        }
      });
    }

    const btnVerify = el("btn-verify-code");
    if (btnVerify) {
      btnVerify.addEventListener("click", async () => {
        const code = (el("inp-verify-code").value || "").trim();
        const st = el("verify-code-status");
        st.classList.remove("hidden-block");
        const resp = await fetch("/api/auth/verify-email", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ code }),
        });
        const data = await resp.json();
        if (!resp.ok) {
          st.textContent = data.detail || "Неверный или просроченный код.";
          st.classList.add("error-line");
          return;
        }
        st.classList.remove("error-line");
        state.currentUser = data.user || state.currentUser;
        st.textContent = "Email подтверждён ✓";
        showToast("Email успешно подтверждён ✓", "success");
        renderAuthUI();
      });
    }

    const btnResend = el("btn-resend-code");
    if (btnResend) {
      btnResend.addEventListener("click", async () => {
        const st = el("verify-code-status");
        st.classList.remove("hidden-block");
        const resp = await fetch("/api/auth/resend-code", { method: "POST" });
        const data = await resp.json();
        if (!resp.ok) {
          st.textContent = data.detail || "Неверный или просроченный код.";
          st.classList.add("error-line");
          return;
        }
        st.classList.remove("error-line");
        st.textContent = data.dev_verification_code
          ? "Новый dev-код: " + data.dev_verification_code
          : "Код отправлен на вашу почту ✓";
      });
    }

    const btnDetectKey = el("btn-detect-api-key");
    if (btnDetectKey) {
      btnDetectKey.addEventListener("click", async () => {
        const key = (el("inp-api-key").value || "").trim();
        const baseUrl = (el("inp-custom-base-url").value || "").trim() || null;
        const st = el("detect-key-status");
        st.classList.remove("hidden-block");
        if (!key) {
          st.textContent = "Вставьте API-ключ в поле выше.";
          return;
        }
        st.textContent = "Проверка ключа и загрузка моделей...";
        btnDetectKey.disabled = true;
        try {
          const resp = await fetch("/api/providers/detect", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ api_key: key, base_url: baseUrl }),
          });
          const data = await resp.json();
          if (!resp.ok) {
            const msg = humanizeApiError(resp.status, data.detail);
            st.textContent = msg;
            showToast(msg, "error");
            return;
          }
          if (data.needs_base_url) {
            el("custom-baseurl-wrap").classList.remove("hidden-block");
          }
          if (!data.ok) {
            st.textContent = data.error || "Ключ не подтверждён.";
            showToast(data.error || "Ключ не подтверждён.", "error");
            return;
          }
          const prov = data.detected && data.detected.provider === "gemini" ? "gemini" : "openai";
          el("sel-provider").value = prov;
          const selModel = el("sel-model");
          if (data.embedding_models && data.embedding_models.length > 0 && selModel) {
            clearChildren(selModel);
            for (const m of data.embedding_models) {
              const opt = document.createElement("option");
              opt.value = m.id;
              opt.textContent = m.label + (m.recommended ? " ★" : "");
              selModel.appendChild(opt);
            }
          }
          const msg =
            (data.detected ? data.detected.label : prov) +
            " ✓ · найдено " +
            (data.embedding_models ? data.embedding_models.length : 0) +
            " моделей эмбеддингов";
          st.textContent = msg;
          showToast(msg, "success");
        } catch (err) {
          st.textContent = humanizeApiError(500, String(err));
        } finally {
          btnDetectKey.disabled = false;
        }
      });
    }

    /* ---- Stage 6.1: Graph / Tree Switcher & First-Visit Onboarding Tour ---- */
    function getTourSteps() {
      const l = state.lang || "en";
      const pick = (ru, uk, en) => (l === "uk" ? uk : l === "en" ? en : ru);
      return [
        {
          targetId: "btn-open-project-modal",
          title: pick("1. Подключите репозиторий", "1. Підключіть репозиторій", "1. Connect your repository"),
          body: pick(
            "Нажмите «+ Проект», чтобы открыть папку, клонировать GitHub-репозиторий или загрузить ZIP. Граф построится за 1–5 секунд.",
            "Натисніть «+ Проєкт», щоб відкрити папку, клонувати GitHub-репозиторій або завантажити ZIP. Граф побудується за 1–5 секунд.",
            "Click '+ Project' to open a local folder, clone a GitHub repo, or upload a ZIP archive. The graph builds in 1–5 seconds."
          ),
        },
        {
          targetId: "layout-toggle-group",
          title: pick("2. Режим «Граф» и «Дерево»", "2. Режим «Граф» і «Дерево»", "2. Graph & Tree views"),
          body: pick(
            "Переключайтесь между картой зависимостей и иерархическим деревом. При приближении колесом мыши раскрываются методы и связи.",
            "Перемикайтеся між картою залежностей та ієрархічним деревом. При наближенні колесом миші розкриваються методи та зв'язки.",
            "Switch between the dependency map and hierarchical tree. Zoom in with the mouse wheel to reveal methods and call edges."
          ),
        },
        {
          targetId: "spotlight-form",
          title: pick("3. Умный поиск Spotlight", "3. Розумний пошук Spotlight", "3. Smart Spotlight search"),
          body: pick(
            "Задайте вопрос внизу — GraphRAG подсветит ключевые узлы и радиус поражения. Клик по узлу открывает исходный код.",
            "Поставте запитання внизу — GraphRAG підсвітить ключові вузли та радіус ураження. Клік по вузлу відкриває вихідний код.",
            "Ask a question below — GraphRAG highlights key nodes and blast radius. Click any node to inspect its source code."
          ),
        },
        {
          targetId: "btn-open-mcp-modal",
          title: pick("4. Подключите AI-агента через MCP", "4. Підключіть AI-агента через MCP", "4. Connect your AI agent via MCP"),
          body: pick(
            "Подключите MCP в 1 клик или скопируйте JSON для Cursor, Antigravity или Claude Code — агент сможет читать граф вашего кода.",
            "Підключіть MCP в 1 клік або скопіюйте JSON для Cursor, Antigravity чи Claude Code — агент зможе читати граф вашого коду.",
            "Connect MCP in 1 click or copy JSON for Cursor, Antigravity, or Claude Code so your agent can query the code graph."
          ),
        },
        {
          targetId: "btn-support-fab",
          title: pick("5. AI-поддержка всегда рядом", "5. AI-підтримка завжди поруч", "5. AI Support always available"),
          body: pick(
            "Если возникнет вопрос по настройке, ключам или ошибкам — откройте «AI Поддержка» в верхней панели.",
            "Якщо виникне питання щодо налаштування, ключів чи помилок — відкрийте «AI Підтримка» у верхній панелі.",
            "If you have any question about setup, keys, or errors, open 'AI Support' in the top bar."
          ),
        },
      ];
    }
    let tourIdx = -1;

    function positionTourRing(targetId) {
      const ring = el("tour-ring");
      const target = el(targetId);
      if (!ring || !target) return;
      const rect = target.getBoundingClientRect();
      if (rect.width === 0 || rect.height === 0) {
        ring.classList.add("hidden-block");
        return;
      }
      ring.style.left = (rect.left - 5) + "px";
      ring.style.top = (rect.top - 5) + "px";
      ring.style.width = (rect.width + 10) + "px";
      ring.style.height = (rect.height + 10) + "px";
      ring.classList.remove("hidden-block");
    }

    function repositionActiveTour() {
      const steps = getTourSteps();
      if (tourIdx >= 0 && tourIdx < steps.length) {
        positionTourRing(steps[tourIdx].targetId);
      }
    }

    function showTourStep(idx) {
      const steps = getTourSteps();
      if (idx < 0 || idx >= steps.length) {
        closeOnboardingTour(true);
        return;
      }
      tourIdx = idx;
      const l = state.lang || "en";
      const pick = (ru, uk, en) => (l === "uk" ? uk : l === "en" ? en : ru);
      const step = steps[idx];
      el("tour-step-badge").textContent = pick("ШАГ ", "КРОК ", "STEP ") + (idx + 1) + pick(" ИЗ ", " З ", " OF ") + steps.length;
      el("tour-title").textContent = step.title;
      el("tour-body").textContent = step.body;
      el("btn-tour-skip").textContent = pick("Пропустить", "Пропустити", "Skip");
      el("btn-tour-prev").textContent = pick("← Назад", "← Назад", "← Back");
      el("btn-tour-prev").style.visibility = idx === 0 ? "hidden" : "visible";
      el("btn-tour-next").textContent = idx === steps.length - 1 ? pick("Готово ✓", "Готово ✓", "Done ✓") : pick("Далее →", "Далі →", "Next →");
      el("tour-card").classList.remove("hidden-block");
      positionTourRing(step.targetId);
    }

    closeOnboardingTour = function (markDone) {
      tourIdx = -1;
      el("tour-card").classList.add("hidden-block");
      el("tour-ring").classList.add("hidden-block");
      if (markDone) {
        localStorage.setItem("graphrag_tour_done", "1");
      }
    };

    maybeStartOnboardingTour = function () {
      if (state.currentUser && !state.isFreshRegistration) {
        try { localStorage.setItem("graphrag_tour_done", "1"); } catch (_) {}
        return;
      }
      if (!localStorage.getItem("graphrag_tour_done")) {
        setTimeout(() => {
          if (state.workspaceOpen) showTourStep(0);
        }, 550);
      }
    };

    el("btn-replay-tour").addEventListener("click", () => showTourStep(0));
    el("btn-tour-skip").addEventListener("click", () => closeOnboardingTour(true));
    el("btn-tour-prev").addEventListener("click", () => showTourStep(tourIdx - 1));
    el("btn-tour-next").addEventListener("click", () => {
      const steps = getTourSteps();
      if (tourIdx >= steps.length - 1) {
        closeOnboardingTour(true);
      } else {
        showTourStep(tourIdx + 1);
      }
    });

    document.querySelectorAll(".ws-act-btn").forEach((btn) => {
      const t = btn.getAttribute("title");
      if (t) {
        btn.setAttribute("data-tooltip", t);
        btn.removeAttribute("title");
      }
    });

    let activeDiagramType = "flowchart";
    let activeDiagramDir = "TD";
    let activeDiagramDepth = 12;
    let activeExportBg = "transparent";
    let lastDiagramPayload = null;
    let diagramAiEnabled = false;

    function _hasConfiguredLlm() {
      const prov = el("sel-provider") ? el("sel-provider").value : "";
      const key = el("inp-api-key") ? el("inp-api-key").value.trim() : "";
      return Boolean(key || prov === "ollama");
    }

    function _syncDiagramAiBtn() {
      const btn = el("btn-diagram-ai");
      if (!btn) return;
      btn.classList.toggle("active", diagramAiEnabled);
      btn.textContent = diagramAiEnabled ? "AI: ON" : "AI: OFF";
    }

    if (_hasConfiguredLlm()) {
      diagramAiEnabled = true;
    }
    _syncDiagramAiBtn();

    async function loadAndRenderDiagram(queryOverride) {
      const canvasEl = el("diagram-canvas");
      const viewportEl = el("diagram-viewport");
      const metaEl = el("diagram-meta");
      if (!canvasEl) return;
      if (metaEl) metaEl.textContent = "...";
      const queryVal = typeof queryOverride === "string"
        ? queryOverride.trim()
        : (el("txt-query") ? el("txt-query").value : "").trim();
      const modeVal = state.labelMode === "code" ? "code" : "human";
      const diagMaxNodes = activeDiagramDepth || 12;
      const useLlm = diagramAiEnabled && _hasConfiguredLlm();
      try {
        let resp;
        if (queryVal || useLlm) {
          resp = await fetch("/api/diagram", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              diagram_type: activeDiagramType,
              direction: activeDiagramDir,
              query: queryVal,
              lang: state.lang || "ru",
              mode: modeVal,
              max_nodes: diagMaxNodes,
              provider: el("sel-provider") ? el("sel-provider").value : null,
              model: el("sel-model") ? el("sel-model").value : null,
              api_key: el("inp-api-key") ? el("inp-api-key").value.trim() || null : null,
              generate: useLlm,
            }),
          });
        } else {
          const qs = new URLSearchParams({
            diagram_type: activeDiagramType,
            direction: activeDiagramDir,
            lang: state.lang || "ru",
            mode: modeVal,
            max_nodes: String(diagMaxNodes),
          });
          resp = await fetch("/api/diagram?" + qs.toString());
        }
        const data = await resp.json();
        if (!resp.ok) {
          if (metaEl) metaEl.textContent = data.detail || "Ошибка";
          return;
        }
        lastDiagramPayload = data;
        if (window.GraphRAGDiagrams) {
          if (viewportEl) {
            window.GraphRAGDiagrams.attachPanZoom(viewportEl, canvasEl, (scale) => {
              const badge = el("ws-lod-badge");
              if (badge && state.layoutMode === "schema") {
                badge.textContent = `${Math.round(scale * 100)}%`;
              }
            });
            window.GraphRAGDiagrams.resetDiagramView();
          }
          await window.GraphRAGDiagrams.renderMermaidInto(canvasEl, data.mermaid, {
            animate: true,
            nodeMap: data.node_map || {},
            onNodeClick: (realNodeId) => {
              if (typeof inspectNode === "function") {
                inspectNode(realNodeId);
              }
            },
          });
        }
        if (metaEl) {
          metaEl.textContent = `${data.node_count} / ${data.edge_count}`;
        }
      } catch (err) {
        if (metaEl) metaEl.textContent = "Ошибка сети";
      }
    }

    function setLayoutMode(mode) {
      state.layoutMode = mode;
      el("btn-layout-graph").classList.toggle("active", mode === "graph");
      el("btn-layout-tree").classList.toggle("active", mode === "tree");
      if (el("btn-layout-schema")) el("btn-layout-schema").classList.toggle("active", mode === "schema");
      const isSchema = mode === "schema";
      document.body.classList.toggle("schema-mode", isSchema);
      if (el("graph-canvas")) el("graph-canvas").classList.toggle("hidden-block", isSchema);
      if (el("diagram-stage")) el("diagram-stage").classList.toggle("hidden-block", !isSchema);
      if (el("exp-section-graph")) el("exp-section-graph").classList.toggle("hidden-block", isSchema);
      if (el("exp-section-diagram")) el("exp-section-diagram").classList.toggle("hidden-block", !isSchema);
      if (isSchema) {
        loadAndRenderDiagram();
      } else {
        applyActiveLayout(true);
      }
    }
    el("btn-layout-graph").addEventListener("click", () => setLayoutMode("graph"));
    el("btn-layout-tree").addEventListener("click", () => setLayoutMode("tree"));
    if (el("btn-layout-schema")) el("btn-layout-schema").addEventListener("click", () => setLayoutMode("schema"));
    if (el("txt-query")) {
      const qInp = el("txt-query");
      const autoResizeQuery = () => {
        qInp.style.height = "auto";
        qInp.style.height = Math.min(qInp.scrollHeight, 320) + "px";
      };
      qInp.addEventListener("input", autoResizeQuery);
      qInp.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" && !ev.shiftKey) {
          ev.preventDefault();
          const form = el("spotlight-form");
          if (form) form.dispatchEvent(new Event("submit", { cancelable: true }));
        }
      });
      if (el("btn-expand-query")) {
        let expanded = false;
        el("btn-expand-query").addEventListener("click", () => {
          expanded = !expanded;
          document.body.classList.toggle("spotlight-expanded", expanded);
          qInp.rows = expanded ? 14 : 1;
          if (!expanded) qInp.style.height = "auto";
          el("btn-expand-query").textContent = expanded ? "⤡" : "⤢";
        });
      }
    }
    if (el("btn-diagram-depth") && el("diagram-depth-popover")) {
      el("btn-diagram-depth").addEventListener("click", (ev) => {
        ev.stopPropagation();
        el("diagram-depth-popover").classList.toggle("hidden-block");
      });
      document.addEventListener("click", (ev) => {
        const pop = el("diagram-depth-popover");
        const btn = el("btn-diagram-depth");
        if (pop && !pop.classList.contains("hidden-block") && !pop.contains(ev.target) && ev.target !== btn) {
          pop.classList.add("hidden-block");
        }
      });
      document.querySelectorAll("[data-diag-depth]").forEach((btn) => {
        btn.addEventListener("click", () => {
          activeDiagramDepth = Number(btn.getAttribute("data-diag-depth")) || 12;
          document.querySelectorAll("[data-diag-depth]").forEach((b) => b.classList.toggle("active", b === btn));
          if (el("lbl-diagram-depth")) el("lbl-diagram-depth").textContent = btn.textContent;
          el("diagram-depth-popover").classList.add("hidden-block");
          loadAndRenderDiagram();
        });
      });
    }
    if (el("btn-diagram-ai")) {
      el("btn-diagram-ai").addEventListener("click", () => {
        diagramAiEnabled = !diagramAiEnabled;
        _syncDiagramAiBtn();
        loadAndRenderDiagram();
      });
    }

    document.querySelectorAll("[data-diagram-type]").forEach((btn) => {
      btn.addEventListener("click", () => {
        activeDiagramType = btn.getAttribute("data-diagram-type") || "flowchart";
        document.querySelectorAll("[data-diagram-type]").forEach((b) => {
          b.classList.toggle("active", b === btn);
        });
        loadAndRenderDiagram();
      });
    });
    document.querySelectorAll("[data-diagram-dir]").forEach((btn) => {
      btn.addEventListener("click", () => {
        activeDiagramDir = btn.getAttribute("data-diagram-dir") || "TD";
        document.querySelectorAll("[data-diagram-dir]").forEach((b) => {
          b.classList.toggle("active", b === btn);
        });
        loadAndRenderDiagram();
      });
    });
    if (el("btn-diagram-legend") && el("diagram-legend")) {
      el("btn-diagram-legend").addEventListener("click", (ev) => {
        ev.stopPropagation();
        el("diagram-legend").classList.toggle("hidden-block");
      });
      document.addEventListener("click", (ev) => {
        const pop = el("diagram-legend");
        const btn = el("btn-diagram-legend");
        if (pop && !pop.classList.contains("hidden-block") && !pop.contains(ev.target) && ev.target !== btn) {
          pop.classList.add("hidden-block");
        }
      });
    }
    if (el("btn-open-export") && el("ws-export-popover")) {
      el("btn-open-export").addEventListener("click", (ev) => {
        ev.stopPropagation();
        if (el("ws-view-options-popover")) el("ws-view-options-popover").classList.add("hidden-block");
        el("ws-export-popover").classList.toggle("hidden-block");
      });
      document.addEventListener("click", (ev) => {
        const pop = el("ws-export-popover");
        const btn = el("btn-open-export");
        if (pop && !pop.classList.contains("hidden-block") && !pop.contains(ev.target) && ev.target !== btn) {
          pop.classList.add("hidden-block");
        }
      });
    }
    document.querySelectorAll("[data-exp-bg]").forEach((btn) => {
      btn.addEventListener("click", () => {
        activeExportBg = btn.getAttribute("data-exp-bg") || "transparent";
        document.querySelectorAll("[data-exp-bg]").forEach((b) => b.classList.toggle("active", b === btn));
      });
    });
    if (el("btn-exp-diag-mmd")) {
      el("btn-exp-diag-mmd").addEventListener("click", () => {
        if (window.GraphRAGDiagrams && lastDiagramPayload) {
          window.GraphRAGDiagrams.exportDiagramMmd(lastDiagramPayload.mermaid, `graphrag-${activeDiagramType}.mmd`);
        }
      });
    }
    if (el("btn-exp-diag-svg")) {
      el("btn-exp-diag-svg").addEventListener("click", () => {
        if (window.GraphRAGDiagrams) {
          window.GraphRAGDiagrams.exportDiagramSvg(el("diagram-canvas"), `graphrag-${activeDiagramType}.svg`, activeExportBg);
        }
      });
    }
    if (el("btn-exp-diag-png")) {
      el("btn-exp-diag-png").addEventListener("click", () => {
        if (window.GraphRAGDiagrams) {
          window.GraphRAGDiagrams.exportDiagramPng(el("diagram-canvas"), `graphrag-${activeDiagramType}.png`, activeExportBg);
        }
      });
    }
    if (el("btn-exp-graph-png")) {
      el("btn-exp-graph-png").addEventListener("click", () => {
        if (window.GraphRAGDiagrams) {
          window.GraphRAGDiagrams.exportGraphPng(el("graph-canvas"), "graphrag-graph.png", activeExportBg);
        }
      });
    }
    if (el("btn-exp-graph-svg")) {
      el("btn-exp-graph-svg").addEventListener("click", () => {
        if (window.GraphRAGDiagrams) {
          window.GraphRAGDiagrams.exportGraphSvg(state.nodes, state.edges, "graphrag-graph.svg", activeExportBg);
        }
      });
    }
    if (el("btn-exp-graph-json")) {
      el("btn-exp-graph-json").addEventListener("click", () => {
        if (window.GraphRAGDiagrams) {
          window.GraphRAGDiagrams.exportGraphJson(state.nodes, state.edges, "graphrag-graph.json");
        }
      });
    }

    function setSearchMode(mode) {
      state.searchMode = mode;
      el("btn-mode-code").classList.toggle("active", mode === "code");
      el("btn-mode-flow").classList.toggle("active", mode === "flow");
      const inp = el("txt-query");
      if (inp) {
        inp.placeholder = window.GraphRAGI18n
          ? window.GraphRAGI18n.t(mode === "flow" ? "ph_query_flow" : "ph_query_code", state.lang)
          : mode === "flow"
            ? "Опишите процесс... например: как работает регистрация или оплата"
            : "Спросите про код... например: build_graph pagerank";
      }
    }
    el("btn-mode-code").addEventListener("click", () => setSearchMode("code"));
    el("btn-mode-flow").addEventListener("click", () => setSearchMode("flow"));

    /* ---- Stage 5.3 & 6.2: Site AI Support Widget + Attachments ---- */
    let pendingSupportFile = null;
    const supportSessionId = "web-" + Math.random().toString(36).slice(2, 10);

    function appendInlineCode(parent, text) {
      const codeRe = /(`[^`]+`)/g;
      let idx = 0;
      let m;
      while ((m = codeRe.exec(text)) !== null) {
        if (m.index > idx) parent.appendChild(document.createTextNode(text.slice(idx, m.index)));
        const code = document.createElement("code");
        code.className = "support-inline-code";
        code.textContent = m[0].slice(1, -1);
        parent.appendChild(code);
        idx = codeRe.lastIndex;
      }
      if (idx < text.length) parent.appendChild(document.createTextNode(text.slice(idx)));
    }

    function appendFormattedSupportText(parent, text) {
      const boldRe = /(\*\*[^*]+\*\*)/g;
      let lastIdx = 0;
      let match;
      while ((match = boldRe.exec(text)) !== null) {
        if (match.index > lastIdx) {
          appendInlineCode(parent, text.slice(lastIdx, match.index));
        }
        const strong = document.createElement("strong");
        appendInlineCode(strong, match[0].slice(2, -2));
        parent.appendChild(strong);
        lastIdx = boldRe.lastIndex;
      }
      if (lastIdx < text.length) {
        appendInlineCode(parent, text.slice(lastIdx));
      }
    }

    function appendSupportMsg(role, text, metaText) {
      const box = el("support-messages");
      const msg = document.createElement("div");
      msg.className = "support-msg " + role;
      if (role === "bot") {
        appendFormattedSupportText(msg, text);
      } else {
        msg.textContent = text;
      }
      if (metaText) {
        const meta = document.createElement("span");
        meta.className = "support-msg-meta";
        meta.textContent = metaText;
        msg.appendChild(meta);
      }
      box.appendChild(msg);
      box.scrollTop = box.scrollHeight;
    }

    function renderSupportSuggestions(items) {
      const wrap = el("support-suggestions");
      clearChildren(wrap);
      for (const q of items || []) {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "support-chip";
        chip.textContent = q;
        chip.addEventListener("click", () => sendSupportMessage(q));
        wrap.appendChild(chip);
      }
    }

    async function ensureSupportLoaded() {
      if (state.supportLoaded) return;
      state.supportLoaded = true;
      try {
        const resp = await fetch("/api/support/info?lang=" + encodeURIComponent(state.lang || "ru"));
        if (!resp.ok) return;
        const info = await resp.json();
        el("support-mode-badge").textContent =
          info.mode === "ai_assistant_rag" ? "Multi-Agent" : "KB · " + info.kb_sections;
        appendSupportMsg("bot", info.welcome || "Привет! Чем помочь?");
        renderSupportSuggestions(info.suggestions || []);
      } catch (_) {
        appendSupportMsg("bot", "Привет! Задайте вопрос по GraphRAG Code Analyzer.");
      }
    }

    function clearPendingSupportFile() {
      pendingSupportFile = null;
      el("inp-support-file").value = "";
      el("support-file-chip").classList.add("hidden-block");
    }

    el("btn-support-attach").addEventListener("click", () => {
      el("inp-support-file").click();
    });
    el("inp-support-file").addEventListener("change", (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file) {
        clearPendingSupportFile();
        return;
      }
      pendingSupportFile = file;
      el("support-file-name").textContent = "📎 " + file.name + " (" + Math.max(1, Math.round(file.size / 1024)) + " КБ)";
      el("support-file-chip").classList.remove("hidden-block");
    });
    el("btn-support-clear-file").addEventListener("click", clearPendingSupportFile);

    async function sendSupportMessage(rawText) {
      const text = (rawText || "").trim();
      const fileToSend = pendingSupportFile;
      if (!text && !fileToSend) return;
      const inp = el("inp-support-msg");
      const btn = el("btn-support-send");
      inp.value = "";
      clearPendingSupportFile();

      const displayMsg = fileToSend
        ? (text ? text + "\n📎 " + fileToSend.name : "📎 " + fileToSend.name)
        : text;
      appendSupportMsg("user", displayMsg);
      btn.disabled = true;
      try {
        let resp;
        if (fileToSend) {
          const fd = new FormData();
          fd.append("message", text || (state.lang === "en" ? "Analyze attached file" : state.lang === "uk" ? "Проаналізуй прикріплений файл" : "Проанализируй прикреплённый файл"));
          fd.append("session_id", supportSessionId);
          fd.append("lang", state.lang || "ru");
          fd.append("file", fileToSend);
          resp = await fetch("/api/support/chat", { method: "POST", body: fd });
        } else {
          resp = await fetch("/api/support/chat", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ message: text, session_id: supportSessionId, lang: state.lang || "ru" }),
          });
        }
        const data = await resp.json();
        if (!resp.ok) {
          appendSupportMsg("bot", "Ошибка: " + (data.detail || resp.status));
          return;
        }
        const meta =
          data.source === "ai_assistant_rag"
            ? "ai_assistant_rag"
            : data.matched_topics && data.matched_topics.length > 0
              ? "Источник: " + data.matched_topics[0]
              : "";
        appendSupportMsg("bot", data.reply || "", meta);
        renderSupportSuggestions(data.suggestions || []);
      } catch (err) {
        appendSupportMsg("bot", "Ошибка соединения: " + String(err));
      } finally {
        btn.disabled = false;
      }
    }

    el("btn-support-fab").addEventListener("click", async () => {
      const widget = el("support-widget");
      const willOpen = widget.classList.contains("hidden-block");
      widget.classList.toggle("hidden-block", !willOpen);
      if (willOpen) {
        await ensureSupportLoaded();
        el("inp-support-msg").focus();
      }
    });
    el("btn-close-support").addEventListener("click", () => {
      el("support-widget").classList.add("hidden-block");
    });
    document.addEventListener("mousedown", (e) => {
      const widget = el("support-widget");
      const fab = el("btn-support-fab");
      if (widget && !widget.classList.contains("hidden-block")) {
        if (!widget.contains(e.target) && (!fab || !fab.contains(e.target))) {
          widget.classList.add("hidden-block");
        }
      }
      // Close left/right drawers when clicking outside them and outside toolbar trigger buttons
      const dl = el("drawer-left");
      const dr = el("drawer-right");
      const tb = document.querySelector(".ws-toolbar");
      const actBar = document.querySelector(".ws-activity-bar");
      const topbar = el("topbar");
      const inToolbar =
        (tb && tb.contains(e.target)) ||
        (actBar && actBar.contains(e.target)) ||
        (topbar && topbar.contains(e.target));
      if (!inToolbar) {
        if (dl && !dl.classList.contains("closed") && !dl.contains(e.target)) {
          openLeftDrawer(false);
        }
        if (dr && !dr.classList.contains("closed") && !dr.contains(e.target)) {
          const isInspectingNode = state.currentRightView && state.currentRightView.type === "node";
          // Keep node inspector open on screen clicks (closes / returns via Esc or buttons)
          if (!isInspectingNode && e.target !== graphCanvas) {
            openRightDrawer(false);
          }
        }
      }
    });
    el("form-support-chat").addEventListener("submit", (e) => {
      e.preventDefault();
      sendSupportMessage(el("inp-support-msg").value);
    });

    const browseBtn = el("btn-browse-folder");
    if (browseBtn) {
      browseBtn.addEventListener("click", async () => {
        const errEl = el("project-modal-error");
        errEl.classList.add("hidden-block");
        browseBtn.disabled = true;
        const origLabel = browseBtn.textContent;
        browseBtn.textContent = "Выбор...";
        try {
          const resp = await fetch("/api/system/pick-folder", { method: "POST" });
          const data = await resp.json();
          if (!resp.ok) {
            errEl.textContent = data.detail || "Не удалось открыть проводник.";
            errEl.classList.remove("hidden-block");
            return;
          }
          if (data.path) {
            el("inp-local-path").value = data.path;
          }
        } catch (err) {
          errEl.textContent = "Ошибка проводника: " + String(err);
          errEl.classList.remove("hidden-block");
        } finally {
          browseBtn.disabled = false;
          browseBtn.textContent = origLabel;
        }
      });
    }

    el("sel-provider").addEventListener("change", syncModelOptions);
    el("index-form").addEventListener("submit", runIndex);
    el("spotlight-form").addEventListener("submit", runQuery);

    /* ---- Sprint 4A: Project Switcher, Modal, MCP Config, Top-N, Watcher ---- */
    el("sel-project").addEventListener("change", async (e) => {
      const pid = e.target.value;
      if (!pid) return;
      const resp = await fetch("/api/projects/" + encodeURIComponent(pid) + "/activate", { method: "POST" });
      if (resp.ok) {
        state.seedIds.clear();
        state.selectedIds.clear();
        state.candidateIds.clear();
        state.selectedNodeId = null;
        state.fileFilter = "";
        el("spotlight-meta").classList.add("hidden-block");
        await loadHealthAndGraph();
      }
    });

    el("sel-top-n").addEventListener("change", async (e) => {
      state.topN = Number(e.target.value) || 0;
      if (el("inp-custom-topn")) el("inp-custom-topn").value = state.topN > 0 ? String(state.topN) : "";
      await loadHealthAndGraph();
    });

    async function applyCustomTopN() {
      const inp = el("inp-custom-topn");
      if (!inp) return;
      const raw = Number(inp.value);
      const val = Number.isFinite(raw) && raw > 0 ? Math.max(10, Math.min(5000, Math.round(raw))) : 0;
      state.topN = val;
      inp.value = val > 0 ? String(val) : "";
      document.querySelectorAll(".detail-btn[data-topn]").forEach((b) => {
        b.classList.toggle("active", Number(b.getAttribute("data-topn")) === val);
      });
      await loadHealthAndGraph();
    }
    if (el("btn-apply-topn")) {
      el("btn-apply-topn").addEventListener("click", applyCustomTopN);
    }
    if (el("inp-custom-topn")) {
      el("inp-custom-topn").addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") {
          ev.preventDefault();
          applyCustomTopN();
        }
      });
    }

    el("chk-only-subgraph").addEventListener("change", (e) => {
      state.onlySubgraph = e.target.checked;
      renderGraph2D();
    });

    el("chk-hide-tests").addEventListener("change", (e) => {
      state.hideTests = e.target.checked;
      const visibleFiles = Array.from(
        new Set(
          state.nodes
            .filter((nd) => {
              if (!state.hideTests) return true;
              const fp = (nd.file_path || "").replace(/\\/g, "/");
              return !fp.startsWith("tests/") && !fp.startsWith("diploma/") && !fp.includes("/tests/");
            })
            .map((nd) => nd.file_path)
        )
      ).sort();
      const fileSel = el("sel-file-filter");
      clearChildren(fileSel);
      const optAll = document.createElement("option");
      optAll.value = "";
      optAll.textContent = "Все файлы (" + visibleFiles.length + ")";
      fileSel.appendChild(optAll);
      for (const fp of visibleFiles) {
        const opt = document.createElement("option");
        opt.value = fp;
        opt.textContent = fp;
        fileSel.appendChild(opt);
      }
      if (state.fileFilter && !visibleFiles.includes(state.fileFilter)) {
        state.fileFilter = "";
      }
      fileSel.value = state.fileFilter;
      renderGraph2D();
    });

    el("chk-watch-project").addEventListener("change", async (e) => {
      if (!state.activeProjectId) return;
      const resp = await fetch("/api/projects/" + encodeURIComponent(state.activeProjectId) + "/watch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          enabled: e.target.checked,
          provider: el("sel-provider").value,
          model: el("sel-model").value,
          api_key: el("inp-api-key").value.trim() || null,
        }),
      });
      if (!resp.ok) {
        e.target.checked = !e.target.checked;
      }
    });

    function setProjectTab(tabName) {
      state.activeTab = tabName;
      document.querySelectorAll(".modal-tab").forEach((btn) => {
        btn.classList.toggle("active", btn.getAttribute("data-tab") === tabName);
      });
      el("tab-panel-github").classList.toggle("hidden-block", tabName !== "github");
      el("tab-panel-local").classList.toggle("hidden-block", tabName !== "local");
      el("tab-panel-zip").classList.toggle("hidden-block", tabName !== "zip");
      el("project-modal-error").classList.add("hidden-block");
    }

    document.querySelectorAll(".modal-tab").forEach((btn) => {
      btn.addEventListener("click", () => setProjectTab(btn.getAttribute("data-tab") || "github"));
    });

    el("btn-open-project-modal").addEventListener("click", () => {
      closeAllWorkspacePanels("project");
      setActiveActivityBtn(null);
      el("project-modal-error").classList.add("hidden-block");
      el("project-modal").classList.remove("hidden-block");
    });
    el("btn-close-project-modal").addEventListener("click", () => {
      el("project-modal").classList.add("hidden-block");
    });

    el("form-add-project").addEventListener("submit", async (e) => {
      e.preventDefault();
      const errEl = el("project-modal-error");
      const btn = el("btn-submit-project");
      errEl.classList.add("hidden-block");
      btn.disabled = true;

      const provider = el("sel-provider").value || state.defaultProvider;
      const model = el("sel-model").value || null;
      const apiKey = el("inp-api-key").value.trim() || null;
      const projName = el("inp-project-name").value.trim() || null;
      const parseMode = (el("sel-parse-mode") && el("sel-parse-mode").value) || "auto";

      try {
        let resp;
        if (state.activeTab === "github") {
          const url = el("inp-git-url").value.trim();
          if (!url) throw new Error("Укажите HTTPS-ссылку на репозиторий.");
          resp = await fetch("/api/projects/github", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ url, name: projName, provider, model, api_key: apiKey, parse_mode: parseMode }),
          });
        } else if (state.activeTab === "local") {
          const path = el("inp-local-path").value.trim();
          if (!path) throw new Error("Укажите путь к локальной папке.");
          resp = await fetch("/api/projects/local", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              path,
              name: projName,
              provider,
              model,
              api_key: apiKey,
              watch: el("chk-local-watch").checked,
              parse_mode: parseMode,
            }),
          });
        } else {
          const fileInput = el("inp-zip-file");
          const file = fileInput.files && fileInput.files[0];
          if (!file) throw new Error("Выберите ZIP-файл.");
          const formData = new FormData();
          formData.append("file", file);
          formData.append("provider", provider);
          if (model) formData.append("model", model);
          if (apiKey) formData.append("api_key", apiKey);
          if (projName) formData.append("name", projName);
          formData.append("parse_mode", parseMode);
          resp = await fetch("/api/projects/zip", { method: "POST", body: formData });
        }

        const data = await resp.json();
        if (!resp.ok) {
          throw new Error(humanizeApiError(resp.status, data.detail));
        }

        el("project-modal").classList.add("hidden-block");
        el("inp-git-url").value = "";
        el("inp-local-path").value = "";
        el("inp-zip-file").value = "";
        el("inp-project-name").value = "";

        state.seedIds.clear();
        state.selectedIds.clear();
        state.candidateIds.clear();
        state.desktopProjectEntered = true;
        if (typeof updateDesktopOnboarding === "function") updateDesktopOnboarding();
        await loadHealthAndGraph();
        if (state.activeProjectId) {
          try { localStorage.setItem("graphrag_last_project_id", state.activeProjectId); } catch (_) {}
        }
        if (el("chk-wlc-mcp") && el("chk-wlc-mcp").checked) {
          el("chk-wlc-mcp").checked = false;
          el("btn-open-mcp-modal")?.click();
        }
        if (data.job_id) watchJobStream(data.job_id);
      } catch (err) {
        const raw = String(err.message || err);
        const low = raw.toLowerCase();
        const tr = (k, fb) => (window.GraphRAGI18n ? window.GraphRAGI18n.t(k, state.lang) : fb);
        if (low.includes("invalid email") || low.includes("invalid credentials") || low.includes("неверный email")) {
          errEl.textContent = tr("err_invalid_creds", raw);
        } else if (low.includes("already exists") || low.includes("already registered")) {
          errEl.textContent = tr("err_email_taken", raw);
        } else if (low.includes("too many") || low.includes("rate limit")) {
          errEl.textContent = tr("err_rate_limit", raw);
        } else {
          errEl.textContent = raw;
        }
        errEl.classList.remove("hidden-block");
      } finally {
        btn.disabled = false;
      }
    });

    const MCP_IDE_META = {
      cursor: {
        path: ".cursor/mcp.json",
        format: (data) => JSON.stringify({ mcpServers: data.mcpServers }, null, 2),
      },
      antigravity: {
        path: "~/.gemini/antigravity/mcp_config.json",
        format: (data) => JSON.stringify({ mcpServers: data.mcpServers }, null, 2),
      },
      vscode: {
        path: ".vscode/mcp.json",
        format: (data) => JSON.stringify({ servers: data.mcpServers }, null, 2),
      },
      claude: {
        path: ".mcp.json  (или команда: claude mcp add ...)",
        format: (data) => {
          const name = data.server_name || "graphrag";
          const cmd = data.command || "python";
          const args = Array.isArray(data.args) ? data.args.map((a) => (/\s/.test(a) ? '"' + a + '"' : a)).join(" ") : "";
          return (
            "# Вариант 1: команда в терминале\nclaude mcp add " +
            name +
            " -- " +
            cmd +
            " " +
            args +
            "\n\n# Вариант 2: файл .mcp.json в корне проекта\n" +
            JSON.stringify({ mcpServers: data.mcpServers }, null, 2)
          );
        },
      },
      windsurf: {
        path: "~/.codeium/windsurf/mcp_config.json",
        format: (data) => JSON.stringify({ mcpServers: data.mcpServers }, null, 2),
      },
      zed: {
        path: ".zed/settings.json",
        format: (data) => JSON.stringify({ context_servers: data.mcpServers }, null, 2),
      },
    };
    let activeMcpIde = "cursor";
    let lastMcpData = null;

    function renderMcpModalContent() {
      const meta = MCP_IDE_META[activeMcpIde] || MCP_IDE_META.cursor;
      if (el("mcp-path-hint")) {
        el("mcp-path-hint").textContent = meta.path;
      }
      if (!lastMcpData) return;
      el("mcp-config-pre").textContent = meta.format(lastMcpData);
      const installBtn = el("btn-install-mcp");
      if (installBtn) {
        installBtn.classList.toggle("hidden-block", Boolean(lastMcpData.portable));
      }
    }

    document.querySelectorAll("#mcp-ide-tabs .mcp-ide-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        activeMcpIde = tab.getAttribute("data-ide") || "cursor";
        document.querySelectorAll("#mcp-ide-tabs .mcp-ide-tab").forEach((b) => {
          const on = b === tab;
          b.classList.toggle("active", on);
          b.setAttribute("aria-selected", on ? "true" : "false");
        });
        if (el("mcp-copy-status")) el("mcp-copy-status").classList.add("hidden-block");
        renderMcpModalContent();
      });
    });

    el("btn-open-mcp-modal").addEventListener("click", async () => {
      if (!state.activeProjectId) return;
      const wasOpen = !el("mcp-modal").classList.contains("hidden-block");
      if (wasOpen) {
        closeAllWorkspacePanels(null);
        return;
      }
      closeAllWorkspacePanels("mcp");
      setActiveActivityBtn("btn-open-mcp-modal");
      el("mcp-copy-status").classList.add("hidden-block");
      el("mcp-modal").classList.remove("hidden-block");
      el("mcp-config-pre").textContent = "Загрузка...";
      lastMcpData = null;
      const prov = el("sel-provider").value || state.defaultProvider;
      const mod = el("sel-model").value || "";
      const qs = "?provider=" + encodeURIComponent(prov) + (mod ? "&model=" + encodeURIComponent(mod) : "");
      const resp = await fetch("/api/projects/" + encodeURIComponent(state.activeProjectId) + "/mcp-config" + qs);
      const data = await resp.json();
      if (resp.ok) {
        lastMcpData = data;
        renderMcpModalContent();
      } else {
        el("mcp-config-pre").textContent = "Ошибка: " + (data.detail || resp.status);
      }
    });
    if (el("btn-verify-mcp")) {
      el("btn-verify-mcp").addEventListener("click", async () => {
        if (!state.activeProjectId) return;
        const box = el("mcp-verify-steps");
        if (!box) return;
        box.classList.remove("hidden-block");
        box.replaceChildren();
        const loading = document.createElement("div");
        loading.className = "status-line";
        loading.textContent = "Проверка подключения MCP...";
        box.appendChild(loading);
        try {
          const resp = await fetch("/api/projects/" + encodeURIComponent(state.activeProjectId) + "/mcp-verify", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ide: activeMcpIde }),
          });
          const data = await resp.json();
          box.replaceChildren();
          if (!resp.ok) {
            const err = document.createElement("div");
            err.className = "status-line error-line";
            err.textContent = data.detail || "Ошибка проверки";
            box.appendChild(err);
            return;
          }
          for (const st of data.steps || []) {
            const row = document.createElement("div");
            row.className = "mcp-verify-row status-" + (st.status || "pass");
            const icon = st.status === "pass" ? "✓" : st.status === "warn" ? "!" : "✕";
            row.textContent = icon + " " + st.step + " — " + st.detail;
            box.appendChild(row);
          }
        } catch (err) {
          box.replaceChildren();
          const eRow = document.createElement("div");
          eRow.className = "status-line error-line";
          eRow.textContent = "Ошибка сети: " + String(err);
          box.appendChild(eRow);
        }
      });
    }
    if (el("btn-install-mcp")) {
      el("btn-install-mcp").addEventListener("click", async () => {
        if (!state.activeProjectId) return;
        const st = el("mcp-copy-status");
        const prov = el("sel-provider").value || state.defaultProvider;
        const mod = el("sel-model").value || "";
        st.textContent = "Установка...";
        st.classList.remove("hidden-block");
        try {
          const resp = await fetch("/api/projects/" + encodeURIComponent(state.activeProjectId) + "/mcp-install", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ide: activeMcpIde, provider: prov, model: mod || null }),
          });
          const data = await resp.json();
          if (resp.ok) {
            st.textContent = "Подключено: " + (data.path || activeMcpIde);
          } else {
            st.textContent = "Ошибка: " + (data.detail || resp.status);
          }
        } catch (err) {
          st.textContent = "Ошибка сети: " + String(err);
        }
      });
    }
    el("btn-close-mcp-modal").addEventListener("click", () => {
      closeAllWorkspacePanels(null);
    });

    el("project-modal").addEventListener("click", (e) => {
      if (e.target === el("project-modal")) closeAllWorkspacePanels(null);
    });
    el("mcp-modal").addEventListener("click", (e) => {
      if (e.target === el("mcp-modal")) closeAllWorkspacePanels(null);
    });
    if (el("btn-copy-insp-ai")) {
      el("btn-copy-insp-ai").addEventListener("click", () => {
        if (navigator.clipboard && el("insp-ai-pre")) {
          navigator.clipboard.writeText(el("insp-ai-pre").textContent || "").catch(() => {});
        }
      });
    }
    function switchInspTab(tabKey) {
      document.querySelectorAll("#insp-node-tabs [data-insp-tab]").forEach((b) => {
        b.classList.toggle("active", b.getAttribute("data-insp-tab") === tabKey);
      });
      ["code", "whatif", "tests", "ai"].forEach((k) => {
        const pane = el("insp-pane-" + k);
        if (pane) pane.classList.toggle("hidden-block", k !== tabKey);
      });
    }
    document.querySelectorAll("#insp-node-tabs [data-insp-tab]").forEach((btn) => {
      btn.addEventListener("click", () => switchInspTab(btn.getAttribute("data-insp-tab") || "code"));
    });

    if (el("ws-bridge-status") && el("ws-bridge-popover")) {
      el("ws-bridge-status").addEventListener("click", (e) => {
        e.stopPropagation();
        el("ws-bridge-popover").classList.toggle("hidden-block");
      });
      document.addEventListener("click", (e) => {
        if (!el("ws-bridge-popover").contains(e.target) && e.target !== el("ws-bridge-status")) {
          el("ws-bridge-popover").classList.add("hidden-block");
        }
      });
    }
    if (el("btn-bridge-reindex")) {
      el("btn-bridge-reindex").addEventListener("click", async () => {
        el("ws-bridge-popover").classList.add("hidden-block");
        if (el("btn-reindex")) el("btn-reindex").click();
      });
    }
    if (el("btn-drift-reindex")) {
      el("btn-drift-reindex").addEventListener("click", () => {
        if (el("btn-reindex")) el("btn-reindex").click();
      });
    }

    // Left Files & Epistemic Drawer (Ctrl+B)
    let activeProvFilter = "ALL";
    function renderFilesTreeDrawer() {
      const list = el("files-tree-list");
      if (!list) return;
      list.replaceChildren();
      const q = (el("inp-files-filter") ? el("inp-files-filter").value : "").trim().toLowerCase();
      for (const n of state.nodes || []) {
        const hasAst = (n.callers && n.callers.length > 0) || (n.callees && n.callees.length > 0) || n.lineno > 0;
        const prov = String(n.provenance || (hasAst ? "EXTRACTED" : "INFERRED")).toUpperCase();
        if (activeProvFilter !== "ALL" && prov !== activeProvFilter) continue;
        const label = state.labelMode === "human" && n.human_title ? n.human_title : (n.qualified_name || n.id);
        const hay = (label + " " + (n.file_path || "")).toLowerCase();
        if (q && !hay.includes(q)) continue;
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "files-tree-item";
        const spanL = document.createElement("span");
        spanL.textContent = label;
        const spanR = document.createElement("span");
        spanR.textContent = prov === "EXTRACTED" ? "●" : "○";
        btn.appendChild(spanL);
        btn.appendChild(spanR);
        btn.addEventListener("click", () => {
          state.cameFromFiles = true;
          el("drawer-right").classList.add("drawer-side-left");
          inspectNode(n.id);
          if (el("btn-back-right")) el("btn-back-right").classList.remove("hidden-block");
        });
        list.appendChild(btn);
        if (list.children.length >= 180) break;
      }
    }

    function toggleFilesDrawer() {
      const dr = el("drawer-files");
      if (!dr) return;
      const willOpen = dr.classList.contains("closed");
      if (willOpen) {
        closeAllWorkspacePanels("files");
        setActiveActivityBtn("btn-open-files");
        dr.classList.remove("closed");
        document.body.classList.add("files-dock-open");
        renderFilesTreeDrawer();
      } else {
        closeAllWorkspacePanels(null);
      }
      setTimeout(() => {
        resizeGraphCanvas();
        fitGraphToView();
        if (typeof repositionActiveTour === "function") repositionActiveTour();
      }, 60);
    }

    document.querySelectorAll(".dock-resizer").forEach((handle) => {
      handle.addEventListener("mousedown", (e) => {
        e.preventDefault();
        handle.classList.add("resizing");
        const onMove = (ev) => {
          const nextW = Math.max(200, Math.min(560, ev.clientX - 48));
          document.body.style.setProperty("--left-dock-w", nextW + "px");
          resizeGraphCanvas();
          renderGraph2D();
        };
        const onUp = () => {
          handle.classList.remove("resizing");
          window.removeEventListener("mousemove", onMove);
          window.removeEventListener("mouseup", onUp);
        };
        window.addEventListener("mousemove", onMove);
        window.addEventListener("mouseup", onUp);
      });
    });

    if (el("btn-open-files")) el("btn-open-files").addEventListener("click", toggleFilesDrawer);
    if (el("btn-close-files")) el("btn-close-files").addEventListener("click", () => closeAllWorkspacePanels(null));
    if (el("inp-files-filter")) el("inp-files-filter").addEventListener("input", renderFilesTreeDrawer);
    document.querySelectorAll("#files-prov-filters .ws-chip-btn").forEach((chip) => {
      chip.addEventListener("click", () => {
        activeProvFilter = chip.getAttribute("data-prov") || "ALL";
        document.querySelectorAll("#files-prov-filters .ws-chip-btn").forEach((b) => b.classList.toggle("active", b === chip));
        renderFilesTreeDrawer();
      });
    });

    // Bottom Diagnostics Dock (Ctrl+J)
    function logDiag(msg) {
      const box = el("ws-bottom-log");
      if (!box) return;
      const row = document.createElement("div");
      row.textContent = "[" + new Date().toLocaleTimeString() + "] " + msg;
      box.appendChild(row);
      box.scrollTop = box.scrollHeight;
    }
    if (el("ws-sb-indexer")) {
      el("ws-sb-indexer").style.cursor = "pointer";
      el("ws-sb-indexer").addEventListener("click", () => {
        if (el("ws-bottom-dock")) el("ws-bottom-dock").classList.toggle("hidden-block");
      });
    }
    if (el("btn-diag-close")) el("btn-diag-close").addEventListener("click", () => el("ws-bottom-dock").classList.add("hidden-block"));
    if (el("btn-diag-clear")) el("btn-diag-clear").addEventListener("click", () => el("ws-bottom-log").replaceChildren());

    // Command Palette (Ctrl+K / Ctrl+P)
    function openCmdPalette(mode) {
      const mod = el("cmd-palette-modal");
      const inp = el("inp-cmd-palette");
      if (!mod || !inp) return;
      mod.classList.remove("hidden-block");
      inp.value = mode === "file" ? "" : ">";
      inp.focus();
      renderCmdPalette();
    }
    function renderCmdPalette() {
      const res = el("cmd-palette-results");
      const inp = el("inp-cmd-palette");
      if (!res || !inp) return;
      res.replaceChildren();
      const q = (inp.value || "").trim().toLowerCase();
      const cmds = [
        { title: "Подключить проект / папку...", run: () => el("btn-open-project-modal").click() },
        { title: "Открыть файлы и фильтры (Ctrl+B)", run: () => toggleFilesDrawer() },
        { title: "Открыть аудит безопасности", run: () => el("btn-open-health").click() },
        { title: "Подключить IDE (MCP)", run: () => el("btn-open-mcp-modal").click() },
        { title: "Переключить тему (Dark / Light)", run: () => el("btn-theme").click() },
        { title: "Диагностика и очередь (Ctrl+J)", run: () => el("ws-bottom-dock").classList.toggle("hidden-block") },
      ];
      for (const c of cmds) {
        if (q && !q.startsWith(">") && !c.title.toLowerCase().includes(q)) continue;
        const item = document.createElement("button");
        item.type = "button";
        item.className = "files-tree-item";
        item.textContent = "⌘ " + c.title;
        item.addEventListener("click", () => {
          el("cmd-palette-modal").classList.add("hidden-block");
          c.run();
        });
        res.appendChild(item);
      }
      const cleanQ = q.replace(/^>/, "").trim();
      for (const n of state.nodes || []) {
        const label = state.labelMode === "human" && n.human_title ? n.human_title : (n.qualified_name || n.id);
        const hay = (label + " " + (n.file_path || "")).toLowerCase();
        if (cleanQ && !hay.includes(cleanQ)) continue;
        const item = document.createElement("button");
        item.type = "button";
        item.className = "files-tree-item";
        item.textContent = label + " — " + (n.file_path || "");
        item.addEventListener("click", () => {
          el("cmd-palette-modal").classList.add("hidden-block");
          inspectNode(n.id);
        });
        res.appendChild(item);
        if (res.children.length >= 20) break;
      }
    }
    if (el("inp-cmd-palette")) el("inp-cmd-palette").addEventListener("input", renderCmdPalette);
    if (el("cmd-palette-modal")) {
      el("cmd-palette-modal").addEventListener("click", (e) => {
        if (e.target === el("cmd-palette-modal")) el("cmd-palette-modal").classList.add("hidden-block");
      });
    }

    window.addEventListener("keydown", (e) => {
      if (!state.workspaceOpen) return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openCmdPalette("cmd"); }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "p") { e.preventDefault(); openCmdPalette("file"); }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "b") { e.preventDefault(); toggleFilesDrawer(); }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "j") {
        e.preventDefault();
        if (el("ws-bottom-dock")) el("ws-bottom-dock").classList.toggle("hidden-block");
        logDiag("Diagnostics toggled.");
      }
    });

    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        el("project-modal").classList.add("hidden-block");
        el("mcp-modal").classList.add("hidden-block");
        el("auth-modal").classList.add("hidden-block");
        el("support-widget").classList.add("hidden-block");
        if (el("cmd-palette-modal")) el("cmd-palette-modal").classList.add("hidden-block");
        closeOnboardingTour(true);
      }
    });
    el("btn-copy-mcp").addEventListener("click", async () => {
      const text = el("mcp-config-pre").textContent || "";
      const st = el("mcp-copy-status");
      try {
        await navigator.clipboard.writeText(text);
        st.textContent = "Скопировано в буфер обмена";
        st.classList.remove("hidden-block");
      } catch (_) {
        st.textContent = "Не удалось скопировать — выделите вручную";
        st.classList.remove("hidden-block");
      }
    });

    el("sel-file-filter").addEventListener("change", (e) => {
      state.fileFilter = e.target.value;
      renderGraph2D();
    });
    el("inp-node-search").addEventListener("input", (e) => {
      state.searchText = e.target.value.trim();
      renderGraph2D();
    });
    el("chk-calls").addEventListener("change", (e) => {
      state.showCalls = e.target.checked;
      renderGraph2D();
    });
    el("chk-inherits").addEventListener("change", (e) => {
      state.showInherits = e.target.checked;
      renderGraph2D();
    });
    el("chk-contains").addEventListener("change", (e) => {
      state.showContains = e.target.checked;
      renderGraph2D();
    });
    const lodChk = el("chk-semantic-lod");
    if (lodChk) {
      lodChk.addEventListener("change", (e) => {
        state.semanticLod = e.target.checked;
        renderGraph2D();
      });
    }
    el("btn-fit-graph").addEventListener("click", () => {
      if (state.layoutMode === "schema") {
        if (window.GraphRAGDiagrams) window.GraphRAGDiagrams.resetDiagramView();
        return;
      }
      fitGraphToView();
    });
    const btnZoomIn = el("btn-zoom-in");
    const btnZoomOut = el("btn-zoom-out");
    const lodLabel = el("ws-lod-badge");
    if (btnZoomIn) {
      btnZoomIn.addEventListener("click", () => {
        if (state.layoutMode === "schema") {
          if (window.GraphRAGDiagrams) window.GraphRAGDiagrams.zoomDiagramBy(1.18);
          return;
        }
        state.zoom = Math.min(3.5, state.zoom * 1.22);
        renderGraph2D();
      });
    }
    if (btnZoomOut) {
      btnZoomOut.addEventListener("click", () => {
        if (state.layoutMode === "schema") {
          if (window.GraphRAGDiagrams) window.GraphRAGDiagrams.zoomDiagramBy(0.85);
          return;
        }
        state.zoom = Math.max(0.04, state.zoom * 0.80);
        renderGraph2D();
      });
    }
    if (lodLabel) {
      lodLabel.addEventListener("click", () => {
        if (state.layoutMode === "schema") {
          if (window.GraphRAGDiagrams) window.GraphRAGDiagrams.resetDiagramView();
          return;
        }
        fitGraphToView();
      });
    }
    el("btn-clear-highlight").addEventListener("click", () => {
      if (state.layoutMode === "schema") {
        if (window.GraphRAGDiagrams) window.GraphRAGDiagrams.resetDiagramView();
        if (el("txt-query")) el("txt-query").value = "";
        loadAndRenderDiagram("");
        return;
      }
      state.seedIds.clear();
      state.selectedIds.clear();
      state.candidateIds.clear();
      state.selectedNodeId = null;
      state.colorMode = "type";
      state.activeAuditTab = "overview";
      document.querySelectorAll(".color-mode-btn").forEach((b) => {
        b.classList.toggle("active", b.getAttribute("data-audit-tab") === "overview");
      });
      state.fileFilter = "";
      state.searchText = "";
      el("sel-file-filter").value = "";
      el("inp-node-search").value = "";
      el("spotlight-meta").classList.add("hidden-block");
      updateGraphFocusPill(null);
      renderGraph2D();
    });

    const tooltip = el("graph-tooltip");
    graphCanvas.addEventListener("mousedown", (e) => {
      const rect = graphCanvas.getBoundingClientRect();
      const sx = e.clientX - rect.left;
      const sy = e.clientY - rect.top;
      const hit = hitTestNode(sx, sy);
      state.lastMouseX = sx;
      state.lastMouseY = sy;
      if (hit) {
        state.draggingNode = hit;
        inspectNode(hit.id);
      } else {
        // Clicking empty graph canvas closes open drawers unless inspecting a node (closes via Esc or Back)
        openLeftDrawer(false);
        const isInspectingNode = state.currentRightView && state.currentRightView.type === "node";
        if (!isInspectingNode) {
          openRightDrawer(false);
        }
        state.panning = true;
      }
    });

    window.addEventListener("mousemove", (e) => {
      if (!state.workspaceOpen) return;
      const rect = graphCanvas.getBoundingClientRect();
      const sx = e.clientX - rect.left;
      const sy = e.clientY - rect.top;

      if (state.draggingNode) {
        const wpos = screenToWorld(sx, sy);
        state.draggingNode.x = wpos.x;
        state.draggingNode.y = wpos.y;
        state.draggingNode.tx = wpos.x;
        state.draggingNode.ty = wpos.y;
        renderGraph2D();
        return;
      }
      if (state.panning) {
        state.camX += (sx - state.lastMouseX) / state.zoom;
        state.camY += (sy - state.lastMouseY) / state.zoom;
        state.lastMouseX = sx;
        state.lastMouseY = sy;
        renderGraph2D();
        return;
      }

      if (sx >= 0 && sy >= 0 && sx <= rect.width && sy <= rect.height) {
        const hit = hitTestNode(sx, sy);
        state.hoveredNodeId = hit ? hit.id : null;
        if (hit) {
          tooltip.style.display = "block";
          tooltip.style.left = (sx + 14) + "px";
          tooltip.style.top = (sy + 14) + "px";
          tooltip.textContent =
            hit.file_path + ":" + hit.lineno + " · " + hit.qualified_name + " [" + hit.entity_type + "]";
        } else {
          tooltip.style.display = "none";
        }
        renderGraph2D();
      }
    });

    window.addEventListener("mouseup", () => {
      state.draggingNode = null;
      state.panning = false;
    });

    graphCanvas.addEventListener(
      "wheel",
      (e) => {
        e.preventDefault();
        const factor = e.deltaY < 0 ? 1.12 : 0.88;
        state.zoom = Math.max(0.04, Math.min(3.5, state.zoom * factor));
        renderGraph2D();
      },
      { passive: false }
    );

    /* ---- Stage 14: Mobile Touch Gestures (1-finger Pan/Tap + 2-finger Pinch Zoom) ---- */
    let touchPanning = false;
    let touchStartX = 0;
    let touchStartY = 0;
    let touchMoved = false;
    let pinchStartDist = 0;
    let pinchStartZoom = 1;

    graphCanvas.addEventListener(
      "touchstart",
      (e) => {
        if (!state.workspaceOpen) return;
        if (e.touches.length === 1) {
          const rect = graphCanvas.getBoundingClientRect();
          touchPanning = true;
          touchMoved = false;
          touchStartX = e.touches[0].clientX - rect.left;
          touchStartY = e.touches[0].clientY - rect.top;
          state.lastMouseX = touchStartX;
          state.lastMouseY = touchStartY;
        } else if (e.touches.length === 2) {
          touchPanning = false;
          pinchStartDist = Math.hypot(
            e.touches[0].clientX - e.touches[1].clientX,
            e.touches[0].clientY - e.touches[1].clientY
          );
          pinchStartZoom = state.zoom;
        }
      },
      { passive: true }
    );

    graphCanvas.addEventListener(
      "touchmove",
      (e) => {
        if (!state.workspaceOpen) return;
        if (e.touches.length === 1 && touchPanning) {
          e.preventDefault();
          const rect = graphCanvas.getBoundingClientRect();
          const sx = e.touches[0].clientX - rect.left;
          const sy = e.touches[0].clientY - rect.top;
          if (Math.hypot(sx - touchStartX, sy - touchStartY) > 6) touchMoved = true;
          state.camX += (sx - state.lastMouseX) / state.zoom;
          state.camY += (sy - state.lastMouseY) / state.zoom;
          state.lastMouseX = sx;
          state.lastMouseY = sy;
          renderGraph2D();
        } else if (e.touches.length === 2 && pinchStartDist > 0) {
          e.preventDefault();
          const dist = Math.hypot(
            e.touches[0].clientX - e.touches[1].clientX,
            e.touches[0].clientY - e.touches[1].clientY
          );
          state.zoom = Math.max(0.04, Math.min(3.5, pinchStartZoom * (dist / pinchStartDist)));
          renderGraph2D();
        }
      },
      { passive: false }
    );

    graphCanvas.addEventListener("touchend", () => {
      if (touchPanning && !touchMoved) {
        const hit = hitTestNode(touchStartX, touchStartY);
        if (hit) {
          inspectNode(hit.id);
        } else {
          openLeftDrawer(false);
          openRightDrawer(false);
        }
      }
      touchPanning = false;
      pinchStartDist = 0;
    });

    window.addEventListener("resize", () => {
      if (state.workspaceOpen) {
        resizeGraphCanvas();
        renderGraph2D();
      }
    });

    /* ---- Stage 15.9: Hero Live Interactive Mini-Graph, Role Tabs & Ctrl+K Command Palette ---- */
    const MINI_SCENES = {
      blast: {
        badge: "0 утечек",
        caption: "Правка verify_session() затрагивает 14 узлов (api/login.py, oauth.py, billing.py).",
        nodes: [
          { x: 76, y: 80, label: "api/login.py", color: "#5EB8FF" },
          { x: 76, y: 132, label: "api/oauth.py", color: "#5EB8FF" },
          { x: 230, y: 80, label: "verify_session()", color: "#3B5BDB", primary: true },
          { x: 384, y: 42, label: "tokens/jwt.py", color: "#4BD182" },
          { x: 384, y: 118, label: "db/users.py", color: "#F0BE46" },
        ],
        edges: [
          [0, 2],
          [1, 2],
          [2, 3],
          [2, 4],
        ],
      },
      audit: {
        badge: "2 цикла",
        caption: "Обнаружена циклическая связь auth/ ↔ billing/ и 11 неиспользуемых вспомогательных функций.",
        nodes: [
          { x: 96, y: 50, label: "auth/service.py", color: "#FF7E82", primary: true },
          { x: 344, y: 50, label: "billing/hooks.py", color: "#FF7E82", primary: true },
          { x: 220, y: 126, label: "legacy_export()", color: "#828C9E" },
        ],
        edges: [
          [0, 1],
          [1, 0],
          [0, 2],
        ],
      },
      mcp: {
        badge: "1,840 tok (-96%)",
        caption: "MCP get_context() сжимает граф до 1,840 токенов вместо 48,200 в сырых файлах.",
        nodes: [
          { x: 72, y: 80, label: "Cursor / Claude", color: "#A897F7" },
          { x: 230, y: 80, label: "graphrag mcp", color: "#3B5BDB", primary: true },
          { x: 384, y: 44, label: "diff_impact()", color: "#4BD182" },
          { x: 384, y: 118, label: "pack_context()", color: "#4BD182" },
        ],
        edges: [
          [0, 1],
          [1, 2],
          [1, 3],
        ],
      },
    };

    function renderMiniGraphScene(key) {
      const svg = el("mini-graph-svg");
      if (!svg) return;
      const scene = MINI_SCENES[key] || MINI_SCENES.blast;
      while (svg.firstChild) svg.removeChild(svg.firstChild);
      const ns = "http://www.w3.org/2000/svg";

      for (const [a, b] of scene.edges) {
        const na = scene.nodes[a];
        const nb = scene.nodes[b];
        const line = document.createElementNS(ns, "line");
        line.setAttribute("x1", String(na.x));
        line.setAttribute("y1", String(na.y));
        line.setAttribute("x2", String(nb.x));
        line.setAttribute("y2", String(nb.y));
        line.setAttribute("stroke", "#3E4759");
        line.setAttribute("stroke-width", "1.6");
        svg.appendChild(line);
      }

      for (const nd of scene.nodes) {
        const g = document.createElementNS(ns, "g");
        const rect = document.createElementNS(ns, "rect");
        const w = Math.max(96, nd.label.length * 7.2 + 20);
        const h = 28;
        rect.setAttribute("x", String(nd.x - w / 2));
        rect.setAttribute("y", String(nd.y - h / 2));
        rect.setAttribute("width", String(w));
        rect.setAttribute("height", String(h));
        rect.setAttribute("rx", "6");
        rect.setAttribute("fill", nd.primary ? "#151E3B" : "#111318");
        rect.setAttribute("stroke", nd.color);
        rect.setAttribute("stroke-width", nd.primary ? "1.6" : "1");
        g.appendChild(rect);

        const text = document.createElementNS(ns, "text");
        text.setAttribute("x", String(nd.x));
        text.setAttribute("y", String(nd.y + 4));
        text.setAttribute("text-anchor", "middle");
        text.setAttribute("fill", "#F2F4F8");
        text.setAttribute("font-size", "11");
        text.setAttribute("font-family", "JetBrains Mono, monospace");
        text.textContent = nd.label;
        g.appendChild(text);
        svg.appendChild(g);
      }

      if (el("mini-graph-badge")) el("mini-graph-badge").textContent = scene.badge;
      if (el("mini-graph-caption-text")) el("mini-graph-caption-text").textContent = scene.caption;
    }

    document.querySelectorAll(".mini-graph-tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".mini-graph-tab").forEach((b) => {
          b.classList.remove("active");
          b.setAttribute("aria-selected", "false");
        });
        btn.classList.add("active");
        btn.setAttribute("aria-selected", "true");
        renderMiniGraphScene(btn.dataset.miniTab || "blast");
      });
    });
    renderMiniGraphScene("blast");

    if (el("btn-mini-open-ws")) {
      el("btn-mini-open-ws").addEventListener("click", () => toggleWorkspace(true, livingWeb, liquidGold));
    }

    document.querySelectorAll(".role-tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = btn.dataset.roleTab || "vibe";
        document.querySelectorAll(".role-tab-btn").forEach((b) => {
          b.classList.remove("active");
          b.setAttribute("aria-selected", "false");
        });
        btn.classList.add("active");
        btn.setAttribute("aria-selected", "true");
        ["vibe", "founder", "freelance"].forEach((k) => {
          const panel = el("role-panel-" + k);
          if (panel) panel.classList.toggle("hidden-block", k !== target);
        });
      });
    });

    await loadAuthAndPlans();
    await loadHealthAndGraph();
    if (state.isDesktopApp && !state.desktopProjectEntered) {
      updateDesktopOnboarding();
    }
    await loadModels();
  });
})();
