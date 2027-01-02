// What all pages share: state from the server, texts, numbers and the small building blocks. One page = one file in pages/.
(() => {
  const TF = window.TF = window.TF || {};
  const { reactive } = Vue;

  // --- state ------------------------------------------------------------------------------------------
  const S = TF.S = reactive({
    loaded: false, offline: false, tab: 'dubs', sub: '', lang: document.documentElement.lang || 'en',
    version: '', build: '', settings: {}, library: { states: {}, saving: 0, kinds: {} }, dubs: {}, jobs: {}, check: {}, tools: {}, storage: { folders: [] }, security: {},
    session: false, desktop: null, container: null, revs: {}, frozen: 0, toasts: [], help: {}, advPeek: false, arm: '', film: 0, job: 0, words: 0, wizard: false, flash: 0, narrow: false,
  });

  // --- texts ------------------------------------------------------------------------------------------
  TF.t = (key, ...a) => {
    const d = window.TF_I18N;
    let s = (d[S.lang] || {})[key];
    if (s === undefined) s = d.en[key];
    if (s === undefined) return key;
    return a.reduce((x, v, i) => x.replaceAll(`{${i}}`, v), s);
  };
  // Czech has three forms after a number, English two: key_1, key_2 (2–4), key_5
  TF.tn = (key, n, ...a) => TF.t(`${key}_${n === 1 ? 1 : (n >= 2 && n <= 4 ? 2 : 5)}`, n, ...a);
  const loc = () => (S.lang === 'cs' ? 'cs-CZ' : 'en-GB');
  TF.fmt = {
    size(b) {
      b = Number(b || 0);
      if (b >= 1e12) return `${(b / 1099511627776).toLocaleString(loc(), { maximumFractionDigits: 2 })} TB`;
      if (b >= 1073741824 * 0.95) return `${(b / 1073741824).toLocaleString(loc(), { maximumFractionDigits: b > 1e11 ? 0 : 1 })} GB`;
      return `${Math.round(b / 1048576).toLocaleString(loc())} MB`;
    },
    ms(ms) { const a = Math.abs(ms); return a >= 1000 ? `${(ms / 1000).toLocaleString(loc(), { maximumFractionDigits: a >= 10000 ? 0 : 1 })} s` : `${Math.round(ms)} ms`; },
    len(sec) { const m = Math.round((sec || 0) / 60); return m >= 60 ? `${Math.floor(m / 60)}:${String(m % 60).padStart(2, '0')}` : `${m} min`; },
    dur(sec) {
      sec = Math.max(0, Math.round(sec || 0));
      const h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), s = sec % 60, p = x => String(x).padStart(2, '0');
      return h ? `${h}h${p(m)}m` : `${p(m)}m${p(s)}s`;
    },
    when(ts) { return ts ? new Date(ts * 1000).toLocaleString(loc(), { day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit' }) : '–'; },
    num(n) { return Number(n || 0).toLocaleString(loc()); },
  };

  // --- server -----------------------------------------------------------------------------------------
  TF.api = async (path, body, method) => {
    const opt = body === undefined ? { method: method || 'GET' } : { method: method || 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
    let r;
    try {
      r = await fetch(path, { credentials: 'same-origin', cache: 'no-store', ...opt });
    } catch (e) {
      return { ok: false, status: 0, data: {} };
    }
    if (r.status === 401 && path !== '/api/auth/login') {
      const d = await r.clone().json().catch(() => ({}));
      if (d.detail === 'auth_required') location.href = '/login';
    }
    if (r.status === 403 && (await r.clone().json().catch(() => ({}))).detail === 'unknown_name') location.reload();      // the server explains it instead of the page
    return { ok: r.ok, status: r.status, data: await r.json().catch(() => ({})) };
  };
  let nid = 0;
  TF.toast = (msg, type = 'info') => {
    const id = ++nid;
    S.toasts.push({ id, msg, type });
    setTimeout(() => { S.toasts = S.toasts.filter(x => x.id !== id); }, type === 'info' ? 3500 : 6000);
  };
  // a page over plain HTTP has no clipboard, there the old way
  TF.copy = async text => {
    try { await navigator.clipboard.writeText(text); } catch (e) {
      const a = document.createElement('textarea'); a.value = text; document.body.appendChild(a); a.select(); document.execCommand('copy'); a.remove();
    }
  };
  TF.fail = r => TF.toast(TF.t(r.status ? 'toast_failed' : 'toast_offline'), 'error');

  let timer = null, asking = false, misses = 0;
  TF.poll = async (now) => {
    clearTimeout(timer);
    if (!asking) {
      asking = true;
      const r = await TF.api(document.hidden ? '/api/state?hidden=1' : '/api/state');
      asking = false;
      if (r.ok) {
        const d = r.data;
        misses = 0;
        if (S.build && d.build !== S.build) location.reload();              // the server was updated
        Object.assign(S, { version: d.version, build: d.build, settings: d.settings, library: d.library, dubs: d.dubs, jobs: d.jobs, check: d.check, tools: d.tools, storage: d.storage,
          security: d.security, session: d.session, revs: d.revs, frozen: d.frozen, desktop: d.desktop, container: d.container, logLast: d.log_last, offline: false, lang: d.settings.lang });
        document.documentElement.lang = S.lang;
        TF.paint();
        if (!S.loaded) {
          S.loaded = true;
          // the first run, exactly as in HB Cluster: the wizard opens only on an empty installation
          if (!d.settings.onboarding_done && !d.library.states.all && !d.jobs.COMPLETED && !(d.dubs || {}).all) S.wizard = true;
        }
      } else if (++misses >= 2) S.offline = true;
    }
    timer = setTimeout(TF.poll, document.hidden ? 15000 : (S.check.running || S.jobs.RUNNING || (S.dubs || {}).measuring ? 1500 : 2500));
    return now;
  };
  document.addEventListener('visibilitychange', () => { if (!document.hidden) TF.poll(); });

  // the theme of Settings, or the one chosen only for this browser (index.html and login.html use it before anything is drawn)
  const store = v => { try { if (v === undefined) return localStorage.getItem('tf-theme') || ''; if (v) localStorage.setItem('tf-theme', v); else localStorage.removeItem('tf-theme'); } catch (e) { /* only a convenience */ } return v || ''; };
  S.themeOwn = store();
  TF.THEMES = ['dark', 'light', 'oled', 'graphite', 'contrast'];
  TF.paint = () => { document.documentElement.dataset.theme = TF.THEMES.includes(S.themeOwn) ? S.themeOwn : S.settings.theme || 'dark'; };
  TF.themeOwn = v => { S.themeOwn = store(v); TF.paint(); };

  TF.save = async (values, quiet) => {
    Object.assign(S.settings, values);
    if (values.lang) S.lang = values.lang;
    const r = await TF.api('/api/settings', { values });
    if (!r.ok) return TF.fail(r);
    if (!quiet) TF.toast(TF.t('toast_saved'));
    TF.poll();
  };

  // --- pages: the address stays clean, the page is kept in the history of the browser (Back, F5) --------
  TF.go = (tab, sub, replace) => {
    S.tab = tab;
    S.sub = sub || (tab === 'settings' ? (S.narrow ? '' : 'general') : '');
    S.advPeek = false; S.help = {}; S.arm = '';
    history[replace || over() ? 'replaceState' : 'pushState']({ tab: S.tab, sub: S.sub }, '', '/');
    window.scrollTo({ top: 0 });
  };
  const over = () => (history.state || {}).layer;          // the step of a window that is just being closed is used again
  TF.openWindow = (what, id) => { S[what] = id; history[over() ? 'replaceState' : 'pushState']({ tab: S.tab, sub: S.sub, win: what }, '', '/'); };
  TF.closeWindow = what => { if (history.state && history.state.win === what) history.back(); else S[what] = 0; };
  // a window of a page itself (add a dub, choose a file…): Back and Escape close it, as they close the windows above
  const layers = [];
  TF.escape = () => { const l = layers[layers.length - 1]; if (l) l.close(); return !!l; };
  TF.layer = {
    mounted() {
      const l = { close: () => this.$emit('close') };
      layers.push(l); history.pushState({ tab: S.tab, sub: S.sub, layer: layers.length }, '', '/');
      this.layerOff = () => {
        const i = layers.indexOf(l);
        if (i < 0) return;                                  // Back has closed it
        layers.splice(i, 1);
        setTimeout(() => { if (over() === i + 1 && layers.length === i) history.back(); }, 0);
      };
    },
    beforeUnmount() { this.layerOff(); },
  };
  window.addEventListener('popstate', e => {
    const n = (e.state || {}).layer || 0;
    if (layers.length > n) { while (layers.length > n) layers.pop().close(); if (e.state) return; }          // without a state it is a link with #: on to its page
    S.film = 0; S.job = 0; S.words = 0;
    const link = e.state ? null : TF.fromHash();
    if (link) return TF.arrive(link);                       // a link with # on an open page
    if (e.state) { S.tab = e.state.tab; S.sub = e.state.sub || ''; } else history.replaceState({ tab: S.tab, sub: S.sub }, '', '/');
  });
  TF.fromHash = () => {
    const [tab, sub] = location.hash.slice(1).split('/');
    return TF.menu.some(m => m.id === tab) ? { tab, sub: sub || '' } : null;
  };
  // a link with a number opens it: #library/12 a film, #queue/12 and #done/12 a job (programs give such links, agent.py); the address is clean again
  TF.arrive = st => {
    const id = Number(st.sub) || 0, win = { library: 'film', queue: 'job', done: 'job' }[st.tab];
    S.tab = st.tab; S.sub = win ? '' : st.sub || '';
    history.replaceState({ tab: S.tab, sub: S.sub }, '', '/');
    if (win && id) TF.openWindow(win, id);
  };
  // from a label anywhere to the job it is about: Queue or Completed, there it flashes
  TF.reveal = (id, done) => {
    S.film = 0; S.words = 0;
    TF.go(done ? 'done' : 'queue');
    S.flash = id;
    setTimeout(() => { const el = document.querySelector(`[data-job="${id}"]`); if (el) el.scrollIntoView({ block: 'center', behavior: 'smooth' }); }, 450);
    setTimeout(() => { S.flash = 0; }, 5000);
  };

  // --- two clicks for what cannot be undone -------------------------------------------------------------
  let armTimer = null;
  TF.confirmed = key => {
    clearTimeout(armTimer);
    if (S.arm === key || S.settings.double_confirm === false) { S.arm = ''; return true; }
    S.arm = key;
    armTimer = setTimeout(() => { S.arm = ''; }, 4000);
    return false;
  };

  // codes as in Matroska; the browser knows their names in the language of the application
  TF.LANGS = ['cze', 'slo', 'eng', 'ger', 'fre', 'spa', 'ita', 'por', 'pol', 'hun', 'dut', 'dan', 'swe', 'nor', 'fin', 'rus', 'ukr', 'rum', 'hrv', 'srp', 'slv', 'bul', 'gre', 'tur', 'heb', 'ara', 'hin', 'chi', 'jpn', 'kor'];
  const TWO = { cze: 'cs', slo: 'sk', eng: 'en', ger: 'de', fre: 'fr', spa: 'es', ita: 'it', por: 'pt', pol: 'pl', hun: 'hu', dut: 'nl', dan: 'da', swe: 'sv', nor: 'no', fin: 'fi', rus: 'ru', ukr: 'uk', rum: 'ro', hrv: 'hr', srp: 'sr', slv: 'sl', bul: 'bg', gre: 'el', tur: 'tr', heb: 'he', ara: 'ar', hin: 'hi', chi: 'zh', jpn: 'ja', kor: 'ko' };
  TF.langName = x => {
    if (x === 'orig' || x === '*') return TF.t(x === '*' ? 'lang_all' : 'lang_orig');
    try { return TWO[x] ? new Intl.DisplayNames([S.lang], { type: 'language' }).of(TWO[x]) : x; } catch (e) { return x; }
  };
  TF.KINDS = ['sync', 'gap', 'dts', 'ac3', 'roles', 'subs', 'text', 'clean', 'style'];        // findings of the library, in the order of the pages

  TF.ico = (name, cls = 'w-4 h-4', w = 2) =>
    `<svg class="${cls}" fill="none" stroke="currentColor" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round" viewBox="0 0 24 24" aria-hidden="true">${TF.icons[name] || TF.icons.info}</svg>`;

  TF.mixin = {
    computed: { S: () => S },
    methods: { t: TF.t, tn: TF.tn, ico: TF.ico, go: TF.go, reveal: TF.reveal, size: TF.fmt.size, ms: TF.fmt.ms, len: TF.fmt.len, dur: TF.fmt.dur, when: TF.fmt.when, num: TF.fmt.num },
  };

  // --- building blocks -----------------------------------------------------------------------------------
  TF.parts = {
    'tf-ico': { props: { n: String, c: { default: 'w-4 h-4' }, w: { default: 2 } }, template: '<span class="ico-box" v-html="ico(n, c, w)"></span>' },
    // square button with an icon; "label" slides out above it. armed = the question of the first click
    'tf-sq': {
      props: { icon: String, label: String, armed: String, question: String, disabled: Boolean, size: { default: 'w-4 h-4' } },
      template: `<button v-if="armed && S.arm === armed" type="button" class="hb-btn-armed hb-pulse" :aria-label="label">{{ question }}</button>
        <button v-else type="button" class="hb-btn-sq" :disabled="disabled" :aria-label="label" :data-tip="label"><tf-ico :n="icon" :c="size"></tf-ico><slot></slot></button>`,
    },
    'tf-sw': {
      props: { on: Boolean, label: String, disabled: Boolean, k: String },
      emits: ['set'],
      template: `<div><div class="flex items-center"><button type="button" role="switch" :aria-checked="on" :disabled="disabled" @click="$emit('set', !on)" class="flex items-center gap-3 text-left min-w-0" :class="disabled ? 'opacity-40 cursor-not-allowed' : 'cursor-pointer'">
        <span class="hb-sw" :class="on ? 'is-on' : ''"><i></i></span><span class="text-sm font-bold text-ink">{{ label }}</span></button><tf-q v-if="k" :k="k"></tf-q></div><tf-help v-if="k" :k="k" class="sm:ml-14"></tf-help></div>`,
    },
    // explanation of an option: only "?" behind its name, the text opens below; Detailed help shows all of them
    'tf-q': { props: { k: String }, template: `<button v-if="!S.settings.help_open" type="button" class="hb-help-q" :class="S.help[k] ? 'is-on' : ''" :aria-label="t('help_q')" :aria-expanded="!!S.help[k]" @click.stop="S.help[k] = !S.help[k]">?</button>` },
    'tf-help': { props: { k: String }, template: `<div v-if="S.help[k] || S.settings.help_open" :class="S.settings.help_open ? 'hb-help mt-1' : 'hb-help-more'">{{ t(k) }}</div>` },
    'tf-state': { props: { icon: String, title: String, text: String }, template: `<div class="hb-card p-8 sm:p-12 text-center space-y-3"><tf-ico :n="icon" c="w-10 h-10" :w="1.5" class="text-faint"></tf-ico>
      <div class="text-base font-bold text-ink">{{ title }}</div><div class="text-sm text-mute max-w-xl mx-auto leading-relaxed">{{ text }}</div><slot></slot></div>` },
    // languages in an order: added from the list, moved and removed; orig = the language of the good film
    'tf-lang-list': {
      props: { value: { default: () => [] }, orig: Boolean, empty: String },
      emits: ['set'],
      data: () => ({ add: '' }),
      computed: { all() { return [...(this.orig ? ['orig'] : []), ...TF.LANGS].filter(x => !(this.value || []).includes(x)); } },
      methods: {
        name: x => TF.langName(x),
        put(x) { if (x) this.$emit('set', [...(this.value || []), x]); this.add = ''; },
        drop(x) { this.$emit('set', this.value.filter(y => y !== x)); },
        up(i) { const v = [...this.value]; [v[i - 1], v[i]] = [v[i], v[i - 1]]; this.$emit('set', v); },
      },
      template: `<div class="flex flex-wrap items-center gap-2"><span v-if="!(value || []).length" class="text-xs text-mute">{{ empty }}</span>
        <span v-for="(x, i) in value" :key="x" class="hb-chip hb-chip-accent !h-8 !px-2.5 !text-xs gap-1.5"><b class="font-mono">{{ i + 1 }}.</b>{{ name(x) }}<button v-if="i" type="button" class="cursor-pointer px-1 py-1" @click="up(i)" :aria-label="t('lang_up', name(x))"><tf-ico n="chevron-up" c="w-3.5 h-3.5"></tf-ico></button><button type="button" class="cursor-pointer px-1 py-1" @click="drop(x)" :aria-label="t('lang_drop', name(x))"><tf-ico n="x" c="w-3.5 h-3.5"></tf-ico></button></span>
        <select v-model="add" class="hb-field" @change="put(add)" :aria-label="t('lang_add')"><option value="">+ {{ t('lang_add') }}</option><option v-for="x in all" :key="x" :value="x">{{ name(x) }}</option></select></div>`,
    },
    // what was found in a film, or what a job repairs: one label per track
    'tf-found': {
      props: { f: Object, only: Array, dim: Boolean },
      computed: {
        more() {
          const f = this.f, out = [], add = (k, a, b, tip) => { if (this.show(k)) out.push({ a, b, tip }); };
          for (const a of f.sync || []) add('sync', `${a.lang} ${a.label}`, TF.t('fnd_sync_' + a.status, TF.fmt.ms(a.ms)), a.text);
          for (const a of f.ac3 || []) add('ac3', `${a.lang} ${a.label}`, TF.t('fnd_no_ac3'), TF.t('tip_no_ac3'));
          for (const a of f.roles || []) add('roles', `${a.lang} ${a.label}`, TF.t('role_' + a.role), a.title || TF.t('tip_role'));
          const s = f.subs || {};
          for (const k of ['ass', 'empty', 'twice', 'forced']) if ((s[k] || []).length) add('subs', [...new Set(s[k])].join(' '), TF.t('fnd_' + k), TF.t('tip_' + k));
          for (const a of f.text || []) add('text', `${a.lang} ${a.label}`, TF.t('fnd_text' + (a.role === 'forced' ? '_forced' : '')), TF.t('tip_text'));
          const c = f.clean || {}, junk = [c.title && TF.t('fnd_title'), c.tags && TF.t('fnd_tags'), c.attachments && TF.t('fnd_att'), c.pictures && TF.t('fnd_pic'), c.defaults && TF.t('fnd_defaults')].filter(Boolean);
          if (junk.length) add('clean', TF.t('kind_clean'), junk.join(', '), TF.t('tip_clean', c.title || '–', c.tags || 0, c.attachments || 0));
          const y = f.style || {}, st = [y.order && TF.t('fnd_order'), y.names && TF.t('fnd_names'), y.defaults && TF.t('fnd_defaults')].filter(Boolean);
          if (st.length) add('style', TF.t('kind_style'), st.join(', '), TF.t('tip_style'));
          return out;
        },
      },
      methods: { show(k) { return !this.only || this.only.includes(k); } },
      template: `<div class="flex flex-wrap gap-1.5 min-w-0" :class="dim ? 'opacity-50' : ''">
        <template v-if="show('gap')">
          <span v-for="(g, i) in f.gaps" :key="'g' + i" class="hb-tag" :class="g.settled || dim ? '' : 'hb-tag-warn'" :data-tip-text="t(g.settled ? 'tip_gap_settled' : 'tip_gap_' + g.method, ms(g.ms))"><span>{{ g.lang }} {{ g.label }}</span><span class="hb-tag-sub">{{ t('from_ms', ms(g.ms)) }}</span></span>
          <span v-for="(g, i) in f.lost" :key="'l' + i" class="hb-tag" :class="dim ? '' : 'hb-tag-warn'" :data-tip-text="t('tip_lost', ms(g.ms))"><span>{{ g.lang }} {{ g.label }}</span><span class="hb-tag-sub">{{ t('early_ms', ms(g.ms)) }}</span></span>
        </template>
        <template v-if="show('dts')"><span v-for="(p, i) in f.pairs" :key="'p' + i" class="hb-tag" :data-tip-text="t('tip_pair', p.hd, p.core)"><span>{{ p.lang }} {{ p.core }}</span><span class="hb-tag-sub">{{ t('twice', size(p.saving)) }}</span></span></template>
        <span v-for="(m, i) in more" :key="'m' + i" class="hb-tag" :data-tip-text="m.tip"><span>{{ m.a }}</span><span class="hb-tag-sub">{{ m.b }}</span></span>
      </div>`,
    },
  };

  // labels of buttons and longer explanations under the mouse; on a phone an explanation opens with a tap
  let tip = null, tipFor = null, tipTimer = null;
  const hide = () => { clearTimeout(tipTimer); if (tip) tip.remove(); tip = tipFor = null; };
  const show = el => {
    hide();
    const long = el.dataset.tipText, text = long || el.dataset.tip;
    if (!text) return;
    tip = document.createElement('div');
    tip.className = 'hb-tip' + (long ? ' is-text' : '');
    tip.setAttribute('role', 'tooltip');
    tip.textContent = text;
    document.body.appendChild(tip);
    const r = el.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight;
    const below = r.top < h + 12 || el.closest('header');
    tip.style.left = `${Math.max(8, Math.min(innerWidth - w - 8, r.left + r.width / 2 - w / 2))}px`;
    tip.style.top = `${below ? r.bottom + 6 : r.top - h - 6}px`;
    tipFor = el;
  };
  const mouse = matchMedia('(hover: hover) and (pointer: fine)');
  document.addEventListener('mouseover', e => {
    if (!mouse.matches) return;
    const el = e.target.closest && e.target.closest('[data-tip],[data-tip-text]');
    if (el === tipFor) return;
    hide();
    if (el) tipTimer = setTimeout(() => show(el), 150);
  });
  document.addEventListener('click', e => {
    const el = e.target.closest && e.target.closest('[data-tip-text]');
    if (!mouse.matches && el && el !== tipFor) show(el); else hide();
  }, true);
  document.addEventListener('scroll', hide, true);
  TF.hideTip = hide;

  const mq = matchMedia('(max-width: 767px)');
  S.narrow = mq.matches;
  mq.addEventListener('change', () => { S.narrow = mq.matches; });
  TF.pages = {};
})();
