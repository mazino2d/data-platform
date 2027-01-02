// Evidence pins vite 5 and an old SvelteKit, both with known vulnerabilities.
// package.json overrides them with vite 6 and the latest SvelteKit 2, which
// need three small changes to keep building on Svelte 4. Runs before
// `evidence build` and can be repeated; fails if a dependency no longer has the
// expected code, so an update cannot silently skip a patch.
import { readFileSync, writeFileSync } from 'node:fs';

const patch = (file, from, to) => {
  const path = `node_modules/${file}`;
  const text = readFileSync(path, 'utf8');
  if (text.includes(to)) return;
  if (text.split(from).length !== 2) throw new Error(`cannot patch ${path}: review scripts/patch-deps.mjs`);
  writeFileSync(path, text.replace(from, () => to));
  console.log(`patched ${path}`);
};

// vite 6 no longer adds its default conditions to the ones a plugin sets, and
// server builds have their own list. @sveltejs/vite-plugin-svelte 3 sets only
// "svelte", so spell out both lists (vite's defaults plus "svelte").
const template = '@evidence-dev/evidence/template/vite.config.js';
patch(
  template,
  'optimizeDeps: {\n',
  "resolve: { conditions: ['svelte', 'module', 'browser', 'development|production'] },\n        optimizeDeps: {\n"
);
patch(
  template,
  'ssr: {\n',
  "ssr: {\n            resolve: { conditions: ['svelte', 'module', 'node', 'development|production'] },\n"
);

// SvelteKit detects Svelte 4 by matching the source of an empty function as
// `() {}`. The build reformats that function, so allow any whitespace.
patch(
  '@sveltejs/kit/src/runtime/client/state.svelte.js',
  String.raw`/function \w+\(\) \{\}/`,
  String.raw`/function \w*\(\)\s*\{\s*\}/`
);
