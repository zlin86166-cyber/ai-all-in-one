(() => {
  "use strict";

  const EVENT_COLORS = {
    read: "#FFFFFF",
    add: "#34C759",
    delete: "#FF3B30",
  };

  const GROUP_COLORS = {
    root: "#7dd3fc",
    lib: "#38bdf8",
    web: "#2dd4bf",
    skills: "#a78bfa",
    drive: "#60a5fa",
    local: "#fbbf24",
  };

  class RadialNetworkViz {
    constructor(container, options = {}) {
      this.container = container;
      this.compact = Boolean(options.compact);
      this.onHover = options.onHover || null;
      this.onNodeClick = options.onNodeClick || null;

      this.canvas = document.createElement("canvas");
      this.canvas.className = "radial-network-canvas";
      this.container.innerHTML = "";
      this.container.appendChild(this.canvas);
      this.ctx = this.canvas.getContext("2d");

      this.nodes = [];
      this.links = [];
      this.layoutNodes = [];
      this.nodeByPath = new Map();
      this.beams = [];
      this.nodeGlow = new Map();
      this.activeModelLabel = "Gemini 4 Neon";
      this.hoveredNode = null;
      this.width = 300;
      this.height = 200;
      this.cx = 150;
      this.cy = 100;
      this.radius = 70;
      this.tick = 0;

      this.resizeObserver = new ResizeObserver(() => this.resize());
      this.resizeObserver.observe(this.container);
      this.resize();
      this.bindPointer();
      this.startLoop();
    }

    resize() {
      const rect = this.container.getBoundingClientRect();
      const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
      const w = Math.max(120, Math.round(rect.width || 300));
      const h = Math.max(120, Math.round(rect.height || 200));
      this.width = w;
      this.height = h;
      this.canvas.width = Math.round(w * dpr);
      this.canvas.height = Math.round(h * dpr);
      this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      this.cx = w / 2;
      this.cy = h / 2;
      this.radius = Math.max(36, Math.min(w, h) * (this.compact ? 0.36 : 0.31));
      this.recomputeLayout();
    }

    setActiveModelLabel(label) {
      if (label) this.activeModelLabel = String(label);
    }

    setGraph(graph) {
      this.nodes = Array.isArray(graph?.nodes) ? graph.nodes : [];
      this.links = Array.isArray(graph?.links) ? graph.links : [];
      this.recomputeLayout();
    }

    recomputeLayout() {
      const list = this.nodes.length
        ? [...this.nodes].sort((a, b) => String(a.group).localeCompare(String(b.group)) || String(a.path).localeCompare(String(b.path)))
        : [
            { id: "server.ts", path: "server.ts", label: "server.ts", group: "root", size: 200, lines: 50 },
            { id: "web/app.js", path: "web/app.js", label: "app.js", group: "web", size: 200, lines: 50 },
            { id: "lib/skills.ts", path: "lib/skills.ts", label: "skills.ts", group: "lib", size: 200, lines: 50 },
          ];
      const step = (Math.PI * 2) / list.length;
      this.layoutNodes = list.map((node, idx) => {
        const angle = -Math.PI / 2 + idx * step;
        return {
          ...node,
          angle,
          x: this.cx + Math.cos(angle) * this.radius,
          y: this.cy + Math.sin(angle) * this.radius,
        };
      });
      this.nodeByPath.clear();
      for (const n of this.layoutNodes) {
        this.nodeByPath.set(n.path, n);
      }
    }

    ensureTargetNode(filePath) {
      const clean = String(filePath || "server.ts").replace(/\\/g, "/").replace(/^\.\//, "");
      if (this.nodeByPath.has(clean)) return this.nodeByPath.get(clean);
      const bySuffix = this.layoutNodes.find((n) => n.path.endsWith(`/${clean}`) || n.label === clean);
      if (bySuffix) return bySuffix;
      // Dynamically add newly created skill or external local/drive file node to the ring!
      const group = clean.startsWith("drive/")
        ? "drive"
        : clean.startsWith("local/")
          ? "local"
          : clean.includes("skills/")
            ? "skills"
            : "root";
      const label = clean.split("/").pop() || clean;
      this.nodes.push({ id: clean, path: clean, label, group, size: 100, lines: 20 });
      if (this.nodes.length > 42) this.nodes.shift();
      this.recomputeLayout();
      return this.nodeByPath.get(clean) || this.layoutNodes[0];
    }

    triggerBeam(event) {
      const target = this.ensureTargetNode(event.filePath);
      if (!target) return;
      const type = event.type === "add" || event.type === "delete" ? event.type : "read";
      const color = EVENT_COLORS[type];
      const count = type === "read" ? 1 : Math.max(1, Math.min(8, Math.round(Number(event.charCount || 100) / 100)));
      const now = performance.now();

      for (let i = 0; i < count; i++) {
        const curveOffset = (i - (count - 1) / 2) * (this.compact ? 14 : 24) + (type === "read" ? 0 : 12);
        this.beams.push({
          type,
          color,
          targetPath: target.path,
          curveOffset,
          startAt: now + i * 75,
          duration: type === "read" ? 950 : 1350,
        });
      }
      this.nodeGlow.set(target.path, { color, until: now + 1500 });
    }

    bindPointer() {
      if (this.compact) return;
      this.canvas.addEventListener("mousemove", (e) => {
        const rect = this.canvas.getBoundingClientRect();
        const mx = e.clientX - rect.left;
        const my = e.clientY - rect.top;
        let closest = null;
        let minDist = 18;
        for (const n of this.layoutNodes) {
          const d = Math.hypot(n.x - mx, n.y - my);
          if (d < minDist) {
            minDist = d;
            closest = n;
          }
        }
        this.hoveredNode = closest;
        this.canvas.style.cursor = closest ? "pointer" : "default";
        if (this.onHover) this.onHover(closest);
      });
      this.canvas.addEventListener("click", () => {
        if (this.hoveredNode && this.onNodeClick) {
          this.onNodeClick(this.hoveredNode);
        }
      });
    }

    startLoop() {
      const render = (now) => {
        this.tick = now * 0.001;
        this.draw(now);
        requestAnimationFrame(render);
      };
      requestAnimationFrame(render);
    }

    draw(now) {
      if (this.container.offsetParent === null) return;
      const ctx = this.ctx;
      const { width, height, cx, cy, radius } = this;
      if (width <= 0 || height <= 0) return;

      ctx.save();
      ctx.globalCompositeOperation = "source-over";
      ctx.fillStyle = "#060911";
      ctx.fillRect(0, 0, width, height);

      // Subtle radial backdrop glow
      const bgGrad = ctx.createRadialGradient(cx, cy, 4, cx, cy, radius * 1.45);
      bgGrad.addColorStop(0, "rgba(18, 45, 72, 0.34)");
      bgGrad.addColorStop(0.65, "rgba(8, 17, 32, 0.14)");
      bgGrad.addColorStop(1, "rgba(6, 9, 17, 0)");
      ctx.fillStyle = bgGrad;
      ctx.fillRect(0, 0, width, height);

      // Outer sci-fi rings & data ticks
      const outerR = radius + (this.compact ? 11 : 22);
      ctx.strokeStyle = "rgba(56, 189, 248, 0.18)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.arc(cx, cy, radius, 0, Math.PI * 2);
      ctx.stroke();

      ctx.strokeStyle = "rgba(148, 163, 184, 0.12)";
      ctx.beginPath();
      ctx.arc(cx, cy, outerR, 0, Math.PI * 2);
      ctx.stroke();

      const tickCount = this.compact ? 48 : 96;
      for (let i = 0; i < tickCount; i++) {
        const a = (i / tickCount) * Math.PI * 2 + this.tick * 0.04;
        const len = i % 6 === 0 ? (this.compact ? 5 : 9) : this.compact ? 2.5 : 4;
        const r1 = outerR + 2;
        const r2 = r1 + len;
        ctx.strokeStyle = i % 6 === 0 ? "rgba(125, 211, 252, 0.35)" : "rgba(100, 116, 139, 0.22)";
        ctx.beginPath();
        ctx.moveTo(cx + Math.cos(a) * r1, cy + Math.sin(a) * r1);
        ctx.lineTo(cx + Math.cos(a) * r2, cy + Math.sin(a) * r2);
        ctx.stroke();
      }

      // Passive curved Bezier chords between project modules
      ctx.lineWidth = 1;
      for (const link of this.links) {
        const a = this.nodeByPath.get(link.source);
        const b = this.nodeByPath.get(link.target);
        if (!a || !b) continue;
        ctx.strokeStyle = "rgba(56, 189, 248, 0.11)";
        ctx.beginPath();
        ctx.moveTo(a.x, a.y);
        ctx.quadraticCurveTo(cx, cy, b.x, b.y);
        ctx.stroke();
      }

      // Active glowing beams with additive blending
      ctx.globalCompositeOperation = "lighter";
      const remaining = [];
      for (const beam of this.beams) {
        const elapsed = now - beam.startAt;
        if (elapsed < 0) {
          remaining.push(beam);
          continue;
        }
        const t = elapsed / beam.duration;
        if (t >= 1) continue;
        remaining.push(beam);

        const target = this.nodeByPath.get(beam.targetPath);
        if (!target) continue;

        const dx = target.x - cx;
        const dy = target.y - cy;
        const len = Math.max(1, Math.hypot(dx, dy));
        const nx = -dy / len;
        const ny = dx / len;
        const ctrlX = cx + dx * 0.5 + nx * beam.curveOffset;
        const ctrlY = cy + dy * 0.5 + ny * beam.curveOffset;

        const alpha = t < 0.2 ? t / 0.2 : Math.max(0, 1 - (t - 0.2) / 0.8);
        ctx.save();
        // Fast outer additive glow pass (zero shadowBlur stall)
        ctx.strokeStyle = beam.color;
        ctx.globalAlpha = alpha * 0.24;
        ctx.lineWidth = beam.type === "read" ? 6.5 : 8.5;
        ctx.beginPath();
        ctx.moveTo(cx, cy);
        ctx.quadraticCurveTo(ctrlX, ctrlY, target.x, target.y);
        ctx.stroke();

        // Crisp inner core beam
        ctx.globalAlpha = alpha * 0.92;
        ctx.lineWidth = beam.type === "read" ? 1.8 : 2.3;
        ctx.beginPath();
        ctx.moveTo(cx, cy);
        ctx.quadraticCurveTo(ctrlX, ctrlY, target.x, target.y);
        ctx.stroke();

        // Travelling pulse head along quadratic Bezier
        const headT = Math.min(1, t * 1.45);
        const inv = 1 - headT;
        const px = inv * inv * cx + 2 * inv * headT * ctrlX + headT * headT * target.x;
        const py = inv * inv * cy + 2 * inv * headT * ctrlY + headT * headT * target.y;
        ctx.fillStyle = beam.color;
        ctx.globalAlpha = alpha * 0.32;
        ctx.beginPath();
        ctx.arc(px, py, this.compact ? 6.5 : 9, 0, Math.PI * 2);
        ctx.fill();
        ctx.globalAlpha = alpha;
        ctx.beginPath();
        ctx.arc(px, py, this.compact ? 2.6 : 3.6, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
      }
      this.beams = remaining;
      ctx.globalCompositeOperation = "source-over";

      // Perimeter file nodes & labels
      for (const node of this.layoutNodes) {
        const glow = this.nodeGlow.get(node.path);
        const isGlowing = glow && glow.until > now;
        const isHovered = this.hoveredNode && this.hoveredNode.path === node.path;
        const baseColor = GROUP_COLORS[node.group] || "#94a3b8";

        ctx.save();
        if (isGlowing || isHovered) {
          ctx.fillStyle = isGlowing ? glow.color : "#38bdf8";
          ctx.globalAlpha = 0.28;
          ctx.beginPath();
          ctx.arc(node.x, node.y, this.compact ? 7 : 9.5, 0, Math.PI * 2);
          ctx.fill();
          ctx.globalAlpha = 1;
        }
        ctx.fillStyle = isGlowing ? glow.color : isHovered ? "#ffffff" : baseColor;
        ctx.beginPath();
        ctx.arc(node.x, node.y, isGlowing || isHovered ? 4.2 : this.compact ? 2.4 : 3.2, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();

        if (!this.compact && this.layoutNodes.length <= 36) {
          const labelR = outerR + 16;
          const lx = cx + Math.cos(node.angle) * labelR;
          const ly = cy + Math.sin(node.angle) * labelR;
          const flip = Math.cos(node.angle) < 0;
          ctx.save();
          ctx.translate(lx, ly);
          ctx.rotate(flip ? node.angle + Math.PI : node.angle);
          ctx.textAlign = flip ? "right" : "left";
          ctx.textBaseline = "middle";
          ctx.font = "500 10.5px 'JetBrains Mono', monospace";
          ctx.fillStyle = isGlowing ? glow.color : isHovered ? "#f8fafc" : "rgba(148, 163, 184, 0.78)";
          ctx.fillText(node.label.slice(0, 18), 0, 0);
          ctx.restore();
        }
      }

      // Central AI Core Hub
      const pulse = 1 + Math.sin(this.tick * 2.8) * 0.08;
      const coreR = (this.compact ? 14 : 24) * pulse;
      ctx.save();
      const coreGrad = ctx.createRadialGradient(cx, cy, 2, cx, cy, coreR * 1.6);
      coreGrad.addColorStop(0, "rgba(56, 189, 248, 0.92)");
      coreGrad.addColorStop(0.55, "rgba(15, 118, 110, 0.45)");
      coreGrad.addColorStop(1, "rgba(6, 9, 17, 0)");
      ctx.fillStyle = coreGrad;
      ctx.beginPath();
      ctx.arc(cx, cy, coreR * 1.6, 0, Math.PI * 2);
      ctx.fill();

      ctx.fillStyle = "#081222";
      ctx.strokeStyle = "#38bdf8";
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.arc(cx, cy, this.compact ? 11 : 24, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = "#e0f2fe";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.font = this.compact ? "700 8px 'JetBrains Mono', monospace" : "700 9px 'JetBrains Mono', monospace";
      ctx.fillText(this.compact ? "AI" : this.activeModelLabel.slice(0, 8), cx, cy);
      ctx.restore();

      ctx.restore();
    }
  }

  const instances = new Set();
  let latestGraph = { nodes: [], links: [] };
  let activeModelLabel = "Gemini 4 Neon";
  let onEventCallback = null;

  window.RadialNetworkAPI = {
    mount(container, options = {}) {
      if (!container) return null;
      const viz = new RadialNetworkViz(container, options);
      viz.setGraph(latestGraph);
      viz.setActiveModelLabel(activeModelLabel);
      instances.add(viz);
      return viz;
    },
    setProjectGraph(graph) {
      latestGraph = graph || { nodes: [], links: [] };
      for (const viz of instances) viz.setGraph(latestGraph);
    },
    getGraph() {
      return latestGraph;
    },
    setActiveModelLabel(label) {
      activeModelLabel = label || "AI";
      for (const viz of instances) viz.setActiveModelLabel(activeModelLabel);
    },
    onVisualEvent(cb) {
      onEventCallback = cb;
    },
  };

  window.triggerVisualEvent = function triggerVisualEvent(payload) {
    if (!payload) return;
    const type = payload.type === "add" || payload.type === "delete" ? payload.type : "read";
    const charCount = type === "read" ? 0 : Math.max(0, Number(payload.charCount || 0));
    const beamCount = type === "read" ? 1 : Math.max(1, Math.min(8, Math.round(charCount / 100)));
    const normalized = {
      type,
      filePath: String(payload.filePath || "server.ts"),
      charCount,
      beamCount,
      source: String(payload.source || "cli"),
      timestamp: payload.timestamp || new Date().toISOString(),
    };
    for (const viz of instances) {
      viz.triggerBeam(normalized);
    }
    if (onEventCallback) onEventCallback(normalized);
  };
})();
