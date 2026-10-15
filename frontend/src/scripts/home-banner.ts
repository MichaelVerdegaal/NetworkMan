import { mount } from "ascii.rest";
import { sized } from "./home-night";

const banner = document.querySelector<HTMLDivElement>("#home-night-banner")!;
const canvas = document.querySelector<HTMLCanvasElement>("#home-night")!;
let stopAnimation: (() => void) | undefined;
let previousCols = 0;
let previousRows = 0;

const resizeBanner = (): void => {
  const { width, height } = banner.getBoundingClientRect();
  if (width <= 0 || height <= 0) return;

  // Cap the grid on large monitors instead of increasing the work with every pixel.
  const dotSize = Math.max(3, width / 640, height / 300);
  const cols = Math.max(1, Math.round(width / dotSize));
  const rows = Math.max(1, Math.round(height / dotSize));
  if (cols === previousCols && rows === previousRows) return;

  stopAnimation?.();
  stopAnimation = mount(canvas, sized(cols, rows));
  previousCols = cols;
  previousRows = rows;
};

resizeBanner();
new ResizeObserver(resizeBanner).observe(banner);
