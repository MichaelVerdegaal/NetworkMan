/**
 * home at night: a house on the horizon, black against a blue haze, its
 * windows lit. Wifi rings rise from the attic, and packets run up thin arcs
 * into the sky, out to the internet, and come back down. Smaller houses
 * further off do the same, fainter, out of step.
 *
 * Any size works. meta.cols and meta.rows must match the cols and rows the
 * frame is drawn at, or every colour lands in the wrong cell: sized(cols, rows)
 * gives a piece with the two set together. The house stays in the middle and
 * grows with the height as far as the width allows; any height beyond that is
 * sky. More neighbours fit on a wider picture.
 *
 * Drawn as a halftone: every cell is a dot whose size is its brightness,
 * ordered-dithered, in the palette colour nearest its hue. Everything repeats
 * every fifteen seconds.
 */
import type { Frame, Meta } from "ascii.rest";

export const meta = {
  name: "home at night",
  category: "scenes",
  note: "a house at night sending wifi rings and packets up into the sky",
  cols: 400,
  rows: 120,
  cell: 1,
  fps: 15,
  ground: "#05060a",
  options: { cols: 400, rows: 120 },
  palette: [
    "#14161c", "#1d2029", "#282c38", "#363b4a", "#4a5063", "#636a80", "#828aa0", "#a3aabd", "#c6cbd8", "#e6e9f0",
    "#ffffff",
    "#3a2418", "#5c321a", "#86431b", "#b4561b", "#e06a1e", "#f38a35", "#f8a856", "#fbc781", "#ffe2b8",
    "#16213f", "#233463", "#364e8b", "#4a68b0", "#6a8ad0", "#93aee6", "#c3d3f4",
  ],
} satisfies Meta<{ cols: number; rows: number }>;

const LOOP = 15;
const TAU = Math.PI * 2;
const DOTS = " ·•●";
const COVER = [0, 0.3, 0.6, 1];
const BAYER = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5].map((v) => v / 16 - 0.47);

const WHITE = [0.85, 0.88, 0.95];
const WARM = [1, 0.62, 0.25];
const BLUE = [0.36, 0.5, 0.95];

const mulberry32 = (a: number) => () => {
  a = (a + 0x6d2b79f5) | 0;
  let t = Math.imul(a ^ (a >>> 15), 1 | a);
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
};

const clamp = (v: number) => (v < 0 ? 0 : v > 1 ? 1 : v);
const smooth = (a: number, b: number, v: number) => {
  const k = clamp((v - a) / (b - a));
  return k * k * (3 - 2 * k);
};
const hex = (s: string) => [1, 3, 5].map((i) => parseInt(s.slice(i, i + 2), 16) / 255);
const frac = (v: number) => v - Math.floor(v);

interface House {
  x: number;
  s: number; // size
  main: boolean; // the house in the middle
  phase: number; // where its rings and packets are in the loop
}

interface Arc {
  house: House;
  x0: number;
  y0: number;
  cx: number;
  cy: number;
  x1: number;
  y1: number;
  packets: { off: number; up: boolean; laps: number }[];
}

// The piece at another size, its meta and options set together.
export function sized(cols: number, rows: number) {
  return { meta: { ...meta, cols, rows, options: { cols, rows } }, default: homeNight };
}

export default function homeNight({ cols = meta.options.cols, rows = meta.options.rows }: { cols?: number; rows?: number } = {}): Frame {
  const W = Math.round(cols);
  const H = Math.round(rows);
  // The scene was drawn for 90 rows. It grows with the height, but no further
  // than the width allows, so a tall picture gets more sky, not a bigger house.
  const Z = Math.min(H / 90, W / 300);
  const HY = H - Math.round(14 * Z); // the horizon
  const RX = Math.floor(W / 2);
  const N = W * H;
  const P = meta.palette.map(hex);
  const out: string[] = new Array(N);
  const r = new Float32Array(N), g = new Float32Array(N), b = new Float32Array(N);
  const rnd = mulberry32(7);

  const lut = new Uint8Array(32768).fill(255);
  const nearest = (cr: number, cg: number, cb: number): number => {
    const k = (Math.min(31, (cr * 31.99) | 0) << 10) | (Math.min(31, (cg * 31.99) | 0) << 5) | Math.min(31, (cb * 31.99) | 0);
    if (lut[k] !== 255) return lut[k];
    let best = 0, bd = 1e9;
    for (let i = 0; i < P.length; i++) {
      const dr = P[i][0] - cr, dg = P[i][1] - cg, db = P[i][2] - cb;
      const dist = 0.3 * dr * dr + 0.5 * dg * dg + 0.2 * db * db;
      if (dist < bd) (bd = dist), (best = i);
    }
    return (lut[k] = best);
  };

  const glow = (R: Float32Array, G: Float32Array, B: Float32Array, x: number, y: number, rad: number, c: number[], k: number) => {
    const x0 = Math.max(0, Math.floor(x - rad * 2)), x1 = Math.min(W - 1, Math.ceil(x + rad * 2));
    const y0 = Math.max(0, Math.floor(y - rad * 2)), y1 = Math.min(H - 1, Math.ceil(y + rad * 2));
    for (let yy = y0; yy <= y1; yy++)
      for (let xx = x0; xx <= x1; xx++) {
        const d2 = ((xx + 0.5 - x) ** 2 + (yy + 0.5 - y) ** 2) / (rad * rad);
        if (d2 > 4) continue;
        const v = Math.exp(-d2 * 1.6) * k, i = yy * W + xx;
        R[i] += c[0] * v, (G[i] += c[1] * v), (B[i] += c[2] * v);
      }
  };

  // The houses: one in the middle, and neighbours either side as far as they fit,
  // each pair further off, so smaller and dimmer.
  const houses: House[] = [{ x: RX + 0.5, s: 1.25 * Z, main: true, phase: 0 }];
  for (let i = 0, dx = 72 * Z; i < 2; i++) {
    const s = (0.6 - i * 0.16) * Z;
    if (RX + dx + 22 * s > W - 4) break;
    houses.push({ x: RX + 0.5 - dx, s, main: false, phase: rnd() }, { x: RX + 0.5 + dx, s, main: false, phase: rnd() });
    dx += 46 * Z + 40 * s;
  }

  // A house's shape: walls and a gabled roof, in cells relative to its foot.
  const wallW = 16, wallH = 18, eave = 20, roofH = 16;
  const inside = (h: House, x: number, y: number) => {
    const dx = Math.abs(x - h.x) / h.s, dy = (HY - y) / h.s; // height above the ground
    if (dy < 0) return false;
    if (dy <= wallH) return dx <= wallW;
    return dx <= eave && dy <= wallH + roofH * (1 - dx / eave) && dy >= wallH - 0.5;
  };
  const attic = (h: House): [number, number] => [h.x, HY - (wallH + roofH * 0.38) * h.s];

  // --- what never moves: sky, ground, the houses and their light -----------
  const sr = new Float32Array(N), sg = new Float32Array(N), sb = new Float32Array(N);
  const floors = new Float32Array(N);
  const house = new Uint8Array(N); // 1 inside a house: no rings, no stars there
  for (let y = 0; y < H; y++)
    for (let x = 0; x < W; x++) {
      const k = y * W + x;
      if (y < HY) {
        // the sky lightens towards the horizon, a blue band low down
        const low = smooth(HY - 40 * Z, HY, y);
        sr[k] = 0.025 + 0.04 * low, (sg[k] = 0.03 + 0.06 * low), (sb[k] = 0.05 + 0.13 * low);
        floors[k] = 0.05 + 0.05 * rnd() * low;
      } else {
        // the ground: dark, a faint lighter line at the horizon
        const edge = Math.exp(-((y - HY) ** 2) / 1.5);
        sr[k] = 0.02 + 0.2 * edge, (sg[k] = 0.025 + 0.22 * edge), (sb[k] = 0.04 + 0.3 * edge);
        floors[k] = 0.04;
      }
    }
  // the blue haze behind the middle house, as if its wifi lit the sky
  glow(sr, sg, sb, RX, HY - 14 * Z, 46 * Z, BLUE, 0.16);

  for (const h of houses) {
    const dim = h.main ? 1 : 0.3 + (0.6 * h.s) / Z;
    const x0 = Math.floor(h.x - eave * h.s - 2), x1 = Math.ceil(h.x + eave * h.s + 2);
    const y0 = Math.floor(HY - (wallH + roofH) * h.s - 2);
    for (let y = Math.max(0, y0); y < HY; y++)
      for (let x = Math.max(0, x0); x <= Math.min(W - 1, x1); x++) {
        const k = y * W + x;
        if (inside(h, x + 0.5, y + 0.5)) {
          house[k] = 1;
          sr[k] = 0.012, (sg[k] = 0.014), (sb[k] = 0.02), (floors[k] = 0);
        } else if (
          inside(h, x + 1.5, y + 0.5) || inside(h, x - 0.5, y + 0.5) || inside(h, x + 0.5, y + 1.5)
        ) {
          // a thin rim of sky light round the outline
          sr[k] += 0.18 * dim, (sg[k] += 0.22 * dim), (sb[k] += 0.34 * dim);
        }
      }
    // windows: two lit, a door half lit; light spills onto the ground in front
    const win = (wx: number, wy: number, ww: number, wh: number, k: number) => {
      for (let y = Math.round(HY - wy * h.s); y < Math.round(HY - (wy - wh) * h.s); y++)
        for (let x = Math.round(h.x + (wx - ww / 2) * h.s); x < Math.round(h.x + (wx + ww / 2) * h.s); x++) {
          if (x < 0 || x >= W) continue;
          const i = y * W + x;
          sr[i] = WARM[0] * k, (sg[i] = WARM[1] * k), (sb[i] = WARM[2] * k), (floors[i] = 0.2);
        }
      glow(sr, sg, sb, h.x + wx * h.s, HY - (wy - wh / 2) * h.s, 4 * h.s, WARM, 0.12 * k);
    };
    win(-8, 13, 6, 5, 0.9 * dim);
    win(8, 13, 6, 5, 0.75 * dim);
    win(0, 7, 4, 7, 0.35 * dim);
    glow(sr, sg, sb, h.x, HY + 3, 10 * h.s, WARM, 0.12 * dim);
  }

  // The uplinks: thin arcs from each attic up and out of the top of the picture.
  const arcs: Arc[] = [];
  for (const h of houses) {
    const [ax, ay] = attic(h);
    const spreads = h.main ? [-70, -22, 26, 74] : [h.x < RX ? -30 : 30];
    for (const sp of spreads) {
      const x1 = ax + sp * (h.main ? Math.max(Z, Math.min(1.6, W / 320)) : Z);
      arcs.push({
        house: h,
        x0: ax,
        y0: ay - 2 * h.s,
        cx: ax + (x1 - ax) * 0.1,
        cy: ay * 0.25, // bending a quarter of the way below the top, whatever the height
        x1,
        y1: -2,
        packets: Array.from({ length: h.main ? 3 : 1 }, (_, i) => ({ off: i / 3 + rnd() * 0.2, up: rnd() > 0.35, laps: h.main ? 2 : 1 })),
      });
    }
  }
  const arcAt = (a: Arc, s: number): [number, number] => {
    const u = 1 - s;
    return [u * u * a.x0 + 2 * u * s * a.cx + s * s * a.x1, u * u * a.y0 + 2 * u * s * a.cy + s * s * a.y1];
  };
  for (const a of arcs) {
    const k0 = a.house.main ? 0.22 : 0.1;
    for (let s = 0; s <= 1; s += 0.004) {
      const [x, y] = arcAt(a, s);
      const xi = Math.floor(x), yi = Math.floor(y);
      if (xi < 0 || yi < 0 || xi >= W || yi >= HY) continue;
      const i = yi * W + xi, v = k0 * (1 - 0.6 * s) * 0.25;
      sr[i] += v * WHITE[0], (sg[i] += v * WHITE[1]), (sb[i] += v * WHITE[2]);
    }
  }

  const stars = Array.from({ length: Math.round(W * HY * 0.0055) }, () => ({
    x: Math.floor(rnd() * W),
    y: Math.floor(rnd() * (HY - 12)),
    k: 0.2 + rnd() * 0.6,
    phase: rnd() * TAU,
    rate: 1 + Math.floor(rnd() * 3),
  })).filter((s) => !house[s.y * W + s.x]);

  // each cell's distance from each house's attic, on a flattened ellipse
  const rings = houses.map((h) => {
    const [ax, ay] = attic(h);
    const e = new Float32Array(N), up = new Float32Array(N);
    for (let y = 0; y < HY; y++)
      for (let x = 0; x < W; x++) {
        const k = y * W + x, dx = x + 0.5 - ax, dy = (y + 0.5 - ay) / 0.7;
        e[k] = Math.hypot(dx, dy);
        up[k] = house[k] ? 0 : smooth(0.35, -0.5, dy / Math.max(e[k], 1e-3)) * smooth(HY, HY - 6, y);
      }
    return { h, e, up, reach: h.main ? Math.max(90 * Z, W * 0.38, (0.85 * ay) / 0.7) : 40 * h.s, k: h.main ? 1 : (0.45 * h.s) / Z };
  });

  return (t, { color } = {}) => {
    r.set(sr), g.set(sg), b.set(sb);
    const phase = t / LOOP;

    for (const s of stars) {
      const tw = 0.55 + 0.45 * Math.sin(TAU * s.rate * phase + s.phase);
      const k = s.y * W + s.x, v = s.k * tw;
      r[k] += v * 0.75, (g[k] += v * 0.8), (b[k] += v * 0.95);
    }

    // wifi: three rings from each attic, each fading as it grows
    for (const ring of rings) {
      const rads: number[] = [], fades: number[] = [];
      for (let i = 0; i < 3; i++) {
        const p = frac(phase * 3 + i / 3 + ring.h.phase);
        rads.push(4 * ring.h.s + p * ring.reach), fades.push((1 - p) ** 1.5 * smooth(0, 0.06, p) * ring.k);
      }
      const lim = ring.reach + 8;
      const [ax, ay] = attic(ring.h);
      for (let y = Math.max(0, Math.floor(ay - lim * 0.7)); y < HY; y++)
        for (let x = Math.max(0, Math.floor(ax - lim)); x < Math.min(W, Math.ceil(ax + lim)); x++) {
          const k = y * W + x;
          if (ring.up[k] <= 0) continue;
          let v = 0;
          for (let i = 0; i < 3; i++) {
            const dd = (ring.e[k] - rads[i]) / (0.9 + rads[i] * 0.012);
            if (dd > -3 && dd < 3) v += Math.exp(-dd * dd) * fades[i];
          }
          v *= ring.up[k];
          r[k] += v * BLUE[0], (g[k] += v * BLUE[1]), (b[k] += v * BLUE[2]);
        }
    }

    // packets: warm going up, white coming down, with a short tail
    for (const a of arcs) {
      for (const pk of a.packets) {
        const s0 = frac(phase * pk.laps + pk.off + a.house.phase);
        const s = pk.up ? s0 : 1 - s0;
        const c = pk.up ? WARM : WHITE;
        const k0 = a.house.main ? 1 : 0.5;
        for (let j = 0; j < 7; j++) {
          const st = pk.up ? s - j * 0.01 : s + j * 0.01;
          if (st < 0 || st > 1) continue;
          const [x, y] = arcAt(a, st);
          if (y >= HY) continue;
          glow(r, g, b, x, y, (j ? 0.7 : 1.2) * (0.6 + 0.4 * a.house.s), c, (j ? 0.45 : 1.3) * (1 - j / 7) * k0);
        }
      }
    }

    // the attic light: the router, blinking with the traffic
    for (const h of houses) {
      const [ax, ay] = attic(h);
      const on = Math.sin(TAU * (phase * 12 + h.phase)) > -0.3 ? 1 : 0.2;
      glow(r, g, b, ax, ay, 1.3 * h.s + 0.4, BLUE, 1.2 * on * (h.main ? 1 : 0.6));
    }

    for (let k = 0; k < N; k++) {
      const x = k % W, y = (k / W) | 0;
      const cr = r[k], cg = g[k], cb = b[k];
      const peak = Math.max(cr, cg, cb, 1e-4);
      const floor = floors[k];
      const level = clamp(floor + (1 - floor) * Math.pow(Math.min(1, peak), 0.85) * 0.95);
      const step = Math.max(0, Math.min(3, Math.round(level * 3 + BAYER[(y & 3) * 4 + (x & 3)])));
      out[k] = DOTS[step];
      if (color) {
        const want = step ? Math.min(1, (level + 0.06) / COVER[step]) : 0;
        const ink = Math.min(1, 0.3 + peak * 2.5);
        const sc = ((0.3 + 0.7 * want) / peak) * ink;
        color[k] = nearest(clamp(cr * sc), clamp(cg * sc), clamp(cb * sc));
      }
    }
    const lines: string[] = [];
    for (let row = 0; row < H; row++) lines.push(out.slice(row * W, (row + 1) * W).join(""));
    return lines.join("\n");
  };
}
