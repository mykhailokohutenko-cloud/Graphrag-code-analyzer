/* Independent Living Background Graph Canvas (stays calm as atmosphere; forms centered ring in Act 4) */
(function () {
  "use strict";

  const NODE_COUNT = 68;
  const LINK_DIST = 158;

  function spawnNode(w, h, immediate, idx) {
    const angle = Math.random() * Math.PI * 2;
    const speed = 0.08 + Math.random() * 0.14;
    const maxLife = 700 + Math.random() * 700;
    const fx = Math.random() * w;
    const fy = Math.random() * h;
    return {
      idx: idx,
      fx: fx,
      fy: fy,
      x: fx,
      y: fy,
      z: (Math.random() - 0.5) * 220,
      vx: Math.cos(angle) * speed,
      vy: Math.sin(angle) * speed,
      vz: (Math.random() - 0.5) * 0.1,
      size: 1.5 + Math.random() * 1.9,
      age: immediate ? Math.random() * maxLife * 0.65 : 0,
      maxLife: maxLife,
      isHub: idx % 7 === 0,
    };
  }

  class LivingWebCanvas {
    constructor(canvas) {
      this.canvas = canvas;
      this.ctx = canvas.getContext("2d");
      this.running = false;
      this.rafId = null;
      this.w = window.innerWidth || 1280;
      this.h = window.innerHeight || 720;
      this.mouseX = -9999;
      this.mouseY = -9999;
      this.scrollNorm = 0;
      this.crystalBlend = 0;
      this.rot = 0;

      this.nodes = [];
      for (let i = 0; i < NODE_COUNT; i++) {
        this.nodes.push(spawnNode(this.w, this.h, true, i));
      }

      this.pulses = [];
      for (let i = 0; i < 12; i++) {
        this.pulses.push({
          a: Math.floor(Math.random() * NODE_COUNT),
          b: Math.floor(Math.random() * NODE_COUNT),
          t: Math.random(),
          speed: 0.007 + Math.random() * 0.009,
        });
      }

      window.addEventListener("resize", () => this.resize());
      window.addEventListener("mousemove", (e) => {
        this.mouseX = e.clientX;
        this.mouseY = e.clientY;
      });
      window.addEventListener("mouseleave", () => {
        this.mouseX = -9999;
        this.mouseY = -9999;
      });
      window.addEventListener(
        "scroll",
        () => {
          const maxScroll = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);
          this.scrollNorm = Math.max(0, Math.min(1, (window.scrollY || 0) / maxScroll));
        },
        { passive: true }
      );
      this.resize();
    }

    resize() {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      this.w = window.innerWidth || 1280;
      this.h = window.innerHeight || 720;
      this.canvas.width = Math.floor(this.w * dpr);
      this.canvas.height = Math.floor(this.h * dpr);
      this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    start() {
      if (this.running) return;
      this.running = true;
      const loop = () => {
        if (!this.running) return;
        this.step();
        this.render();
        this.rafId = requestAnimationFrame(loop);
      };
      this.rafId = requestAnimationFrame(loop);
    }

    stop() {
      this.running = false;
      if (this.rafId !== null) {
        cancelAnimationFrame(this.rafId);
        this.rafId = null;
      }
    }

    step() {
      this.rot += 0.0016;
      const targetCrystal = Math.max(0, Math.min(1, (this.scrollNorm - 0.45) / 0.30));
      this.crystalBlend += (targetCrystal - this.crystalBlend) * 0.08;

      const cx = this.w * 0.5;
      const cy = this.h * 0.5;
      const baseR = Math.min(this.w, this.h) * 0.32;

      for (let i = 0; i < this.nodes.length; i++) {
        const nd = this.nodes[i];
        nd.age += 1;
        if (nd.age >= nd.maxLife && this.crystalBlend < 0.15) {
          this.nodes[i] = spawnNode(this.w, this.h, false, i);
          continue;
        }

        const depthFactor = 0.65 + ((nd.z + 110) / 220) * 0.7;
        nd.fx += nd.vx * depthFactor;
        nd.fy += nd.vy * depthFactor;
        nd.z += nd.vz;

        if (nd.z < -110 || nd.z > 110) nd.vz *= -1;
        if (nd.fx < -30) nd.fx = this.w + 30;
        if (nd.fx > this.w + 30) nd.fx = -30;
        if (nd.fy < -30) nd.fy = this.h + 30;
        if (nd.fy > this.h + 30) nd.fy = -30;

        const layer = i % 3;
        const r = baseR * (0.62 + layer * 0.24);
        const a = (i / NODE_COUNT) * Math.PI * 2 + this.rot * (layer === 1 ? -1 : 1);
        const tx = cx + Math.cos(a) * r;
        const ty = cy + Math.sin(a) * r;

        nd.x = nd.fx + (tx - nd.fx) * this.crystalBlend;
        nd.y = nd.fy + (ty - nd.fy) * this.crystalBlend;

        const dx = this.mouseX - nd.x;
        const dy = this.mouseY - nd.y;
        const dist = Math.hypot(dx, dy);
        if (dist > 40 && dist < 190) {
          nd.fx += (dx / dist) * 0.12;
          nd.fy += (dy / dist) * 0.12;
        }
      }

      for (const p of this.pulses) {
        p.t += p.speed;
        if (p.t >= 1) {
          p.t = 0;
          p.a = Math.floor(Math.random() * this.nodes.length);
          let best = (p.a + 1) % this.nodes.length;
          let bestD = Infinity;
          const na = this.nodes[p.a];
          for (let j = 0; j < this.nodes.length; j++) {
            if (j === p.a) continue;
            const d = Math.hypot(na.x - this.nodes[j].x, na.y - this.nodes[j].y);
            if (d < LINK_DIST && d < bestD) {
              bestD = d;
              best = j;
            }
          }
          p.b = best;
        }
      }
    }

    textSafeAlpha(x, y) {
      if (this.crystalBlend > 0.3) return 1.0;
      const nx = (x - this.w * 0.5) / (this.w * 0.34);
      const ny = (y - this.h * 0.46) / (this.h * 0.28);
      const d = Math.hypot(nx, ny);
      return d < 1.0 ? 0.16 + 0.84 * d * d : 1.0;
    }

    lifeAlpha(nd) {
      if (this.crystalBlend > 0.4) return 0.9;
      const fadeIn = Math.min(1, nd.age / 85);
      const fadeOut = Math.min(1, (nd.maxLife - nd.age) / 110);
      return Math.max(0, Math.min(fadeIn, fadeOut)) * this.textSafeAlpha(nd.x, nd.y);
    }

    render() {
      const ctx = this.ctx;
      const isLight = document.documentElement.getAttribute("data-theme") === "light";
      const goldRGB = isLight ? "142, 107, 36" : "238, 218, 178";
      const pulseColor = isLight ? "rgba(154, 116, 31, 0.92)" : "rgba(255, 245, 218, 0.96)";

      ctx.clearRect(0, 0, this.w, this.h);

      ctx.lineWidth = 0.85;
      for (let i = 0; i < this.nodes.length; i++) {
        const a = this.nodes[i];
        const la = this.lifeAlpha(a);
        if (la <= 0.02) continue;

        for (let j = i + 1; j < this.nodes.length; j++) {
          const b = this.nodes[j];
          const dist = Math.hypot(a.x - b.x, a.y - b.y);
          if (dist < LINK_DIST) {
            const lb = this.lifeAlpha(b);
            const alpha = (1 - dist / LINK_DIST) * Math.min(la, lb) * (isLight ? 0.30 : 0.32);
            if (alpha <= 0.015) continue;
            ctx.strokeStyle = "rgba(" + goldRGB + "," + alpha.toFixed(3) + ")";
            ctx.beginPath();
            ctx.moveTo(a.x, a.y);
            ctx.lineTo(b.x, b.y);
            ctx.stroke();
          }
        }
      }

      for (const p of this.pulses) {
        const a = this.nodes[p.a];
        const b = this.nodes[p.b];
        if (!a || !b) continue;
        if (Math.hypot(a.x - b.x, a.y - b.y) > LINK_DIST * 1.15) continue;
        const px = a.x + (b.x - a.x) * p.t;
        const py = a.y + (b.y - a.y) * p.t;
        ctx.fillStyle = pulseColor;
        ctx.globalAlpha = this.textSafeAlpha(px, py) * 0.85;
        ctx.beginPath();
        ctx.arc(px, py, 2.0, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1.0;

      for (let i = 0; i < this.nodes.length; i++) {
        const nd = this.nodes[i];
        const la = this.lifeAlpha(nd);
        if (la <= 0.02) continue;
        const alpha = la * (0.45 + ((nd.z + 110) / 220) * 0.50);
        if (nd.isHub) {
          ctx.fillStyle = "rgba(" + goldRGB + "," + (alpha * 0.18).toFixed(3) + ")";
          ctx.beginPath();
          ctx.arc(nd.x, nd.y, nd.size * 3.2, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.fillStyle = "rgba(" + goldRGB + "," + alpha.toFixed(3) + ")";
        ctx.beginPath();
        ctx.arc(nd.x, nd.y, nd.size, 0, Math.PI * 2);
        ctx.fill();
      }
    }
  }

  window.LivingWebCanvas = LivingWebCanvas;
})();
