// @ts-check
import { defineConfig, fontProviders } from "astro/config";
import node from '@astrojs/node';

export default defineConfig({
  adapter: node({
    mode: 'standalone',
  }),
   fonts: [{
    provider: fontProviders.fontsource(),
    name: "Iosevka Charon Mono",
    cssVariable: "--font-iosevka-charon-mono",
  }],
});
