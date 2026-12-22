/* Unified 3D WebGL Planetary Gold Accretion System:
   - Hero (s=0): 360 tiny 3D gold particles drifting in FREE CHAOTIC 3D motion (zero spiral, zero core)
   - Chain-Reaction Gravity Wave: expanding capture radius pulls nearby particles into a 3D spiral first,
     gradually awakening farther particles outward across the screen
   - Continuous smooth mass conservation (zero stepped frames)
   - Localized capillary surface ripples at the EXACT 3D impact point of each absorbed droplet
     (the rest of the nugget stays solid & calm — never wobbles like jelly!) */
(function () {
  "use strict";

  const PARTICLE_COUNT = 360;

  /* ---- PASS 1: 3D Raymarching PBR Gold Core with Localized Impact Ripples -> 3D GraphRAG ---- */
  const CORE_VERT = `
    attribute vec2 a_pos;
    varying vec2 v_uv;
    void main() {
      v_uv = a_pos * 0.5 + 0.5;
      gl_Position = vec4(a_pos, 0.0, 1.0);
    }
  `;

  const CORE_FRAG = `
    precision highp float;
    varying vec2 v_uv;

    uniform vec2 u_res;
    uniform float u_time;
    uniform vec2 u_mouse;
    uniform float u_scroll;
    uniform float u_light_mode;
    uniform vec3 u_core_pos;
    uniform float u_core_radius;
    uniform float u_graph_t;
    // 12 simultaneous droplet impacts/ejections: xyz = local unit direction on core, w = signed age (>0 absorb, <0 eject)
    uniform vec4 u_imp[12];

    #define PI 3.14159265359

    mat2 rot2(float a) {
      float c = cos(a);
      float s = sin(a);
      return mat2(c, -s, s, c);
    }

    float hash31(vec3 p) {
      p = fract(p * 0.1031);
      p += dot(p, p.yzx + 33.33);
      return fract((p.x + p.y) * p.z);
    }

    float noise3(vec3 p) {
      vec3 i = floor(p);
      vec3 f = fract(p);
      f = f * f * (3.0 - 2.0 * f);
      return mix(
        mix(
          mix(hash31(i + vec3(0,0,0)), hash31(i + vec3(1,0,0)), f.x),
          mix(hash31(i + vec3(0,1,0)), hash31(i + vec3(1,1,0)), f.x),
          f.y
        ),
        mix(
          mix(hash31(i + vec3(0,0,1)), hash31(i + vec3(1,0,1)), f.x),
          mix(hash31(i + vec3(0,1,1)), hash31(i + vec3(1,1,1)), f.x),
          f.y
        ),
        f.z
      );
    }

    float fbm3(vec3 p) {
      float v = 0.0;
      float amp = 0.54;
      for (int i = 0; i < 3; i++) {
        v += amp * noise3(p);
        p = p * 2.04 + vec3(1.7, 3.1, 2.3);
        amp *= 0.46;
      }
      return v;
    }

    float smin(float a, float b, float k) {
      float h = clamp(0.5 + 0.5 * (b - a) / max(0.001, k), 0.0, 1.0);
      return mix(b, a, h) - k * h * (1.0 - h);
    }

    float sdCapsule(vec3 p, vec3 a, vec3 b, float r) {
      vec3 pa = p - a;
      vec3 ba = b - a;
      float h = clamp(dot(pa, ba) / max(0.0001, dot(ba, ba)), 0.0, 1.0);
      return length(pa - ba * h) - r;
    }

    // Localized liquid impact ripple (imp.w > 0) AND conical meniscus pinch-off + tight recoil ripple (imp.w < 0)
    float impactRipple(vec3 dirN, vec4 imp) {
      float raw = imp.w;
      if (abs(raw) < 0.0001 || abs(raw) > 1.8) return 0.0;
      float ang = length(dirN - imp.xyz);
      if (raw > 0.0) {
        // Inward droplet absorption: crisp dimple + slightly stronger localized capillary rings
        float dimple = exp(-ang * 14.0) * sin(clamp(raw / 0.16, 0.0, 1.0) * PI) * 0.014;
        float spatial = exp(-ang * 4.0);
        float temporal = exp(-raw * 2.0) * smoothstep(0.0, 0.04, raw);
        float wave = sin(ang * 16.0 - raw * 10.5);
        return dimple + wave * spatial * temporal * 0.017;
      } else {
        // Outward droplet ejection: sleek shorter pointed liquid meniscus CONE (exp(-k*ang)) + subtle recoil rings
        float eAge = -raw;
        float conePhase = clamp(eAge / 0.28, 0.0, 1.0);
        float coneEnv = sin(conePhase * PI) * (1.0 - 0.15 * conePhase);
        float cone = exp(-ang * 15.0) * coneEnv * 0.036;
        float recoilT = max(0.0, eAge - 0.10);
        float spatial = exp(-ang * 4.0);
        float temporal = exp(-recoilT * 2.0) * smoothstep(0.0, 0.045, recoilT);
        float wave = sin(ang * 16.0 - recoilT * 10.5);
        return -cone + wave * spatial * temporal * 0.014;
      }
    }

    float evalAllRipples(vec3 dirWorld) {
      if (u_graph_t >= 0.78 || u_core_radius <= 0.02) return 0.0;
      float ripScale = min(1.0, u_core_radius * 2.4) * (1.0 - u_graph_t * 0.85);
      float ripples = 0.0;
      for (int i = 0; i < 12; i++) {
        ripples += impactRipple(dirWorld, u_imp[i]);
      }
      return clamp(ripples, -0.048, 0.045) * ripScale;
    }

    float mapSDF(vec3 p) {
      if (u_core_radius < 0.0008) return 10.0;

      vec3 qWorld = p - u_core_pos;
      vec3 dirWorld = normalize(qWorld + vec3(0.0001));
      float ripples = evalAllRipples(dirWorld);

      vec3 q = qWorld;
      q.xz *= rot2(u_time * 0.14 + u_scroll * 3.8 + (u_mouse.x - 0.5) * 0.45);
      q.xy *= rot2(u_time * 0.06 + (u_mouse.y - 0.5) * 0.25);

      float hubR = mix(u_core_radius, 0.23, u_graph_t);
      float d = length(q * vec3(1.05, 0.93, 1.02)) - hubR;

      // Subtle natural sculptural relief (kept calm so liquid droplet ripples stand out vividly!)
      float relief = (fbm3(q * 2.4) - 0.5) * 0.13 * hubR * (1.0 - u_graph_t * 0.8);
      d += relief + ripples;

      if (u_graph_t > 0.01) {
        float distOut = mix(0.22, 1.04, u_graph_t);
        float nodeR   = mix(0.18, 0.135, u_graph_t);
        float edgeR   = mix(0.075, 0.028, u_graph_t);
        float jK      = mix(0.28, 0.06, u_graph_t);

        vec3 v0 = vec3( distOut * 1.06,  0.14 * distOut,  0.08 * distOut);
        vec3 v1 = vec3(-distOut * 0.94, -0.12 * distOut,  0.16 * distOut);
        vec3 v2 = vec3( 0.10 * distOut,  distOut * 0.96, -0.14 * distOut);
        vec3 v3 = vec3(-0.08 * distOut, -distOut * 0.94,  0.12 * distOut);
        vec3 v4 = vec3( 0.16 * distOut, -0.10 * distOut,  distOut * 1.00);
        vec3 v5 = vec3(-0.14 * distOut,  0.14 * distOut, -distOut * 1.02);

        float dn = length(q - v0) - nodeR;
        dn = min(dn, length(q - v1) - nodeR * 0.92);
        dn = min(dn, length(q - v2) - nodeR * 1.04);
        dn = min(dn, length(q - v3) - nodeR * 0.90);
        dn = min(dn, length(q - v4) - nodeR * 0.96);
        dn = min(dn, length(q - v5) - nodeR * 0.88);

        float de = sdCapsule(q, vec3(0.0), v0, edgeR);
        de = min(de, sdCapsule(q, vec3(0.0), v1, edgeR));
        de = min(de, sdCapsule(q, vec3(0.0), v2, edgeR));
        de = min(de, sdCapsule(q, vec3(0.0), v3, edgeR));
        de = min(de, sdCapsule(q, vec3(0.0), v4, edgeR));
        de = min(de, sdCapsule(q, vec3(0.0), v5, edgeR));

        float outerR = edgeR * smoothstep(0.18, 0.72, u_graph_t);
        if (outerR > 0.004) {
          de = min(de, sdCapsule(q, v0, v2, outerR));
          de = min(de, sdCapsule(q, v2, v1, outerR));
          de = min(de, sdCapsule(q, v1, v3, outerR));
          de = min(de, sdCapsule(q, v3, v0, outerR));
          de = min(de, sdCapsule(q, v0, v4, outerR));
          de = min(de, sdCapsule(q, v4, v1, outerR));
          de = min(de, sdCapsule(q, v2, v5, outerR));
          de = min(de, sdCapsule(q, v5, v3, outerR));
        }
        float dGraph = smin(dn, de, jK);
        d = smin(d, dGraph, jK);
      }

      return d;
    }

    vec3 calcNormal(vec3 p) {
      vec2 e = vec2(0.0028, -0.0028);
      return normalize(
        e.xyy * mapSDF(p + e.xyy) +
        e.yyx * mapSDF(p + e.yyx) +
        e.yxy * mapSDF(p + e.yxy) +
        e.xxx * mapSDF(p + e.xxx)
      );
    }

    float calcAO(vec3 pos, vec3 N) {
      float occ = 0.0;
      float sca = 1.0;
      for (int i = 1; i <= 4; i++) {
        float h = 0.04 + 0.08 * float(i);
        float d = mapSDF(pos + h * N);
        occ += (h - d) * sca;
        sca *= 0.72;
      }
      return clamp(1.0 - 2.6 * occ, 0.0, 1.0);
    }

    float DistributionGGX(vec3 N, vec3 H, float roughness) {
      float a = roughness * roughness;
      float a2 = a * a;
      float NdotH = max(dot(N, H), 0.0);
      float denom = NdotH * NdotH * (a2 - 1.0) + 1.0;
      return a2 / max(PI * denom * denom, 0.0001);
    }

    float GeometrySchlickGGX(float NdotV, float roughness) {
      float r = roughness + 1.0;
      float k = (r * r) / 8.0;
      return NdotV / max(NdotV * (1.0 - k) + k, 0.0001);
    }

    float GeometrySmith(vec3 N, vec3 V, vec3 L, float roughness) {
      return GeometrySchlickGGX(max(dot(N, V), 0.0), roughness) *
             GeometrySchlickGGX(max(dot(N, L), 0.0), roughness);
    }

    vec3 FresnelSchlick(float cosTheta, vec3 F0) {
      return F0 + (1.0 - F0) * pow(clamp(1.0 - cosTheta, 0.0, 1.0), 5.0);
    }

    vec3 studioIBL(vec3 R, float roughness, float isLight) {
      float strip1 = smoothstep(0.40, 0.92, dot(R, normalize(vec3(-0.55, 0.78, 0.45))));
      float strip2 = smoothstep(0.56, 0.95, dot(R, normalize(vec3(0.88, -0.22, 0.35))));
      float horizon = smoothstep(-0.35, 0.55, R.y);
      vec3 env = mix(vec3(0.025, 0.018, 0.010), vec3(0.38, 0.28, 0.14), horizon * 0.65);
      env += vec3(1.30, 1.18, 0.92) * (strip1 * 1.1 + strip2 * 0.52) * mix(1.0, 0.28, roughness);
      if (isLight > 0.5) env = mix(env, vec3(0.76, 0.62, 0.36), 0.22);
      return env;
    }

    vec3 evalGGXLight(vec3 N, vec3 V, vec3 L, vec3 radiance, vec3 F0, float roughness) {
      vec3 H = normalize(V + L);
      float NdotL = max(dot(N, L), 0.0);
      float NdotV = max(dot(N, V), 0.0);
      if (NdotL <= 0.0) return vec3(0.0);
      return ((DistributionGGX(N, H, roughness) * GeometrySmith(N, V, L, roughness) *
               FresnelSchlick(max(dot(H, V), 0.0), F0)) / max(4.0 * NdotV * NdotL, 0.001)) * radiance * NdotL;
    }

    void main() {
      vec2 uv = (v_uv - 0.5) * 2.0;
      float aspect = u_res.x / max(1.0, u_res.y);
      uv.x *= aspect;

      vec3 bgDark  = vec3(0.067, 0.071, 0.075);
      vec3 bgLight = vec3(0.973, 0.961, 0.933);
      vec3 bg = mix(bgDark, bgLight, u_light_mode);

      if (u_core_radius < 0.0008) {
        gl_FragColor = vec4(bg, 1.0);
        return;
      }

      vec3 ro = vec3(0.0, 0.0, 4.9);
      vec3 rd = normalize(vec3(uv, -1.75));

      float boundR = max(u_core_radius * 2.65, u_graph_t > 0.01 ? 1.70 : u_core_radius * 2.65);
      vec3 oc = ro - u_core_pos;
      float b = dot(oc, rd);
      float c = dot(oc, oc) - boundR * boundR;
      float disc = b * b - c;
      if (disc < 0.0) {
        gl_FragColor = vec4(bg, 1.0);
        return;
      }

      float tRay = max(0.0, -b - sqrt(disc));
      float tMax = -b + sqrt(disc);
      bool hit = false;

      for (int i = 0; i < 72; i++) {
        vec3 pos = ro + rd * tRay;
        float dist = mapSDF(pos);
        if (dist < 0.0020) {
          hit = true;
          break;
        }
        tRay += dist * 0.58;
        if (tRay > tMax) break;
      }

      if (!hit) {
        gl_FragColor = vec4(bg, 1.0);
        return;
      }

      vec3 pos = ro + rd * tRay;
      vec3 N = calcNormal(pos);
      vec3 V = -rd;
      vec3 R = reflect(-V, N);

      float ao = calcAO(pos, N);
      float cavity = smoothstep(0.64, 0.16, ao);
      float roughness = clamp(mix(0.10, 0.42, cavity), 0.08, 0.46);

      vec3 goldF0 = mix(vec3(1.0, 0.87, 0.58), vec3(0.24, 0.16, 0.08), cavity * 0.76);

      vec3 L1 = normalize(vec3(-0.7 + sin(u_time * 0.14) * 0.45, 0.95, 1.15));
      vec3 L2 = normalize(vec3((u_mouse.x - 0.5) * 3.0, (u_mouse.y - 0.5) * 2.2, 1.35));
      vec3 L3 = normalize(vec3(0.95, -0.45, -0.55));

      vec3 direct = evalGGXLight(N, V, L1, vec3(3.7, 3.25, 2.5), goldF0, roughness);
      direct     += evalGGXLight(N, V, L2, vec3(1.3, 1.15, 0.95), goldF0, roughness);
      direct     += evalGGXLight(N, V, L3, vec3(1.85, 1.65, 1.35), goldF0, roughness * 0.85);

      vec3 envF = FresnelSchlick(max(dot(N, V), 0.0), goldF0);
      vec3 ibl = studioIBL(R, roughness, u_light_mode) * envF * (0.46 + 0.54 * ao);

      vec3 col = vec3(0.022, 0.015, 0.008) * ao + direct + ibl;
      col = (col * (2.51 * col + 0.03)) / (col * (2.43 * col + 0.59) + 0.14);
      col = pow(clamp(col, 0.0, 1.0), vec3(1.0 / 2.2));

      // Ultra-smooth optical materialization so tiny nascent nugget never pops in abruptly
      float birthAlpha = smoothstep(0.002, 0.16, u_core_radius);
      col = mix(bg, col, birthAlpha);

      gl_FragColor = vec4(col, 1.0);
    }
  `;

  /* ---- PASS 2: 360 Real 3D Gold Particles (Chaotic Drift -> Chain-Reaction Gravity Spiral) ---- */
  const PART_VERT = `
    attribute vec3 a_pos;
    attribute float a_size;
    attribute float a_alpha;

    uniform vec2 u_res;
    uniform vec3 u_core_pos;
    uniform float u_core_radius;

    varying float v_alpha;
    varying float v_hot;

    void main() {
      float aspect = u_res.x / max(1.0, u_res.y);
      float camZ = 4.9;
      float fov  = 1.75;

      float depth = max(0.5, camZ - a_pos.z);
      vec2 ndc = (a_pos.xy / depth) * fov;
      ndc.x /= aspect;

      vec3 toPart = a_pos - u_core_pos;
      float dist3D = length(toPart);
      float occ = 1.0;
      if (u_core_radius > 0.012 && a_pos.z < u_core_pos.z) {
        vec3 ro = vec3(0.0, 0.0, camZ);
        vec3 rd = normalize(a_pos - ro);
        vec3 oc = ro - u_core_pos;
        float b = dot(oc, rd);
        float c = dot(oc, oc) - (u_core_radius * 0.94) * (u_core_radius * 0.94);
        if (b * b - c > 0.0) occ = 0.0;
      }

      v_hot = smoothstep(u_core_radius + 0.45, u_core_radius, dist3D);
      v_alpha = a_alpha * occ;

      gl_Position = vec4(ndc, 0.0, 1.0);
      gl_PointSize = max(1.5, a_size * (fov * u_res.y * 0.0085) / depth);
    }
  `;

  const PART_FRAG = `
    precision highp float;
    uniform float u_light_mode;
    varying float v_alpha;
    varying float v_hot;

    void main() {
      if (v_alpha <= 0.01) discard;
      vec2 pc = gl_PointCoord * 2.0 - 1.0;
      float r2 = dot(pc, pc);
      if (r2 > 1.0) discard;

      float z = sqrt(max(0.0, 1.0 - r2));
      vec3 n = normalize(vec3(pc.x, -pc.y, z));
      float spec = pow(max(dot(n, normalize(vec3(-0.5, 0.7, 0.8))), 0.0), 10.0);
      float edge = smoothstep(1.0, 0.52, sqrt(r2));

      vec3 darkGold   = u_light_mode < 0.5 ? vec3(0.58, 0.43, 0.20) : vec3(0.45, 0.33, 0.12);
      vec3 brightGold = u_light_mode < 0.5 ? vec3(1.0, 0.93, 0.76) : vec3(0.86, 0.72, 0.42);
      vec3 col = mix(darkGold, brightGold, clamp(spec * 0.9 + v_hot * 0.55 + 0.25, 0.0, 1.0));

      gl_FragColor = vec4(col, v_alpha * edge);
    }
  `;

  function compileShader(gl, type, src) {
    const sh = gl.createShader(type);
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
      gl.deleteShader(sh);
      return null;
    }
    return sh;
  }

  function linkProgram(gl, vsSrc, fsSrc) {
    const vs = compileShader(gl, gl.VERTEX_SHADER, vsSrc);
    const fs = compileShader(gl, gl.FRAGMENT_SHADER, fsSrc);
    if (!vs || !fs) return null;
    const prog = gl.createProgram();
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return null;
    return prog;
  }

  function smoothstep(e0, e1, x) {
    const t = Math.max(0, Math.min(1, (x - e0) / Math.max(0.0001, e1 - e0)));
    return t * t * (3 - 2 * t);
  }

  class LiquidGoldGL {
    constructor(canvas) {
      this.canvas = canvas;
      this.gl = canvas.getContext("webgl", { alpha: false, antialias: false, powerPreference: "low-power" });
      this.running = false;
      this.rafId = null;
      this.startTime = performance.now();
      this.mouseX = 0.5;
      this.mouseY = 0.5;
      this.targetMouseX = 0.5;
      this.targetMouseY = 0.5;
      this.scrollNorm = 0;
      this.targetScrollNorm = 0;

      // Ring buffer of 12 simultaneous droplet impact/ejection ripples (never overwrites fresh waves!)
      this.MAX_IMPACTS = 12;
      this.impacts = [];
      for (let i = 0; i < this.MAX_IMPACTS; i++) {
        this.impacts.push({ dx: 1, dy: 0, dz: 0, time: -10, sign: 1 });
      }
      this.impUniformArray = new Float32Array(this.MAX_IMPACTS * 4);

      if (!this.gl) return;
      const gl = this.gl;

      this.coreProg = linkProgram(gl, CORE_VERT, CORE_FRAG);
      this.partProg = linkProgram(gl, PART_VERT, PART_FRAG);
      if (!this.coreProg || !this.partProg) {
        this.gl = null;
        return;
      }

      this.quadBuf = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, this.quadBuf);
      gl.bufferData(
        gl.ARRAY_BUFFER,
        new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]),
        gl.STATIC_DRAW
      );

      // Initialize 360 particles with FREE CHAOTIC 3D home positions across the screen!
      // Chain-reaction order is strictly sorted by distance from the lower-left core (-3.20, -1.48):
      // closest particles wake up & collide FIRST, then the gravity wave expands outward!
      const anchorX = -3.20;
      const anchorY = -1.48;
      const anchorZ = -0.15;
      const rawParts = [];
      for (let i = 0; i < PARTICLE_COUNT; i++) {
        // Chaotic distribution across full 3D viewport
        const cx = (Math.random() - 0.5) * 8.6;
        const cy = (Math.random() - 0.5) * 5.0;
        const cz = (Math.random() - 0.5) * 2.2;
        const dx = cx - anchorX;
        const dy = cy - anchorY;
        const dz = cz - anchorZ;
        const dist = Math.hypot(dx, dy, dz);
        rawParts.push({
          cx: cx,
          cy: cy,
          cz: cz,
          // Chaotic Lissajous drift frequencies (zero spiral at s=0!)
          fx: 0.14 + Math.random() * 0.22,
          fy: 0.13 + Math.random() * 0.21,
          fz: 0.11 + Math.random() * 0.18,
          px: Math.random() * Math.PI * 2,
          py: Math.random() * Math.PI * 2,
          pz: Math.random() * Math.PI * 2,
          amp: 0.28 + Math.random() * 0.38,
          dist0: Math.max(0.25, dist),
          angle0: Math.atan2(dz, dx),
          tiltY: dy / Math.max(0.25, dist),
          spinRate: 0.45 + Math.random() * 0.75,
          size: 0.9 + Math.random() * 1.9,
          absorbed: false,
          ejectTime: -10,
        });
      }

      // Sort by distance from core so the chain reaction radiates strictly outward from the core!
      rawParts.sort((a, b) => a.dist0 - b.dist0);
      for (let i = 0; i < PARTICLE_COUNT; i++) {
        const pt = rawParts[i];
        const rank = i / (PARTICLE_COUNT - 1);
        // Closest particles wake up at s=0.01 and arrive gently at s=0.06; farthest arrive by s=0.48
        pt.wakeS = 0.01 + Math.pow(rank, 0.85) * 0.24;
        pt.arriveS = pt.wakeS + 0.05 + rank * 0.18;
      }
      this.particles = rawParts;

      this.partData = new Float32Array(PARTICLE_COUNT * 5);
      this.partBuf = gl.createBuffer();

      this.cU = {
        res: gl.getUniformLocation(this.coreProg, "u_res"),
        time: gl.getUniformLocation(this.coreProg, "u_time"),
        mouse: gl.getUniformLocation(this.coreProg, "u_mouse"),
        scroll: gl.getUniformLocation(this.coreProg, "u_scroll"),
        light: gl.getUniformLocation(this.coreProg, "u_light_mode"),
        corePos: gl.getUniformLocation(this.coreProg, "u_core_pos"),
        coreRadius: gl.getUniformLocation(this.coreProg, "u_core_radius"),
        graphT: gl.getUniformLocation(this.coreProg, "u_graph_t"),
        imp: gl.getUniformLocation(this.coreProg, "u_imp[0]") || gl.getUniformLocation(this.coreProg, "u_imp"),
      };
      this.pU = {
        res: gl.getUniformLocation(this.partProg, "u_res"),
        corePos: gl.getUniformLocation(this.partProg, "u_core_pos"),
        coreRadius: gl.getUniformLocation(this.partProg, "u_core_radius"),
        light: gl.getUniformLocation(this.partProg, "u_light_mode"),
      };

      this.cPosLoc = gl.getAttribLocation(this.coreProg, "a_pos");
      this.pPosLoc = gl.getAttribLocation(this.partProg, "a_pos");
      this.pSizeLoc = gl.getAttribLocation(this.partProg, "a_size");
      this.pAlphaLoc = gl.getAttribLocation(this.partProg, "a_alpha");

      window.addEventListener("resize", () => this.resize());
      window.addEventListener("mousemove", (e) => {
        this.targetMouseX = e.clientX / Math.max(1, window.innerWidth);
        this.targetMouseY = 1.0 - e.clientY / Math.max(1, window.innerHeight);
      });
      window.addEventListener(
        "scroll",
        () => {
          const maxScroll = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);
          this.targetScrollNorm = Math.max(0, Math.min(1, (window.scrollY || 0) / maxScroll));
        },
        { passive: true }
      );
      this.resize();
    }

    resize() {
      if (!this.gl) return;
      const scale = Math.min(window.devicePixelRatio || 1, 2.0);
      const w = Math.max(320, Math.floor((window.innerWidth || 1280) * scale));
      const h = Math.max(240, Math.floor((window.innerHeight || 720) * scale));
      this.canvas.width = w;
      this.canvas.height = h;
      this.gl.viewport(0, 0, w, h);
    }

    start() {
      if (!this.gl || this.running) return;
      this.running = true;
      const loop = (now) => {
        if (!this.running) return;
        this.render(now);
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

    spawnImpact(dx, dy, dz, t, isEjection) {
      // Pick the oldest slot so active young ripples are NEVER prematurely erased during fast scroll
      let bestIdx = 0;
      let maxAge = -1;
      for (let i = 0; i < this.MAX_IMPACTS; i++) {
        const age = t - this.impacts[i].time;
        if (age > maxAge) {
          maxAge = age;
          bestIdx = i;
        }
      }
      if (maxAge < 0.18) return false;
      // Keep ripples & Worthington cones visible on front/silhouette hemisphere (avoid wasting on hidden back)
      let vx = dx;
      let vy = dy;
      let vz = dz < -0.25 ? -dz * 0.65 : dz;
      const len = Math.hypot(vx, vy, vz) || 1.0;
      const slot = this.impacts[bestIdx];
      slot.dx = vx / len;
      slot.dy = vy / len;
      slot.dz = vz / len;
      slot.time = t;
      slot.sign = isEjection ? -1 : 1;
      return true;
    }

    render(now) {
      const gl = this.gl;
      if (!gl) return;
      this.mouseX += (this.targetMouseX - this.mouseX) * 0.05;
      this.mouseY += (this.targetMouseY - this.mouseY) * 0.05;
      // Smooth cinema damping gives buttery high-frame-rate growth even on coarse mouse-wheel ticks!
      this.scrollNorm += (this.targetScrollNorm - this.scrollNorm) * 0.045;

      const s = this.scrollNorm;
      const t = (now - this.startTime) * 0.001;
      const isLight = document.documentElement.getAttribute("data-theme") === "light" ? 1.0 : 0.0;

      const closeT = smoothstep(0.45, 0.75, s);
      const graphT = smoothstep(0.52, 0.88, s);
      const coreX = -3.20 * (1.0 - closeT);
      const coreY = -1.48 * (1.0 - closeT);
      const coreZ = -0.15 - 0.10 * closeT;

      // Continuous C1-smooth atomic -> molecule -> nugget growth (zero sudden pop-in!)
      let massSum = 0.0;
      for (let i = 0; i < PARTICLE_COUNT; i++) {
        const pt = this.particles[i];
        massSum += smoothstep(pt.arriveS - 0.024, pt.arriveS + 0.016, s);
      }
      const massFraction = massSum / PARTICLE_COUNT;
      // Truly smooth monotonic power curve (no explosive cbrt jump at massFraction=0!)
      const coreRadius = massFraction > 0.0001 ? Math.pow(massFraction, 0.72) * 0.85 : 0.0;

      const data = this.partData;
      let activeCount = 0;
      let frameSpawns = 0;
      for (let i = 0; i < PARTICLE_COUNT; i++) {
        const pt = this.particles[i];

        // 1. Free chaotic 3D floating position (active at Hero & before the gravity wave reaches this particle!)
        const freeX = pt.cx + Math.sin(t * pt.fx + pt.px) * pt.amp;
        const freeY = pt.cy + Math.cos(t * pt.fy + pt.py) * pt.amp;
        const freeZ = pt.cz + Math.sin(t * pt.fz + pt.pz) * pt.amp * 0.7;

        // Detect BOTH inward impact (scroll down) AND outward ejection (scroll up) to trigger molten ripples!
        const isNowAbsorbed = s >= pt.arriveS;
        const thetaSurf = pt.angle0 + t * 0.25 * pt.spinRate + 5.6 + pt.spinRate * 2.2;
        if (isNowAbsorbed) {
          if (!pt.absorbed && coreRadius > 0.025 && frameSpawns < 2) {
            const hx = Math.cos(thetaSurf);
            const hz = Math.sin(thetaSurf) * 0.88;
            const hy = Math.sin(thetaSurf) * 0.40 + pt.tiltY * 0.15;
            if (this.spawnImpact(hx, hy, hz, t, false)) frameSpawns += 1;
          }
          pt.absorbed = true;
          continue;
        } else {
          if (pt.absorbed && coreRadius > 0.025) {
            pt.ejectTime = t;
            if (frameSpawns < 2) {
              // Reverse-scroll droplet ejection: spawn prominent outward Worthington splash-cone + recoil ripple!
              const ex = Math.cos(thetaSurf);
              const ez = Math.sin(thetaSurf) * 0.88;
              const ey = Math.sin(thetaSurf) * 0.40 + pt.tiltY * 0.15;
              if (this.spawnImpact(ex, ey, ez, t, true)) frameSpawns += 1;
            }
          }
          pt.absorbed = false;
        }

        // 2. Chain-reaction gravity capture & reverse ejection right off the molten Worthington cone tip!
        let wx = freeX;
        let wy = freeY;
        let wz = freeZ;
        let impactFade = 1.0;
        let ejectBoost = 0.0;

        if (s > pt.wakeS) {
          const prog = smoothstep(pt.wakeS, pt.arriveS, s);
          const captureBlend = smoothstep(0.0, 0.24, prog);

          const ejectAge = t - pt.ejectTime;
          if (ejectAge >= 0.0 && ejectAge < 0.42) {
            // Freshly ejected droplet launches visibly right off the tip of the Worthington splash-cone!
            ejectBoost = Math.sin((ejectAge / 0.42) * Math.PI) * coreRadius * 0.62;
          }

          const curR = pt.dist0 * Math.pow(1.0 - prog, 1.32) + coreRadius * 1.06 * prog + ejectBoost;
          const theta = pt.angle0 + t * 0.25 * pt.spinRate + prog * (5.6 + pt.spinRate * 2.2);

          const spX = coreX + Math.cos(theta) * curR;
          const spZ = coreZ + Math.sin(theta) * curR * 0.88;
          const spY = coreY + Math.sin(theta) * curR * 0.40 + pt.tiltY * curR * (1.0 - prog * 0.85);

          wx = freeX + (spX - freeX) * captureBlend;
          wy = freeY + (spY - freeY) * captureBlend;
          wz = freeZ + (spZ - freeZ) * captureBlend;
          // Keep ejecting droplets 100% visible right at the molten skin!
          impactFade = ejectBoost > 0.001 ? 1.0 : 1.0 - smoothstep(0.992, 1.0, prog);
        }

        const heroCalm = s < 0.14 ? Math.min(1.0, Math.hypot(wx * 0.42, wy * 0.72)) : 1.0;
        const ejectSizeMult = ejectBoost > 0.001 ? 1.0 + 1.15 * (ejectBoost / Math.max(0.05, coreRadius * 0.62)) : 1.0;
        const base = activeCount * 5;
        data[base] = wx;
        data[base + 1] = wy;
        data[base + 2] = wz;
        data[base + 3] = pt.size * ejectSizeMult;
        data[base + 4] = impactFade * (0.28 + 0.72 * heroCalm);
        activeCount += 1;
      }

      // ---- PASS 1: Render 3D Raymarching Core with Localized Impact Ripples ----
      gl.disable(gl.BLEND);
      gl.useProgram(this.coreProg);
      gl.bindBuffer(gl.ARRAY_BUFFER, this.quadBuf);
      gl.enableVertexAttribArray(this.cPosLoc);
      gl.vertexAttribPointer(this.cPosLoc, 2, gl.FLOAT, false, 0, 0);

      gl.uniform2f(this.cU.res, this.canvas.width, this.canvas.height);
      gl.uniform1f(this.cU.time, t);
      gl.uniform2f(this.cU.mouse, this.mouseX, this.mouseY);
      gl.uniform1f(this.cU.scroll, s);
      gl.uniform1f(this.cU.light, isLight);
      gl.uniform3f(this.cU.corePos, coreX, coreY, coreZ);
      gl.uniform1f(this.cU.coreRadius, coreRadius);
      gl.uniform1f(this.cU.graphT, graphT);

      const im = this.impacts;
      const arr = this.impUniformArray;
      for (let i = 0; i < this.MAX_IMPACTS; i++) {
        const age = t - im[i].time;
        arr[i * 4] = im[i].dx;
        arr[i * 4 + 1] = im[i].dy;
        arr[i * 4 + 2] = im[i].dz;
        arr[i * 4 + 3] = age > 2.2 ? 0.0 : age * im[i].sign;
      }
      gl.uniform4fv(this.cU.imp, arr);
      gl.drawArrays(gl.TRIANGLES, 0, 6);

      // ---- PASS 2: Render remaining unabsorbed 3D gold particles ----
      if (activeCount > 0) {
        gl.enable(gl.BLEND);
        gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
        gl.useProgram(this.partProg);
        gl.bindBuffer(gl.ARRAY_BUFFER, this.partBuf);
        gl.bufferData(gl.ARRAY_BUFFER, data.subarray(0, activeCount * 5), gl.DYNAMIC_DRAW);

        const stride = 5 * 4;
        gl.enableVertexAttribArray(this.pPosLoc);
        gl.vertexAttribPointer(this.pPosLoc, 3, gl.FLOAT, false, stride, 0);
        gl.enableVertexAttribArray(this.pSizeLoc);
        gl.vertexAttribPointer(this.pSizeLoc, 1, gl.FLOAT, false, stride, 3 * 4);
        gl.enableVertexAttribArray(this.pAlphaLoc);
        gl.vertexAttribPointer(this.pAlphaLoc, 1, gl.FLOAT, false, stride, 4 * 4);

        gl.uniform2f(this.pU.res, this.canvas.width, this.canvas.height);
        gl.uniform3f(this.pU.corePos, coreX, coreY, coreZ);
        gl.uniform1f(this.pU.coreRadius, coreRadius);
        gl.uniform1f(this.pU.light, isLight);
        gl.drawArrays(gl.POINTS, 0, activeCount);
      }
    }
  }

  window.LiquidGoldGL = LiquidGoldGL;
})();
