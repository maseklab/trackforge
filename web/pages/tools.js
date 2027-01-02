// Tools: everything TrackForge can do, one card for one thing. A tool works on a film, a folder or the whole library and first shows what it would change.
(() => {
  const { t, tn, api, toast, fmt } = TF;
  // the one place with the cards: group, tools, their icons. Tools of the first group open the page of dubs.
  const CARDS = [
    ['dub', [['film', 'film'], ['series', 'stack'], ['hand', 'sliders'], ['find', 'search'], ['tracks', 'pencil']]],
    ['fix', [['subs', 'captions'], ['forced', 'captions-star'], ['text', 'letters'], ['clean', 'sparkles'], ['style', 'sort'], ['roles', 'chat'], ['ac3', 'audio'], ['dts', 'copy'], ['gap', 'clock']]],
    ['check', [['files', 'shield'], ['sync', 'compass']]],
  ];
  const ICON = Object.fromEntries(CARDS.flatMap(([, rows]) => rows)), ALFA = ['find', 'text', 'sync'], ELSEWHERE = CARDS[0][1].map(x => x[0]);
  const DEEP = ['roles', 'forced', 'sync', 'files'], HEADER = ['clean', 'style'], BYTRACK = ['roles', 'ac3'], ANY = ['subs', 'clean', 'style', 'forced', 'text'];
  const PILLS = { files: [['bad', 'bad'], ['warn', 'warn'], ['ok', 'ok'], ['wait', ''], ['all', '']], '': [['todo', 'accent'], ['wait', 'warn'], ['rest', ''], ['all', '']] };
  const ONLY = { forced: ['subs'] };
  const store = { get() { try { return JSON.parse(localStorage.getItem('tf-place') || 'null'); } catch (e) { return null; } }, set(v) { try { localStorage.setItem('tf-place', JSON.stringify(v)); } catch (e) { /* only a convenience */ } } };
  const keep = Vue.reactive({ place: store.get(), state: {}, q: '', searching: false });
  TF.toolPlace = v => { keep.place = v; store.set(v); };                          // from the window of a film: its tools
  TF.toolIcon = id => ICON[id] || 'wrench';

  // the headers of the films at a place are read; the choice of a place and the page that sees nothing there both ask for it
  let asked = { place: null, at: 0 };
  async function readPlace(place, again) {
    if (!again && asked.place === place && Date.now() - asked.at < 2500) return;
    asked = { place, at: Date.now() };
    const r = await api('/api/bench/clean/check', { place, again: !!again });
    if (r.data.detail === 'film_gone') TF.toolPlace(null);
    if (!r.ok) toast(said(r), 'warn');
    TF.poll();
  }
  const said = r => t(r.data.detail === 'tools_missing' ? 'toast_no_tools' : r.data.detail === 'check_running' ? 'toast_check_running' : 'err_' + (r.data.detail || 'unknown'));

  // what the check of the library is doing now; the same on both pages
  TF.parts['tf-check'] = {
    computed: {
      c() { return this.S.check || {}; },
      percent() { const c = this.c, part = c.part && c.part.progress || 0; return c.total ? Math.min(100, (c.done + part) / c.total * 100) : 0; },
      text() { const c = this.c; return c.phase === 'list' ? t('check_listing', fmt.num(c.total)) : t({ roles: 'check_hearing', sync: 'check_dubs', text: 'check_texts', forced: 'check_forced', files: 'check_files' }[c.deep] || 'check_reading', fmt.num(c.done), fmt.num(c.total)); },
    },
    template: `<div v-if="c.running" class="hb-well px-3 py-2.5 space-y-2" data-lib-progress>
      <div class="flex items-center justify-between gap-3 text-xs"><span class="font-bold text-accent-text truncate">{{ text }}</span>
        <span class="text-mute shrink-0">{{ t('check_found', num(c.found)) }}<template v-if="c.unchanged"> · {{ t('check_unchanged', num(c.unchanged)) }}</template></span></div>
      <div class="hb-bar"><i class="is-check" :class="c.phase === 'list' ? 'hb-pulse' : ''" :style="{ width: (c.phase === 'list' ? 100 : percent) + '%' }"></i></div>
      <div class="text-[11px] text-faint font-mono truncate">{{ c.now }}<template v-if="c.part && c.part.progress"> · {{ Math.round(c.part.progress * 100) }} %</template></div></div>`,
  };

  // which films the tools work with: the whole library, a folder, or one film; the choice is the same for all of them
  TF.parts['tf-where'] = {
    props: { n: { default: 0 }, find: Boolean },          // n: how many films are there; find: with a search
    emits: ['read'],
    data: () => ({ k: keep, pick: false, asking: false }),
    computed: {
      place() { return this.k.place && this.k.place.path || ''; },
      roots() { return this.S.storage.folders || []; },
      own() { return this.place && !this.roots.some(f => f.path === this.place); },         // a folder deeper inside, or one film
      c() { return this.S.check || {}; },
      here_() { return !!(this.S.desktop || {}).here; },                                     // the Windows application, and the page is open on that computer
    },
    methods: {
      short: p => p.split(/[\\/]/).pop(),
      async chosen(path) { this.pick = false; TF.toolPlace({ path, name: path }); await this.$nextTick(); this.$emit('read'); },
      // the Windows application: any film or folder on the computer, without adding it to the library
      async native(what) { this.asking = true; const r = await TF.desk.pick(what); this.asking = false; if (r) this.chosen(r.path); },
      root(f) { TF.toolPlace(f ? { path: f.path, name: f.name } : null); },
      async stop() { await api('/api/library/stop', {}); TF.poll(); },
    },
    template: `<section class="hb-card p-4 space-y-3" data-place><div class="flex items-center gap-2 flex-wrap"><span class="hb-eyebrow w-full sm:w-auto sm:mr-1">{{ t('bench_where') }}</span>
      <button v-if="roots.length || !S.desktop" type="button" class="hb-chip cursor-pointer !h-8 !px-3" :class="!place ? '!bg-accent !border-accent-text !text-on' : ''" :aria-pressed="!place" @click="root(null)" data-place-all><tf-ico n="film" c="w-3.5 h-3.5"></tf-ico>{{ t('place_all') }}</button>
      <template v-if="roots.length > 1"><button v-for="f in roots" :key="f.path" type="button" class="hb-chip cursor-pointer !h-8 !px-3" :class="place === f.path ? '!bg-accent !border-accent-text !text-on' : ''" :aria-pressed="place === f.path" @click="root(f)"><tf-ico n="folder" c="w-3.5 h-3.5"></tf-ico>{{ f.name }}</button></template>
      <span v-if="own" class="hb-chip !h-8 !px-3 !bg-accent !border-accent-text !text-on max-w-full" data-place-own><tf-ico :n="/\\.mkv$/i.test(place) ? 'film' : 'folder'" c="w-3.5 h-3.5"></tf-ico><span class="truncate max-w-[16rem] sm:max-w-[28rem]" :data-tip-text="place">{{ short(place) }}</span><button type="button" class="cursor-pointer -mr-1 p-1" @click="root(null)" :aria-label="t('place_drop')"><tf-ico n="x" c="w-3.5 h-3.5"></tf-ico></button></span>
      <template v-if="here_"><button type="button" class="hb-btn hb-btn-pri" :disabled="asking" @click="native('film')" data-place-file><tf-ico n="film"></tf-ico>{{ t('desk_own_file') }}</button><button type="button" class="hb-btn hb-btn-sec" :disabled="asking" @click="native('folder')" data-place-folder><tf-ico n="folder"></tf-ico>{{ t('desk_own_folder') }}</button><span v-if="asking" class="text-xs text-accent-text hb-pulse">{{ t('desk_asking') }}</span></template>
      <button v-if="!here_ || roots.length" type="button" class="hb-btn hb-btn-sec" @click="pick = true" data-place-pick><tf-ico n="search"></tf-ico>{{ t(here_ ? 'place_pick_lib' : 'place_pick') }}</button>
      <div class="ml-auto flex items-center gap-2 text-xs text-mute"><span v-if="n">{{ tn('bench_films', n, num(n)) }}</span><tf-sq v-if="n && find" icon="search" :label="t('search')" :class="k.searching || k.q ? 'is-on' : ''" @click="k.searching = !k.searching; k.searching || (k.q = '')" data-tool-search></tf-sq><tf-sq v-if="c.running" icon="stop-sign" :label="t('check_stop')" class="hb-sq-stop" @click="stop" data-tool-stop></tf-sq><tf-sq v-else icon="refresh" :label="t('bench_read')" :disabled="!S.tools.ready" @click="$emit('read')" data-tool-read></tf-sq></div></div>
    <input v-if="find && (k.searching || k.q)" v-model.trim="k.q" type="search" class="hb-field w-full" :placeholder="t('search_film')" autofocus>
    <tf-check></tf-check>
    <tf-pick-win v-if="pick" kind="place" side="place" :title="t('place_pick')" :hint="t('place_pick_h')" :yes="t('place_use')" @done="chosen" @close="pick = false"></tf-pick-win></section>`,
  };

  TF.pages.tools = {
    data: () => ({ k: keep, n: {}, all: 0 }),
    computed: {
      one() { return TOOLS.includes(this.S.sub) ? this.S.sub : ''; },
      place() { return this.k.place && this.k.place.path || ''; },
      film() { return /\.mkv$/i.test(this.place); },
      found() { return this.film ? CARDS[1][1].filter(([id]) => this.n[id]) : []; },          // one film: what can be done with it is said before the cards
      CARDS: () => CARDS,
    },
    watch: { 'S.revs.library'() { if (!this.one) this.load(); }, one(v) { if (!v) this.load(); }, place() { if (!this.one) this.load(); } },
    mounted() { if (!this.one) this.load(); },
    methods: {
      alfa: id => ALFA.includes(id),
      async load() {
        const want = this.place, r = await api('/api/bench?' + new URLSearchParams({ place: want }));
        if (want !== this.place) return;
        if (!r.ok) { if (r.status === 409 && want) TF.toolPlace(null); return; }              // the place chosen last is not there any more
        this.n = r.data.n; this.all = r.data.all;
        if (want && !this.all && !(this.S.check || {}).running && this.unread !== want) { this.unread = want; readPlace(want); }        // nobody has read it yet; once
      },
      read() { readPlace(this.place); },
      open(id) {
        if (ELSEWHERE.includes(id)) { TF.dubGood = this.film && ['film', 'hand', 'tracks'].includes(id) ? this.place : ''; TF.go('dubs', id); } else TF.go('tools', id);
      },
    },
    template: `
<tf-tool v-if="one" :id="one" :key="one"></tf-tool>
<div v-else class="space-y-6" data-tools><div class="space-y-3"><tf-where :n="all" @read="read"></tf-where>
  <div v-if="found.length" class="hb-well !border-accent p-3 flex items-center gap-2 flex-wrap" data-tools-found><span class="text-sm font-bold text-ink mr-1">{{ t('tools_found') }}</span><button v-for="[id, icon] in found" :key="id" type="button" class="hb-chip hb-chip-accent cursor-pointer !h-8 !px-3" @click="open(id)" :data-found-tool="id"><tf-ico :n="icon" c="w-3.5 h-3.5"></tf-ico>{{ t('tool_' + id) }}</button></div></div>
  <section v-for="[g, rows] in CARDS" :key="g" class="space-y-2.5"><h2 class="hb-eyebrow !text-xs">{{ t('tgrp_' + g) }}</h2>
    <div class="grid grid-cols-[minmax(0,1fr)] sm:grid-cols-2 xl:grid-cols-3 gap-3"><button v-for="[id, icon] in rows" :key="id" type="button" class="hb-card p-4 flex items-start gap-3.5 text-left cursor-pointer hover:border-accent-line focus-visible:border-accent-line" @click="open(id)" :data-tool-card="id">
      <span class="w-11 h-11 shrink-0 rounded-xl bg-accent-tint text-accent-text border border-accent-line/40 flex items-center justify-center"><tf-ico :n="icon" c="w-6 h-6" :w="1.8"></tf-ico></span>
      <span class="min-w-0 flex-1"><span class="flex items-center gap-2 flex-wrap"><span class="text-sm font-black text-strong">{{ t('tool_' + id) }}</span><span v-if="alfa(id)" class="hb-tag">ALFA</span><span v-if="n[id] && film" class="hb-chip hb-chip-accent ml-auto" data-tool-todo>{{ t(id === 'files' ? 'st_check' : 'bst_todo') }}</span><span v-else-if="n[id]" class="hb-badge hb-badge-accent ml-auto" :data-tip-text="tn('tool_count', n[id])">{{ num(n[id]) }}</span></span><span class="block text-xs text-mute leading-relaxed mt-1">{{ t('tool_' + id + '_d') }}</span></span></button></div></section>
</div>`,
  };
  const TOOLS = CARDS.slice(1).flatMap(([, rows]) => rows.map(x => x[0]));

  // --- one tool ----------------------------------------------------------------------------------------
  TF.parts['tf-tool'] = {
    props: { id: String },
    data: () => ({ k: keep, o: {}, n: { all: 0 }, rows: [], total: 0, loading: true, busy: false, sel: [], picks: {}, last: -1, asked: 0, got: 0 }),
    computed: {
      place() { return this.k.place && this.k.place.path || ''; },
      roots() { return this.S.storage.folders || []; },
      c() { return this.S.check || {}; },
      here_() { return !!(this.S.desktop || {}).here; },
      pills() { return (PILLS[this.id] || PILLS['']).filter(([s]) => s !== 'wait' || this.deep).map(([id, tone]) => ({ id, tone: this.n[id] ? tone : '', n: this.n[id] || 0, label: t(id === 'wait' ? 'bpl_wait_' + this.id : 'bpl_' + id) })); },
      state() { return this.k.state[this.id] || (this.files ? 'all' : 'todo'); },
      deep() { return DEEP.includes(this.id); },
      files() { return this.id === 'files'; },
      byTrack() { return BYTRACK.includes(this.id); },
      only() { return ONLY[this.id] || [this.id]; },
      alfa() { return ALFA.includes(this.id); },
      icon() { return ICON[this.id]; },
      over() { return this.o.over === null || this.o.over === undefined ? !!this.S.settings.in_place : this.o.over; },
      picked() { return new Set(this.sel); },
      free() { return this.rows.filter(r => this.can(r)); },
      pageAll() { return this.free.length > 0 && this.free.every(r => this.picked.has(r.id)); },
      many() { return this.sel.length || (this.n.todo || 0); },
      readOnly() { const p = this.place, f = this.roots.find(x => p && (x.path === p || (p.startsWith(x.path) && (/[\\/]$/.test(x.path) || /[\\/]/.test(p[x.path.length]))))); return !!f && !f.writable; },
      query() { return new URLSearchParams({ place: this.place, state: this.state, q: this.k.q }).toString(); },
      langs() { return (this.S.settings.order || []).length ? this.S.settings.order : ['orig', ...(this.S.settings.langs || []).filter(x => x !== '*')]; },
      rates() { return this.o.codec === 'eac3' ? ['1024k', '768k', '640k', '448k', '384k', '256k'] : ['640k', '448k', '384k', '256k', '192k']; },
    },
    watch: {
      query() { this.sel = []; this.load(); },
      'S.revs.library'() { this.load(true); },
      async place() { this.picks = {}; await this.$nextTick(); await this.load(); if (!this.n.all) this.read(); },
    },
    async mounted() { await this.load(); if (this.place && !this.n.all) this.read(); },
    methods: {
      name: x => TF.langName(x),
      bare: x => x.replace('k', ' kb/s'),
      async load(quiet, more) {
        if (!quiet && !more) this.loading = true;
        const want = this.query, from = more ? this.rows.length : 0, no = ++this.asked;
        const r = await api(`/api/bench/${this.id}?${want}&offset=${from}&limit=${more ? 100 : Math.max(100, quiet ? this.rows.length : 100)}`);
        if (want !== this.query || no < this.got) return;
        this.got = no; this.loading = false;
        if (!r.ok) { if (r.status === 409 && this.place) this.go_(null); return; }        // the folder chosen last is not connected any more
        this.o = r.data.opts; this.n = r.data.n; this.total = r.data.total;
        this.rows = more ? this.rows.concat(r.data.rows) : r.data.rows;
        const ids = new Set(this.rows.filter(x => !x.job).map(x => x.id));
        if (this.rows.length >= this.total) this.sel = this.sel.filter(i => ids.has(i));
      },
      // where: a folder, a film, or the whole library (null)
      go_(v) { TF.toolPlace(v); },
      read() { readPlace(this.place); },
      async listen(again) { this.start({ place: this.place, deep: true, again: !!again, films: this.sel.length ? this.sel : null }); },
      async start(body) {
        const r = await api(`/api/bench/${this.id}/check`, body);
        if (r.data.detail === 'film_gone') this.go_(null);
        if (!r.ok) return toast(said(r), 'warn');
        if (body.deep) this.sel = [];
        TF.poll();
      },
      async set(k, v) {
        this.o = { ...this.o, [k]: v };
        const r = await api(`/api/bench/${this.id}/opts`, { [k]: v });
        if (!r.ok) return TF.fail(r);
        this.o = r.data.opts;
        if (k !== 'over') { this.sel = []; this.picks = {}; this.load(true); }
      },
      to(state) { this.k.state[this.id] = state; },
      // tracks of a film: those the tool has chosen, until somebody chooses others
      on(r, x) { const p = this.picks[r.id]; return p ? p.includes(x.idx) : x.on; },
      flip(r, x) { const now = r.tracks.filter(y => this.on(r, y)).map(y => y.idx); this.picks[r.id] = now.includes(x.idx) ? now.filter(i => i !== x.idx) : [...now, x.idx]; if (this.can(r) && !this.picked.has(r.id) && this.sel.length) this.sel.push(r.id); },
      can(r) {
        if (r.job || r.state === 'error' || this.files) return false;
        if (this.byTrack) { const n = r.tracks.filter(x => this.on(r, x)).length; return n > 0 && !(this.id === 'roles' && this.o.do === 'drop' && n === r.tracks.length); }
        return ANY.includes(this.id) ? r.state !== 'check' : r.state === 'todo';
      },
      tick(r, i, ev) {
        const on = !this.picked.has(r.id), set = new Set(this.sel), a = ev.shiftKey && this.last >= 0 ? this.last : i;
        for (let x = Math.min(a, i); x <= Math.max(a, i); x++) { const q = this.rows[x]; if (q && this.can(q)) on ? set.add(q.id) : set.delete(q.id); }
        this.sel = [...set]; this.last = i;
      },
      tickPage() { const ids = this.free.map(r => r.id); this.sel = this.pageAll ? this.sel.filter(i => !ids.includes(i)) : [...new Set([...this.sel, ...ids])]; },
      async send(ids) {
        if (this.busy || this.over && !TF.confirmed(ids && ids.length === 1 && !this.picked.has(ids[0]) ? 'tool' + ids[0] : 'tool')) return;
        this.busy = true;
        const r = await api(`/api/bench/${this.id}/queue`, { place: this.place, q: this.k.q, films: ids || null, tracks: this.byTrack ? this.picks : null, in_place: this.over });
        this.busy = false;
        if (!r.ok) return TF.fail(r);
        if (r.data.added) toast(tn('toast_queued', r.data.added));
        for (const [why, n] of Object.entries(r.data.skipped || {})) toast(tn('bench_skip_' + why, n), 'warn');
        this.sel = ids ? this.sel.filter(i => !ids.includes(i)) : [];
        TF.poll(); this.load(true);
      },
      open(r) { TF.openWindow('film', r.id); },
      words(r) { TF.openWindow('words', r.id); },
      chip(r) {
        if (r.job) return r.job.status === 'RUNNING' ? { c: 'hb-chip-run', t: t('st_running') } : { c: 'hb-chip-accent', t: t(r.job.status === 'PAUSED' ? 'st_paused' : 'st_queue') };
        if (this.files) return { ok: { c: 'hb-chip-ok', t: t('bst_whole') }, check: { c: 'hb-chip-warn', t: t('st_check') }, error: { c: 'hb-chip-bad', t: t('bst_bad') }, wait: { c: '', t: t('bst_wait_files') } }[r.state];
        return { todo: { c: 'hb-chip-accent', t: t('bst_todo') }, check: { c: 'hb-chip-warn', t: t('st_check') }, done: { c: 'hb-chip-ok', t: t('st_done') }, kept: { c: '', t: t('st_kept') }, ok: { c: '', t: t('bst_nothing') },
          wait: { c: '', t: t('bst_wait_' + this.id) }, error: { c: 'hb-chip-bad', t: t('st_error') } }[r.state] || { c: '', t: r.state };
      },
      tone: x => ({ bad: 'text-bad-text', warn: 'text-warn-text' }[x] || 'text-mute'),
    },
    template: `
<div class="space-y-3.5" :data-tool="id">
  <div class="hb-card hb-tab-head flex items-start gap-3"><tf-sq icon="chevron-right" class="rotate-180" :aria-label="t('back')" label="" @click="go('tools')" data-tool-back></tf-sq>
    <div class="flex-1 min-w-0"><div class="flex items-center gap-2 flex-wrap"><tf-ico :n="icon" c="w-5 h-5" class="text-accent-text"></tf-ico><h1 class="text-base sm:text-lg font-black text-strong leading-snug">{{ t('tool_' + id) }}</h1><span v-if="alfa" class="hb-tag">ALFA</span><tf-q :k="'tool_' + id + '_h'"></tf-q></div>
      <p class="hb-help mt-1">{{ t('tool_' + id + '_d') }}</p><tf-help :k="'tool_' + id + '_h'"></tf-help></div></div>

  <tf-where :n="n.all" find @read="read()"></tf-where>

  <section v-if="id !== 'dts' && id !== 'sync'" class="hb-card p-4 space-y-3" data-opts>
    <template v-if="id === 'subs'"><tf-sw v-for="x in ['ass', 'fonts', 'twice', 'empty']" :key="x" v-show="x !== 'fonts' || o.ass" :class="x === 'fonts' ? 'sm:ml-14' : ''" :on="!!o[x]" :label="t('opt_' + x)" :k="x === 'empty' ? undefined : 'opt_' + x + '_h'" @set="v => set(x, v)" :data-opt="x"></tf-sw></template>
    <template v-if="id === 'forced' || id === 'text'"><div><div class="text-sm font-bold text-ink">{{ t('opt_langs') }}</div><tf-lang-list class="mt-2" :value="o.langs" :empty="t('opt_langs_all')" @set="v => set('langs', v)" data-opt="langs"></tf-lang-list></div></template>
    <template v-if="id === 'clean'"><tf-sw v-for="x in ['title', 'tags', 'attachments', 'defaults']" :key="x" :on="!!o[x]" :label="t('opt_' + x)" :k="'opt_' + x + '_h'" @set="v => set(x, v)" :data-opt="x"></tf-sw></template>
    <template v-if="id === 'style'"><dl class="grid sm:grid-cols-[10rem_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-xs"><dt class="text-mute">{{ t('set_order') }}</dt><dd class="text-ink font-bold">{{ langs.map(name).join(', ') }}</dd><dt class="text-mute">{{ t('set_names') }}</dt><dd class="text-ink font-bold">{{ t('names_' + S.settings.names) }}</dd><dt class="text-mute">{{ t('set_default') }}</dt><dd class="text-ink font-bold">{{ t('default_' + S.settings.default_flag) }}</dd></dl>
      <button type="button" class="hb-btn hb-btn-sec hb-btn-s" @click="go('settings', 'dubs')"><tf-ico n="cog" c="w-3.5 h-3.5"></tf-ico>{{ t('bench_change') }}</button></template>
    <template v-if="id === 'roles'"><div class="grid sm:grid-cols-2 gap-2"><button v-for="x in ['drop', 'mark']" :key="x" type="button" class="hb-choice" :class="o.do === x ? 'is-on' : ''" @click="set('do', x)" :data-opt="x"><div class="hb-title">{{ t('opt_do_' + x) }}</div><div class="hb-help mt-0.5">{{ t('opt_do_' + x + '_h') }}</div></button></div></template>
    <template v-if="id === 'ac3'"><div class="grid sm:grid-cols-2 lg:grid-cols-4 gap-3"><div class="space-y-1.5"><div class="text-xs font-bold text-soft">{{ t('opt_codec') }}</div><div class="hb-seg w-full"><button v-for="x in ['ac3', 'eac3']" :key="x" type="button" class="flex-1" :class="o.codec === x ? 'is-on' : ''" @click="set('codec', x)" :data-opt="x">{{ x === 'ac3' ? 'AC-3' : 'E-AC-3' }}</button></div></div>
        <div class="space-y-1.5"><div class="text-xs font-bold text-soft">{{ t('opt_channels') }}</div><div class="hb-seg w-full"><button v-for="x in [false, true]" :key="String(x)" type="button" class="flex-1" :class="!!o.stereo === x ? 'is-on' : ''" @click="set('stereo', x)" :data-opt="x ? 'stereo' : 'wide'">{{ t(x ? 'opt_stereo' : 'opt_wide') }}</button></div></div>
        <label class="space-y-1.5" v-show="!o.stereo"><span class="block text-xs font-bold text-soft">{{ t('opt_rate') }}</span><select class="hb-field w-full" :value="o.rate" @change="set('rate', $event.target.value)" data-opt="rate"><option v-for="x in rates" :key="x" :value="x">{{ bare(x) }}</option></select></label>
        <label class="space-y-1.5"><span class="block text-xs font-bold text-soft">{{ t('opt_rate2') }}</span><select class="hb-field w-full" :value="o.rate2" @change="set('rate2', $event.target.value)" data-opt="rate2"><option v-for="x in ['384k', '256k', '224k', '192k']" :key="x" :value="x">{{ bare(x) }}</option></select></label></div>
      <label class="block space-y-1.5"><span class="block text-xs font-bold text-soft">{{ t('opt_name') }}</span><input class="hb-field w-full sm:w-[28rem]" :value="o.name" :placeholder="t(S.settings.names === 'drop' ? 'opt_name_none' : 'opt_name_auto')" @change="set('name', $event.target.value)" data-opt="name"></label></template>
    <template v-if="id === 'gap'"><div class="text-xs text-soft">{{ t('bench_gap', (S.settings.gap_min_ms / 1000).toLocaleString(S.lang)) }} <button type="button" class="hb-link" @click="S.advPeek = true; go('settings', 'library')">{{ t('bench_change') }}</button></div></template>
    <template v-if="files"><div class="grid sm:grid-cols-3 gap-2"><button v-for="x in ['quick', 'read', 'decode']" :key="x" type="button" class="hb-choice" :class="o.how === x ? 'is-on' : ''" @click="set('how', x)" :data-opt="x"><div class="hb-title">{{ t('opt_how_' + x) }}</div><div class="hb-help mt-0.5">{{ t('opt_how_' + x + '_h') }}</div></button></div></template>
  </section>

  <section v-if="deep && n.all && (n.wait || files)" class="hb-card p-4 flex items-center gap-3 flex-wrap" data-deep><tf-ico :n="files ? 'shield' : 'info'" c="w-5 h-5" class="text-accent-text"></tf-ico>
    <div class="flex-1 min-w-[14rem] text-xs text-soft leading-relaxed">{{ n.wait ? tn('deep_' + id, n.wait, num(n.wait)) : t('deep_files_0') }}</div>
    <button v-if="files && !n.wait" type="button" class="hb-btn hb-btn-sec" :disabled="c.running || !S.tools.ready" @click="listen(true)" data-deep-again><tf-ico n="refresh"></tf-ico>{{ t('deep_files_again') }}</button>
    <button v-else type="button" class="hb-btn" :class="files || !n.todo ? 'hb-btn-pri' : 'hb-btn-sec'" :disabled="c.running || !S.tools.ready" @click="listen()" data-deep-start><tf-ico :n="files ? 'play' : id === 'forced' ? 'captions' : 'audio'"></tf-ico>{{ t('deep_' + id + '_b') }}</button></section>

  <div v-if="n.all" class="flex items-center gap-2 flex-wrap"><div class="hb-states" :class="pills.length === 4 ? 'is-4' : ''"><button v-for="p in pills" :key="p.id" type="button" class="hb-pill" :class="[p.tone ? 'hb-pill-' + p.tone : '', state === p.id ? 'is-on' : '']" :data-pill="p.id" @click="to(p.id)"><span class="hb-pill-l">{{ p.label }}<span class="hb-pill-sep">:</span></span><span class="hb-pill-n">{{ num(p.n) }}</span></button></div></div>
  <p v-if="header && !over && n.todo" class="sm:hidden text-[11px] text-mute leading-snug px-1">{{ t('bench_header') }}</p>

  <tf-state v-if="!loading && !n.all && !c.running && !place && here_" icon="film" :title="t('bench_desk')" :text="t('bench_desk_text')"></tf-state>
  <tf-state v-else-if="!loading && !n.all && !c.running" icon="film" :title="t(place ? 'bench_empty' : 'lib_empty')" :text="t(place ? 'bench_empty_text' : 'bench_first')"><button type="button" class="hb-btn hb-btn-pri" @click="read()" :disabled="!S.tools.ready"><tf-ico n="refresh"></tf-ico>{{ t('bench_read') }}</button></tf-state>
  <tf-state v-else-if="!loading && n.wait && state === 'todo' && !k.q && !rows.length" :icon="icon" :title="t('bench_unread')" :text="t('bench_unread_' + id)"><button type="button" class="hb-btn hb-btn-sec" @click="to('wait')">{{ t('bench_unread_show') }}</button></tf-state>
  <tf-state v-else-if="!loading && n.all && !rows.length" icon="check" :title="t(k.q ? 'nothing_filter' : state === 'todo' ? 'bench_none' : 'bench_none_state')" :text="state === 'todo' && !k.q ? t(byTrack || ['subs', 'clean', 'style'].includes(id) ? 'bench_none_any' : 'bench_none_text') : ''"><button v-if="state !== 'all'" type="button" class="hb-btn hb-btn-sec" @click="to('all')" data-show-all>{{ t('bench_all_films') }}</button></tf-state>

  <div v-if="rows.length && !S.narrow" class="hb-card overflow-x-auto" data-tool-table><table class="hb-tbl"><thead><tr><th v-if="!files" class="w-10"><input type="checkbox" class="hb-check" :checked="pageAll" :disabled="!free.length" @change="tickPage" :aria-label="t('pick_page')"></th><th class="w-[32%]">{{ t('sort_name') }}</th><th>{{ t(files ? 'bench_result' : 'bench_what') }}</th><th>{{ t('sort_size') }}</th><th>{{ t('sort_state') }}</th><th></th></tr></thead>
    <tbody><tr v-for="(r, i) in rows" :key="r.id" :class="picked.has(r.id) ? 'is-sel' : ''" :data-row="r.id" :data-state="r.state"><td v-if="!files"><input type="checkbox" class="hb-check mt-1" :checked="picked.has(r.id)" :disabled="!can(r)" @click="tick(r, i, $event)" :aria-label="t('pick_film', r.name)"></td>
      <td class="max-w-0"><button type="button" class="block max-w-full text-left font-bold text-ink hover:text-accent-text truncate cursor-pointer" @click="open(r)">{{ r.name }}</button><div class="text-[11px] text-mute font-mono truncate">{{ r.dir }}</div></td>
      <td><tf-tool-what :r="r" :tool="this_" :only="only"></tf-tool-what></td>
      <td class="font-mono text-xs text-soft whitespace-nowrap">{{ size(r.size) }}<div class="text-mute text-[11px]">{{ len(r.duration) }}</div></td>
      <td class="min-w-[8.5rem]"><button v-if="r.job" type="button" class="hb-chip hb-chip-go" :class="chip(r).c" @click="reveal(r.job.id)">{{ chip(r).t }}<tf-ico n="chevron-right" c="w-3 h-3"></tf-ico></button><span v-else class="hb-chip" :class="chip(r).c">{{ chip(r).t }}</span><div v-if="r.why && !r.job" class="text-[11px] mt-1 leading-snug break-words" :class="r.state === 'check' ? 'text-warn-text' : 'text-mute'">{{ r.why }}</div></td>
      <td><tf-tool-acts :r="r" :tool="this_"></tf-tool-acts></td></tr></tbody></table></div>

  <div v-else-if="rows.length" class="space-y-2.5" data-tool-cards><div v-for="(r, i) in rows" :key="r.id" class="hb-card p-3.5 space-y-2.5" :class="picked.has(r.id) ? '!border-accent-hi' : ''" :data-row="r.id" :data-state="r.state">
      <div class="flex items-start gap-2.5"><input v-if="!files" type="checkbox" class="hb-check mt-1" :checked="picked.has(r.id)" :disabled="!can(r)" @click="tick(r, i, $event)" :aria-label="t('pick_film', r.name)"><button type="button" class="flex-1 min-w-0 text-left" @click="open(r)"><div class="font-bold text-sm text-ink break-words">{{ r.name }}</div><div class="text-[11px] text-mute font-mono truncate">{{ [r.dir, size(r.size), len(r.duration)].filter(Boolean).join(' · ') }}</div></button>
        <button v-if="r.job" type="button" class="hb-chip hb-chip-go" :class="chip(r).c" @click="reveal(r.job.id)">{{ chip(r).t }}<tf-ico n="chevron-right" c="w-3 h-3"></tf-ico></button><span v-else class="hb-chip" :class="chip(r).c">{{ chip(r).t }}</span></div>
      <tf-tool-what :r="r" :tool="this_" :only="only"></tf-tool-what><div v-if="r.why && !r.job" class="text-xs break-words" :class="r.state === 'check' ? 'text-warn-text' : 'text-mute'">{{ r.why }}</div><tf-tool-acts :r="r" :tool="this_" big></tf-tool-acts></div></div>
  <div v-if="rows.length && rows.length < total" class="text-center"><button type="button" class="hb-btn hb-btn-sec" @click="load(false, true)">{{ t('more_rows', num(rows.length), num(total)) }}</button></div>

  <div v-if="!files && many" class="h-24 sm:h-16"></div>
  <div v-if="!files && many" class="hb-dock is-wide" data-tool-dock><b class="text-strong text-sm w-full text-center sm:w-auto">{{ sel.length ? tn('selected', sel.length) : tn('bench_found', n.todo) }}</b><span class="hb-tb-sep hidden sm:block"></span>
    <div class="hb-seg" role="group" :aria-label="t('result_lbl')"><button type="button" :class="!over ? 'is-on' : ''" @click="set('over', false)" data-over="0">{{ t('res_new') }}</button><button type="button" :class="over ? 'is-on' : ''" @click="set('over', true)" data-over="1">{{ t('res_over') }}</button></div>
    <span v-if="header && !over" class="hidden sm:inline text-[11px] text-mute max-w-[22rem] leading-snug">{{ t('bench_header') }}</span><span v-if="readOnly" class="text-[11px] text-warn-text">{{ t('read_only_film') }}</span>
    <button type="button" class="hb-btn" :class="S.arm === 'tool' ? 'hb-btn-warn hb-pulse' : 'hb-btn-pri'" :disabled="busy || readOnly" @click="send(sel.length ? sel : null)" data-tool-send><tf-ico n="queue-add"></tf-ico>{{ S.arm === 'tool' ? tn('q_overwrite_n', many) : t('act_queue') }}</button>
    <tf-sq v-if="sel.length" icon="x" :label="t('unselect')" @click="sel = []"></tf-sq></div>

</div>`,
    created() { this.this_ = this; this.header = HEADER.includes(this.id); },
  };

  // what would be done with one film: labels, tracks to choose from, or what the check of the file said
  TF.parts['tf-tool-what'] = {
    props: { r: Object, tool: Object, only: Array },
    template: `<div class="min-w-0"><ul v-if="tool.files" class="space-y-1"><li v-for="(x, i) in r.health && r.health.texts || []" :key="i" class="text-xs leading-snug break-words" :class="tool.tone(x.level)">{{ x.text }}</li><li v-if="r.health && !r.health.texts.length" class="text-xs text-ok-text">{{ t('bench_whole_' + r.health.how) }}</li></ul>
      <div v-else-if="tool.byTrack" class="flex flex-wrap gap-1.5"><label v-for="x in r.tracks" :key="x.idx" class="hb-tag !h-auto min-h-[26px] !gap-1.5" :class="[tool.on(r, x) ? '!border-accent !text-accent-text' : '', x.can && !r.job ? 'cursor-pointer' : 'opacity-60']" :data-tip-text="x.title || undefined"><input type="checkbox" class="hb-check !w-3.5 !h-3.5" :checked="tool.on(r, x)" :disabled="!x.can || !!r.job" @change="tool.flip(r, x)" :data-track="x.idx"><span>{{ x.lang }} {{ x.label }}</span><span v-if="x.role" class="hb-tag-sub">{{ t(x.role === 'wrong' ? 'role_wrong' : 'role_' + x.role) }}</span></label></div>
      <tf-found v-else :f="r.found" :only="only"></tf-found>
      <div v-for="(p, i) in r.proposals" :key="'p' + i" class="text-[11px] text-warn-text mt-1">{{ t('core_plays', p.text) }}</div></div>`,
  };
  TF.parts['tf-tool-acts'] = {
    props: { r: Object, tool: Object, big: Boolean },
    template: `<div class="flex gap-1.5 justify-end" :class="big ? 'hb-touch' : ''"><tf-sq v-if="tool.can(r)" icon="queue-add" :label="t('act_queue')" :armed="'tool' + r.id" :question="t('q_overwrite')" :disabled="tool.busy || tool.readOnly" class="hb-sq-pri" @click="tool.send([r.id])" size="w-5 h-5" data-row-send></tf-sq>
      <tf-sq v-else-if="!r.job && r.state === 'check' && tool.id === 'text'" icon="eye" :label="t('rd_open')" class="hb-sq-warn" @click="tool.words(r)" size="w-5 h-5"></tf-sq>
      <tf-sq v-else-if="!r.job && r.state === 'check' && tool.id === 'sync'" icon="play" :label="t('act_listen')" class="hb-sq-warn" @click="tool.open(r)" size="w-5 h-5"></tf-sq>
      <tf-sq v-else-if="!r.job && r.state === 'check' && tool.id === 'dts'" icon="eye" :label="t('act_look')" class="hb-sq-warn" @click="tool.open(r)" size="w-5 h-5"></tf-sq>
      <tf-sq icon="info" :label="t('act_detail')" class="text-accent-text" @click="tool.open(r)" size="w-5 h-5"></tf-sq></div>`,
  };
})();
