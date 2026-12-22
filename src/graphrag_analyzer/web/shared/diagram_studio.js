/* GraphRAG Diagram Studio & Export Utilities (Safe DOM API) */
(function () {
  "use strict";

  let _renderSeq = 0;

  function _isDarkTheme() {
    const t = document.documentElement.getAttribute("data-theme") || "";
    if (t === "light" || t === "paper") return false;
    return true;
  }

  function _resolveBgColor(bgMode) {
    if (bgMode === "transparent") return null;
    if (bgMode === "light") return "#ffffff";
    if (bgMode === "dark") return "#111213";
    return _isDarkTheme() ? "#111213" : "#ffffff";
  }

  function _triggerDownload(blobOrUrl, filename) {
    const a = document.createElement("a");
    if (typeof blobOrUrl === "string") {
      a.href = blobOrUrl;
    } else {
      a.href = URL.createObjectURL(blobOrUrl);
    }
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    if (typeof blobOrUrl !== "string") {
      setTimeout(() => URL.revokeObjectURL(a.href), 1500);
    }
  }

  function _getMermaidThemeVars(dark) {
    if (dark) {
      return {
        background: "transparent",
        primaryColor: "#18191b",
        primaryTextColor: "#f2f1ed",
        primaryBorderColor: "#cda353",
        lineColor: "#eccb86",
        secondaryColor: "#202124",
        tertiaryColor: "#141310",
        edgeLabelBackground: "#111213",
        clusterBkg: "rgba(24, 25, 27, 0.72)",
        clusterBorder: "rgba(236, 203, 134, 0.36)",
        actorBkg: "#18191b",
        actorBorder: "#eccb86",
        actorTextColor: "#f2f1ed",
        actorLineColor: "rgba(236, 203, 134, 0.35)",
        signalColor: "#eccb86",
        signalTextColor: "#f2f1ed",
        noteBkgColor: "#202124",
        noteBorderColor: "#cda353",
        noteTextColor: "#f2f1ed",
        fontFamily: "Inter, system-ui, sans-serif",
        fontSize: "13px",
      };
    }
    return {
      background: "transparent",
      primaryColor: "#ffffff",
      primaryTextColor: "#1a1917",
      primaryBorderColor: "#cda353",
      lineColor: "#b48327",
      secondaryColor: "#f5f1e6",
      tertiaryColor: "#faf9f5",
      edgeLabelBackground: "#faf9f5",
      clusterBkg: "rgba(250, 249, 245, 0.85)",
      clusterBorder: "rgba(180, 131, 39, 0.40)",
      actorBkg: "#ffffff",
      actorBorder: "#b48327",
      actorTextColor: "#1a1917",
      actorLineColor: "rgba(180, 131, 39, 0.35)",
      signalColor: "#b48327",
      signalTextColor: "#1a1917",
      noteBkgColor: "#f5f1e6",
      noteBorderColor: "#cda353",
      noteTextColor: "#1a1917",
      fontFamily: "Inter, system-ui, sans-serif",
      fontSize: "13px",
    };
  }

  function _straightenFlowchartEdges(svgEl, direction) {
    if (!svgEl) return;
    const isHoriz = direction === "LR" || direction === "RL";
    const paths = Array.from(svgEl.querySelectorAll("path.flowchart-link"));
    paths.forEach((p, idx) => {
      const d = p.getAttribute("d");
      if (!d) return;
      const nums = d.match(/-?\d+(?:\.\d+)?(?:e[-+]?\d+)?/gi);
      if (!nums || nums.length < 4) return;
      const x0 = parseFloat(nums[0]);
      const y0 = parseFloat(nums[1]);
      const xEnd = parseFloat(nums[nums.length - 2]);
      const yEnd = parseFloat(nums[nums.length - 1]);
      if ([x0, y0, xEnd, yEnd].some((v) => Number.isNaN(v))) return;

      const offset = ((idx % 5) - 2) * 5;
      if (isHoriz) {
        if (Math.abs(y0 - yEnd) < 6) {
          p.setAttribute("d", `M ${x0},${y0} L ${xEnd},${y0}`);
        } else {
          const midX = Math.round((x0 + xEnd) / 2 + offset);
          p.setAttribute("d", `M ${x0},${y0} L ${midX},${y0} L ${midX},${yEnd} L ${xEnd},${yEnd}`);
        }
      } else if (Math.abs(x0 - xEnd) < 6) {
        p.setAttribute("d", `M ${x0},${y0} L ${x0},${yEnd}`);
      } else {
        const midY = Math.round((y0 + yEnd) / 2 + offset);
        p.setAttribute("d", `M ${x0},${y0} L ${x0},${midY} L ${xEnd},${midY} L ${xEnd},${yEnd}`);
      }
    });
  }

  let _pzState = { scale: 1, tx: 0, ty: 0, dragging: false, startX: 0, startY: 0, targetEl: null, onScale: null };

  function _applyPanZoomTransform() {
    if (!_pzState.targetEl) return;
    _pzState.targetEl.style.transform = `translate(${_pzState.tx}px, ${_pzState.ty}px) scale(${_pzState.scale})`;
    if (typeof _pzState.onScale === "function") {
      _pzState.onScale(_pzState.scale);
    }
  }

  function attachPanZoom(viewportEl, targetEl, onScaleChange) {
    if (!viewportEl || !targetEl) return;
    _pzState.targetEl = targetEl;
    _pzState.onScale = onScaleChange || null;
    if (viewportEl.dataset.pzBound === "1") return;
    viewportEl.dataset.pzBound = "1";

    viewportEl.addEventListener("mousedown", (ev) => {
      if (ev.button !== 0) return;
      if (ev.target && ev.target.closest && ev.target.closest("g.node, button, input, .diagram-pill, .diagram-legend")) return;
      _pzState.dragging = true;
      _pzState.startX = ev.clientX - _pzState.tx;
      _pzState.startY = ev.clientY - _pzState.ty;
      viewportEl.style.cursor = "grabbing";
    });
    window.addEventListener("mousemove", (ev) => {
      if (!_pzState.dragging) return;
      _pzState.tx = ev.clientX - _pzState.startX;
      _pzState.ty = ev.clientY - _pzState.startY;
      _applyPanZoomTransform();
    });
    window.addEventListener("mouseup", () => {
      if (!_pzState.dragging) return;
      _pzState.dragging = false;
      viewportEl.style.cursor = "grab";
    });
    viewportEl.addEventListener("wheel", (ev) => {
      ev.preventDefault();
      const factor = ev.deltaY < 0 ? 1.12 : 0.89;
      const next = Math.max(0.35, Math.min(2.8, _pzState.scale * factor));
      const rect = viewportEl.getBoundingClientRect();
      const cx = ev.clientX - rect.left;
      const cy = ev.clientY - rect.top;
      const ratio = next / _pzState.scale;
      _pzState.tx = cx - (cx - _pzState.tx) * ratio;
      _pzState.ty = cy - (cy - _pzState.ty) * ratio;
      _pzState.scale = next;
      _applyPanZoomTransform();
    }, { passive: false });
  }

  function zoomDiagramBy(factor) {
    _pzState.scale = Math.max(0.35, Math.min(2.8, _pzState.scale * factor));
    _applyPanZoomTransform();
  }

  function resetDiagramView() {
    _pzState.scale = 1;
    _pzState.tx = 0;
    _pzState.ty = 0;
    _applyPanZoomTransform();
  }

  function _animateSvgProgressively(svgEl) {
    if (!svgEl) return;
    if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      return;
    }
    const nodes = Array.from(svgEl.querySelectorAll("g.node, g.cluster, g.actor"));
    const edges = Array.from(
      svgEl.querySelectorAll("path.flowchart-link, g.edgePath, line.messageLine0, line.messageLine1, path.messageLine0, path.messageLine1, g.edgeLabel")
    );
    nodes.forEach((el, idx) => {
      el.style.opacity = "0";
      el.style.transition = "opacity 280ms ease";
      const delay = Math.min(idx * 26, 520);
      setTimeout(() => {
        el.style.opacity = "1";
      }, 20 + delay);
    });
    const edgeBase = Math.min(nodes.length * 22, 340);
    edges.forEach((el, idx) => {
      el.style.opacity = "0";
      el.style.transition = "opacity 260ms ease";
      const delay = edgeBase + Math.min(idx * 16, 480);
      setTimeout(() => {
        el.style.opacity = "1";
      }, 30 + delay);
    });
  }

  async function renderMermaidInto(containerEl, mermaidCode, opts) {
    if (!containerEl) return;
    const options = opts || {};
    while (containerEl.firstChild) containerEl.removeChild(containerEl.firstChild);

    const code = String(mermaidCode || "").trim();
    if (!code) {
      const empty = document.createElement("div");
      empty.className = "diagram-empty";
      empty.textContent = "Нет данных для построения схемы.";
      containerEl.appendChild(empty);
      return;
    }

    if (!window.mermaid || typeof window.mermaid.render !== "function") {
      const pre = document.createElement("pre");
      pre.className = "code-block";
      pre.textContent = code;
      containerEl.appendChild(pre);
      return;
    }

    const dark = _isDarkTheme();
    window.mermaid.initialize({
      startOnLoad: false,
      securityLevel: "strict",
      theme: "base",
      themeVariables: _getMermaidThemeVars(dark),
      flowchart: { useMaxWidth: false, htmlLabels: false, curve: "linear", nodeSpacing: 52, rankSpacing: 68 },
      sequence: { useMaxWidth: true, showSequenceNumbers: true },
    });

    const renderCode =
      code.startsWith("%%{init:") || !/^flowchart\b/m.test(code)
        ? code
        : '%%{init: {"flowchart": {"curve": "linear"}}}%%\n' + code;

    const uid = "gr-mmd-" + ++_renderSeq;
    try {
      const res = await window.mermaid.render(uid, renderCode);
      const svgText = res && res.svg ? res.svg : "";
      const doc = new DOMParser().parseFromString(svgText, "image/svg+xml");
      const svgEl = doc.documentElement;
      if (!svgEl || svgEl.nodeName.toLowerCase() !== "svg") {
        throw new Error("Invalid SVG output");
      }
      const imported = document.importNode(svgEl, true);
      imported.style.maxWidth = "none";
      imported.style.height = "auto";
      const dirMatch = code.match(/^flowchart\s+(TD|BT|LR|RL)\b/m);
      _straightenFlowchartEdges(imported, dirMatch ? dirMatch[1] : "TD");
      containerEl.appendChild(imported);

      if (options.animate !== false) {
        _animateSvgProgressively(imported);
      }

      if (options.nodeMap && typeof options.onNodeClick === "function") {
        const nodeGroups = imported.querySelectorAll("g.node, g[id*='N']");
        nodeGroups.forEach((g) => {
          const gid = g.getAttribute("id") || "";
          const m = gid.match(/\b(N\d+)\b/);
          if (!m) return;
          const realId = options.nodeMap[m[1]];
          if (!realId) return;
          g.style.cursor = "pointer";
          g.addEventListener("click", () => {
            nodeGroups.forEach((other) => other.classList.remove("diagram-node-active"));
            g.classList.add("diagram-node-active");
            options.onNodeClick(realId, m[1]);
          });
        });
      }
    } catch (err) {
      const errBox = document.createElement("div");
      errBox.className = "diagram-error";
      errBox.textContent = "Ошибка рендера схемы: " + (err && err.message ? err.message : String(err));
      const pre = document.createElement("pre");
      pre.className = "code-block";
      pre.textContent = code;
      containerEl.appendChild(errBox);
      containerEl.appendChild(pre);
    }
  }

  function exportDiagramMmd(mermaidCode, filename) {
    const blob = new Blob([String(mermaidCode || "")], { type: "text/plain;charset=utf-8" });
    _triggerDownload(blob, filename || "diagram.mmd");
  }

  function exportDiagramSvg(containerEl, filename, bgMode) {
    const svg = containerEl ? containerEl.querySelector("svg") : null;
    if (!svg) return false;
    const cloned = svg.cloneNode(true);
    const fill = _resolveBgColor(bgMode);
    if (fill) {
      const ns = "http://www.w3.org/2000/svg";
      const bg = document.createElementNS(ns, "rect");
      bg.setAttribute("width", "100%");
      bg.setAttribute("height", "100%");
      bg.setAttribute("fill", fill);
      cloned.insertBefore(bg, cloned.firstChild);
    }
    const xml = new XMLSerializer().serializeToString(cloned);
    const blob = new Blob([xml], { type: "image/svg+xml;charset=utf-8" });
    _triggerDownload(blob, filename || "diagram.svg");
    return true;
  }

  function exportDiagramPng(containerEl, filename, bgMode) {
    const svg = containerEl ? containerEl.querySelector("svg") : null;
    if (!svg) return false;
    const rect = svg.getBoundingClientRect();
    const vb = svg.viewBox && svg.viewBox.baseVal ? svg.viewBox.baseVal : null;
    const w = Math.max(400, Math.round((vb && vb.width) || rect.width || 960));
    const h = Math.max(300, Math.round((vb && vb.height) || rect.height || 600));
    const scale = 2;

    const cloned = svg.cloneNode(true);
    cloned.setAttribute("width", String(w));
    cloned.setAttribute("height", String(h));
    const xml = new XMLSerializer().serializeToString(cloned);
    const svgUrl = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(xml);

    const img = new Image();
    img.onload = function () {
      const c = document.createElement("canvas");
      c.width = w * scale;
      c.height = h * scale;
      const ctx = c.getContext("2d");
      const fill = _resolveBgColor(bgMode);
      if (fill) {
        ctx.fillStyle = fill;
        ctx.fillRect(0, 0, c.width, c.height);
      }
      ctx.scale(scale, scale);
      ctx.drawImage(img, 0, 0, w, h);
      c.toBlob((blob) => {
        if (blob) _triggerDownload(blob, filename || "diagram.png");
      }, "image/png");
    };
    img.src = svgUrl;
    return true;
  }

  function exportGraphPng(canvasEl, filename, bgMode) {
    if (!canvasEl || !canvasEl.width || !canvasEl.height) return false;
    const c = document.createElement("canvas");
    c.width = canvasEl.width;
    c.height = canvasEl.height;
    const ctx = c.getContext("2d");
    const fill = _resolveBgColor(bgMode);
    if (fill) {
      ctx.fillStyle = fill;
      ctx.fillRect(0, 0, c.width, c.height);
    }
    ctx.drawImage(canvasEl, 0, 0);
    c.toBlob((blob) => {
      if (blob) _triggerDownload(blob, filename || "graph.png");
    }, "image/png");
    return true;
  }

  function exportGraphSvg(nodes, edges, filename, bgMode) {
    const list = Array.isArray(nodes) ? nodes : [];
    const edgeList = Array.isArray(edges) ? edges : [];
    if (!list.length) return false;

    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    const byId = new Map();
    list.forEach((n) => {
      const x = Number(n.x || 0);
      const y = Number(n.y || 0);
      if (x < minX) minX = x;
      if (y < minY) minY = y;
      if (x > maxX) maxX = x;
      if (y > maxY) maxY = y;
      byId.set(n.id, n);
    });
    const pad = 60;
    const vx = Math.floor(minX - pad);
    const vy = Math.floor(minY - pad);
    const vw = Math.max(200, Math.ceil(maxX - minX + pad * 2));
    const vh = Math.max(200, Math.ceil(maxY - minY + pad * 2));

    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("xmlns", ns);
    svg.setAttribute("viewBox", `${vx} ${vy} ${vw} ${vh}`);
    svg.setAttribute("width", String(vw));
    svg.setAttribute("height", String(vh));

    const fill = _resolveBgColor(bgMode);
    if (fill) {
      const bg = document.createElementNS(ns, "rect");
      bg.setAttribute("x", String(vx));
      bg.setAttribute("y", String(vy));
      bg.setAttribute("width", String(vw));
      bg.setAttribute("height", String(vh));
      bg.setAttribute("fill", fill);
      svg.appendChild(bg);
    }

    const isLight = bgMode === "light" || (bgMode !== "dark" && !_isDarkTheme());
    edgeList.forEach((e) => {
      const s = byId.get(e.source || e.src_id);
      const t = byId.get(e.target || e.dst_id);
      if (!s || !t) return;
      const line = document.createElementNS(ns, "line");
      line.setAttribute("x1", String(Math.round(s.x || 0)));
      line.setAttribute("y1", String(Math.round(s.y || 0)));
      line.setAttribute("x2", String(Math.round(t.x || 0)));
      line.setAttribute("y2", String(Math.round(t.y || 0)));
      line.setAttribute("stroke", isLight ? "#cda353" : "rgba(236, 203, 134, 0.35)");
      line.setAttribute("stroke-width", "1.2");
      svg.appendChild(line);
    });

    list.forEach((n) => {
      const x = Math.round(n.x || 0);
      const y = Math.round(n.y || 0);
      const r = Math.max(5, Math.min(16, Number(n.radius || 7)));
      const circle = document.createElementNS(ns, "circle");
      circle.setAttribute("cx", String(x));
      circle.setAttribute("cy", String(y));
      circle.setAttribute("r", String(r));
      circle.setAttribute("fill", n.color || "#eccb86");
      svg.appendChild(circle);

      const text = document.createElementNS(ns, "text");
      text.setAttribute("x", String(x));
      text.setAttribute("y", String(y + r + 12));
      text.setAttribute("text-anchor", "middle");
      text.setAttribute("font-family", "sans-serif");
      text.setAttribute("font-size", "10");
      text.setAttribute("fill", isLight ? "#1a1917" : "#f2f1ed");
      text.textContent = String(n.human_label || n.name || n.id || "").slice(0, 32);
      svg.appendChild(text);
    });

    const xml = new XMLSerializer().serializeToString(svg);
    const blob = new Blob([xml], { type: "image/svg+xml;charset=utf-8" });
    _triggerDownload(blob, filename || "graph.svg");
    return true;
  }

  function exportGraphJson(nodes, edges, filename) {
    const payload = {
      exported_at: new Date().toISOString(),
      node_count: Array.isArray(nodes) ? nodes.length : 0,
      edge_count: Array.isArray(edges) ? edges.length : 0,
      nodes: (nodes || []).map((n) => ({
        id: n.id,
        name: n.name || n.qualified_name || n.id,
        human_label: n.human_label || "",
        entity_type: n.entity_type || "",
        file_path: n.file_path || "",
        lineno: n.lineno || 0,
      })),
      edges: (edges || []).map((e) => ({
        source: e.source || e.src_id,
        target: e.target || e.dst_id,
        edge_type: e.edge_type || "calls",
      })),
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json;charset=utf-8" });
    _triggerDownload(blob, filename || "graph.json");
    return true;
  }

  window.GraphRAGDiagrams = {
    renderMermaidInto,
    attachPanZoom,
    zoomDiagramBy,
    resetDiagramView,
    exportDiagramMmd,
    exportDiagramSvg,
    exportDiagramPng,
    exportGraphPng,
    exportGraphSvg,
    exportGraphJson,
  };
})();
