// Colours only by meaning: every one is a variable of the theme (web/themes/*.css). The colours of Tailwind itself are left out
// on purpose, so a page cannot use one that a theme would not change (t29 watches the rest).
const v = name => `rgb(var(--ui-${name}) / <alpha-value>)`;
const family = name => ({ DEFAULT: v(name), hi: v(name + '-hi'), line: v(name + '-line'), text: v(name + '-text'), tint: v(name + '-tint') });

module.exports = {
  content: ['./web/*.html', './web/*.js', './web/pages/*.js'],
  theme: {
    colors: {
      transparent: 'transparent', current: 'currentColor',
      bg: v('bg'), deep: v('deep'), card: v('card'), well: v('well'), raise: v('raise'), raise2: v('raise2'),
      line: v('line'), line2: v('line2'), line3: v('line3'),
      strong: v('strong'), ink: v('text'), soft: v('soft'), mute: v('mute'), faint: v('faint'), on: v('on-accent'), 'on-bright': v('on-bright'),
      accent: family('accent'), ok: family('ok'), warn: family('warn'), bad: family('bad'),
    },
    extend: { fontFamily: { sans: ['Inter', 'system-ui', 'Segoe UI', 'Roboto', 'sans-serif'], mono: ['JetBrains Mono', 'Consolas', 'monospace'] } },
  },
  plugins: [],
};
