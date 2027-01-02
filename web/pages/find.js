// Dubbing → Find a dub: films of the library without a dub and files in the connected folders that may have it.
(() => {
  const { t, tn, api, toast, fmt } = TF;
  const keep = Vue.reactive({ folders: null, ears: true, guess: false });
  TF.parts['tf-find'] = {
    emits: ['close', 'added'],
    mixins: [TF.layer],
    data: () => ({ k: keep, d: { search: {}, films: [], folders: [], langs: [], without: 0 }, loaded: false, sel: {}, busy: false, q: '', shown: 60 }),
    computed: {
      s() { return this.d.search || {}; },
      picked() { const all = this.d.folders, own = this.k.folders; return own || (all.some(f => f.source) ? all.filter(f => f.source) : all).map(f => f.name); },
      sure() { return this.d.films.filter(f => f.files.some(x => x.level !== 'maybe')); },
      guess() { return this.d.films.filter(f => !f.files.some(x => x.level !== 'maybe')); },
      rows() {
        const w = this.q.toLowerCase().split(/\s+/).filter(Boolean);
        return (this.k.guess ? this.guess : this.sure).filter(f => w.every(x => (f.film + ' ' + f.files.map(y => y.file).join(' ')).toLowerCase().includes(x)));
      },
      langs() { return this.d.langs.map(TF.langName).join(', '); },
      ids() { return Object.entries(this.sel).filter(x => x[1]).map(x => Number(x[0])); },
      phase() {
        const s = this.s;
        if (s.phase === 'read') return t('find_read', fmt.num(s.done), fmt.num(s.total));
        return s.phase ? t('find_phase_' + s.phase) : '';
      },
      result() { const s = this.s; return s.error ? s.error : s.finished && !s.running ? t(s.stopped ? 'find_stopped' : 'find_result', tn('films', s.found), tn('films', s.films), tn('files', s.files)) : ''; },
    },
    watch: { 'S.revs.dubs'() { this.load(); } },
    mounted() { this.load(); this.timer = setInterval(() => { if (this.s.running) this.load(); }, 1200); },
    beforeUnmount() { clearInterval(this.timer); },
    methods: {
      async load() {
        const r = await api('/api/find');
        if (!r.ok) return;
        const was = new Set(this.d.films.flatMap(f => f.files.map(x => x.id)));
        this.d = r.data; this.loaded = true;
        // the best file of every film is chosen in advance, as long as it is more than a guess
        for (const f of this.d.films) { const b = f.files.find(x => x.level !== 'maybe'); if (b && !was.has(b.id) && !f.files.some(x => x.state)) this.sel[b.id] = true; }
        const ids = new Set(this.d.films.flatMap(f => f.files.filter(x => !x.state).map(x => x.id)));
        for (const i of Object.keys(this.sel)) if (!ids.has(Number(i))) delete this.sel[i];
      },
      folder(n) { const p = this.picked; this.k.folders = p.includes(n) ? p.filter(x => x !== n) : [...p, n]; },
      async go_(action) {
        const r = await api('/api/find', action === 'start' ? { action, folders: this.picked, ears: this.k.ears } : { action });
        if (!r.ok) toast(t('err_' + (r.data.detail || 'unknown')), 'warn');
        if (action === 'start') { this.sel = {}; this.d.films = []; }
        this.load();
      },
      async add() {
        this.busy = true;
        const r = await api('/api/find', { action: 'add', ids: this.ids });
        this.busy = false;
        if (!r.ok) return toast(t('toast_failed'), 'error');
        toast(tn('find_added', r.data.added)); this.sel = {};
        this.$emit('added', r.data); TF.poll();
      },
      all() { const some = this.rows.map(f => f.files.find(x => !x.state)).filter(Boolean), on = some.every(x => this.sel[x.id]); for (const x of some) this.sel[x.id] = !on; },
      why(x) {
        const out = [];
        if (x.level === 'heard') out.push({ t: t('find_heard'), c: 'hb-chip-ok' });
        if (x.title >= 0.6) out.push({ t: t('find_title'), c: 'hb-chip-accent' });
        if (x.episode) out.push({ t: t('find_episode'), c: 'hb-chip-accent' });
        if (x.year) out.push({ t: t('find_year'), c: '' });
        if (x.year === false) out.push({ t: t('find_year_not'), c: 'hb-chip-warn' });
        if (x.length !== null && x.length !== undefined) out.push(x.length <= 0.012 ? { t: t('find_length'), c: '' } : { t: t('find_length_not', Math.round(x.length * 100)), c: x.length > 0.06 ? 'hb-chip-warn' : '' });
        return out;
      },
    },
    template: `
<div class="hb-modal-ov" role="dialog" aria-modal="true"><div class="hb-card hb-modal max-w-5xl space-y-3.5" data-find>
  <div class="hb-modal-head flex items-start gap-3"><div class="flex-1 min-w-0"><div class="text-base font-black text-strong flex items-center gap-2">{{ t('find_title_w') }}<span class="hb-tag">ALFA</span></div><p class="hb-help mt-0.5">{{ t('find_text') }}</p></div><tf-sq icon="x" :label="t('close')" @click="$emit('close')"></tf-sq></div>
  <div v-if="loaded && !d.langs.length" class="hb-well !border-warn p-3.5 flex items-center gap-3 flex-wrap text-sm text-warn-text"><span class="flex-1 min-w-[14rem]">{{ t('find_no_langs') }}</span><button type="button" class="hb-btn hb-btn-sec" @click="$emit('close'); go('settings', 'dubs')">{{ t('dub_settings') }}</button></div>
  <div v-else class="hb-well p-3.5 space-y-3"><div class="text-sm text-ink">{{ t('find_without', tn('films', d.without), langs) }}</div>
    <div class="flex gap-2 flex-wrap items-center"><span class="hb-eyebrow">{{ t('find_where') }}</span><button v-for="f in d.folders" :key="f.name" type="button" class="hb-chip !h-7 cursor-pointer" :class="picked.includes(f.name) ? 'hb-chip-accent' : 'opacity-60'" :aria-pressed="picked.includes(f.name)" :disabled="s.running" @click="folder(f.name)" :data-find-folder="f.name"><tf-ico :n="f.source ? 'download' : 'folder'" c="w-3.5 h-3.5"></tf-ico>{{ f.name }}</button></div>
    <tf-sw :on="k.ears" :label="t('find_ears')" k="find_ears_h" @set="k.ears = $event"></tf-sw>
    <div class="flex items-center gap-3 flex-wrap"><button v-if="!s.running" type="button" class="hb-btn hb-btn-pri" :disabled="!picked.length || !S.tools.ready || !d.without" @click="go_('start')" data-find-start><tf-ico n="search"></tf-ico>{{ t('find_start') }}</button><button v-else type="button" class="hb-btn hb-btn-sec" @click="go_('stop')"><tf-ico n="stop-sign"></tf-ico>{{ t('dub_stop') }}</button>
      <span v-if="s.running" class="text-xs text-accent-text">{{ phase }}</span><tf-work v-if="s.work" :w="s.work" class="w-60"></tf-work><span v-if="!s.running && result" class="text-xs" :class="s.error ? 'text-bad-text' : 'text-mute'" data-find-result>{{ result }}</span></div></div>
  <template v-if="d.films.length"><div class="flex items-center gap-2 flex-wrap"><div class="hb-seg"><button type="button" :class="k.guess ? '' : 'is-on'" @click="k.guess = false" data-find-sure>{{ t('find_sure') }} ({{ num(sure.length) }})</button><button type="button" :class="k.guess ? 'is-on' : ''" @click="k.guess = true" data-find-guess>{{ t('find_guess') }} ({{ num(guess.length) }})</button></div><button v-if="rows.length" type="button" class="hb-link text-xs" @click="all">{{ t('find_all') }}</button><input v-if="d.films.length > 12" v-model.trim="q" type="search" class="hb-field w-44 ml-auto" :placeholder="t('search_film')"></div>
    <p v-if="k.guess" class="hb-help">{{ t('find_guess_h') }}</p>
    <div class="divide-y divide-line hb-well"><div v-for="f in rows.slice(0, shown)" :key="f.film" class="p-3 space-y-2" :data-find-film="f.name"><div class="min-w-0"><b class="text-sm text-ink break-words">{{ f.name }}</b><div class="text-[11px] text-faint break-all">{{ f.folder }}</div></div>
        <label v-for="x in f.files" :key="x.id" class="flex items-start gap-2.5 cursor-pointer" :class="x.state ? 'opacity-60' : ''"><input type="checkbox" class="hb-check mt-0.5" v-model="sel[x.id]" :disabled="!!x.state" :data-find-file="x.name"><span class="min-w-0 flex-1 space-y-1"><span class="block text-xs text-soft break-all">{{ x.file }}</span><span class="flex gap-1.5 flex-wrap"><span v-if="x.state" class="hb-chip hb-chip-ok">{{ t('find_state_added') }}</span><span v-for="w in why(x)" :key="w.t" class="hb-chip" :class="w.c">{{ w.t }}</span><span class="hb-chip font-mono">{{ len(x.duration) }}</span><span class="hb-chip font-mono">{{ size(x.size) }}</span></span></span></label></div>
      <div v-if="!rows.length" class="p-5 text-center text-sm text-mute">{{ t('nothing_filter') }}</div></div>
    <button v-if="rows.length > shown" type="button" class="hb-btn hb-btn-sec w-full" @click="shown += 120">{{ t('find_more', num(rows.length - shown)) }}</button></template>
  <div class="hb-modal-foot flex items-center justify-end gap-2 flex-wrap"><button type="button" class="hb-btn hb-btn-sec" @click="$emit('close')">{{ t('close') }}</button><button type="button" class="hb-btn hb-btn-pri" :disabled="!ids.length || busy" @click="add" data-find-add><tf-ico n="plus"></tf-ico>{{ tn('find_add', ids.length) }}</button></div>
</div></div>`,
  };
})();
