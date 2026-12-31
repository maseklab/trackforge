// Prepares web/vendor for the pages: Vue, SortableJS, the fonts and the compiled Tailwind CSS (as web/build-vendor.js of HB Cluster).
// Runs when the image is built; by hand: npm ci && npm run build
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');

const root = path.resolve(__dirname, '..');
const out = path.join(root, 'web', 'vendor');
const fonts = path.join(out, 'fonts');
fs.mkdirSync(fonts, { recursive: true });
const from = (...p) => path.join(root, 'node_modules', ...p);

fs.copyFileSync(from('vue', 'dist', 'vue.global.prod.js'), path.join(out, 'vue.js'));
fs.copyFileSync(from('sortablejs', 'Sortable.min.js'), path.join(out, 'sortable.js'));

const LATIN = 'U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD';
const LATIN_EXT = 'U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C0,U+2113,U+2C60-2C7F,U+A720-A7FF';
let css = '/* Inter and JetBrains Mono (SIL Open Font License 1.1, licences in fonts/). */\n';
for (const [family, pkg, file, licence] of [
  ['Inter', '@fontsource-variable/inter', 'inter', 'LICENSE-Inter.txt'],
  ['JetBrains Mono', '@fontsource-variable/jetbrains-mono', 'jetbrains-mono', 'LICENSE-JetBrainsMono.txt']]) {
  fs.copyFileSync(from(pkg, 'LICENSE'), path.join(fonts, licence));
  for (const [sub, range] of [['latin-ext', LATIN_EXT], ['latin', LATIN]]) {
    const name = `${file}-${sub}-wght-normal.woff2`;
    fs.copyFileSync(from(pkg, 'files', name), path.join(fonts, name));
    css += `@font-face { font-family: '${family}'; font-style: normal; font-weight: 100 900; font-display: swap; ` +
      `src: url('fonts/${name}') format('woff2'); unicode-range: ${range}; }\n`;
  }
}
fs.writeFileSync(path.join(out, 'fonts.css'), css);

fs.writeFileSync(path.join(out, 'in.css'), '@tailwind base;\n@tailwind utilities;\n');
execFileSync(process.execPath, [from('tailwindcss', 'lib', 'cli.js'), '-c', path.join(root, 'tailwind.config.js'),
  '-i', path.join(out, 'in.css'), '-o', path.join(out, 'tailwind.css'), '--minify'], { stdio: 'inherit', cwd: root });
fs.unlinkSync(path.join(out, 'in.css'));

for (const f of ['vue.js', 'sortable.js', 'tailwind.css', 'fonts.css', 'fonts/inter-latin-wght-normal.woff2', 'fonts/inter-latin-ext-wght-normal.woff2',
  'fonts/jetbrains-mono-latin-wght-normal.woff2', 'fonts/jetbrains-mono-latin-ext-wght-normal.woff2']) {
  if (fs.statSync(path.join(out, f)).size < 1000) throw new Error('file too small: ' + f);
}
console.log('web/vendor is ready');
