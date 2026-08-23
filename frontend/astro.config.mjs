// @ts-check
import { defineConfig, fontProviders } from "astro/config";
import node from '@astrojs/node';

export default defineConfig({
  adapter: node({
    mode: 'standalone',
  }),
  fonts: [{
    provider: fontProviders.local(),
    name: "Paper Mono",
    cssVariable: "--font-paper-mono",
    fallbacks: ["monospace"],
    options: {
      variants: [{
        src: ["./src/assets/fonts/PaperMono-wght.woff2"],
        weight: "100 800",
        style: "normal",
      }],
    },
  }],
});
