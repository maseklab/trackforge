// Dubbing: films that get a dub from another file. The list; one film is in dub.js.
(() => {
  const { t, tn, api, toast, fmt } = TF;
  const PILLS = [['all', ''], ['ready', 'ok'], ['check', 'warn'], ['measuring', 'accent'], ['queue', 'accent'], ['done', ''], ['error', 'bad']];
  const ALWAYS = ['all', 'ready', 'check'];
  const OF = { reading: 'measuring', measuring: 'measuring', pairing: 'measuring', new: 'check', lone: 'check', queued: 'queue', running: 'queue' };
  const keep = Vue.reactive({ state: 'all', q: '', searching: false, sel: [], shut: {} });
  TF.dubState = f => {
    if (f.job && f.job.status === 'ERROR' && f.state !== 'done') return 'error';
    return OF[f.state] || f.state;
  };
  TF.dubChip = f => {
    const s = TF.dubState(f);
    if (f.state === 'running') return { c: 'hb-chip-run', t: t('st_making') };
    if (f.state === 'pairing') return { c: 'hb-chip-accent', t: t('dst_pairing') };
    if (f.state === 'reading') return { c: 'hb-chip-accent', t: t(f.work ? 'dst_reading' : 'dst_waits') };
    if (f.state === 'measuring') return { c: 'hb-chip-accent', t: t(!f.work ? 'dst_waits' : f.why_code === 'listen' ? 'dst_listening' : f.why_code === 'fit' ? 'dst_fitting' : 'dst_measuring') };
    return { ready: { c: 'hb-chip-ok', t: t('dst_ready') }, check: { c: 'hb-chip-warn', t: t('st_check') }, queue: { c: 'hb-chip-accent', t: t('st_queue') }, done: { c: 'hb-chip-ok', t: t('dst_done') },
      error: { c: 'hb-chip-bad', t: t('st_error') } }[s] || { c: '', t: s };
  };

  // audio and subtitles of the result: what comes from the second film is blue
  TF.parts['tf-dub-tracks'] = {
    props: { f: Object },
    template: `<div class="flex flex-wrap gap-1.5"><span v-for="(a, i) in f.audio" :key="'a' + i" class="hb-tag" :class="a.src ? '!border-accent !text-accent-text' : ''" :data-tip-text="t(a.src ? 'tip_from_dub' : 'tip_from_good')"><tf-ico n="audio" c="w-3 h-3"></tf-ico><span>{{ a.lang }} {{ a.label }}</span></span>
      <span v-for="(a, i) in f.subs" :key="'s' + i" class="hb-tag" :class="a.src ? '!border-accent !text-accent-text' : ''" :data-tip-text="t(a.src ? 'tip_from_dub' : 'tip_from_good')"><span>{{ a.lang }} {{ a.label }}</span><span v-if="a.forced" class="hb-tag-sub">{{ t('fl_forced') }}</span></span></div>`,
  };
  TF.parts['tf-work'] = {
    props: { w: Object },
    template: `<div v-if="w" class="space-y-1 min-w-[9rem]"><div class="hb-bar !h-1.5"><i class="is-check" :style="{ width: Math.max(2, w.progress) + '%' }"></i></div><div class="text-[11px] text-mute leading-snug">{{ Math.round(w.progress) }} %<template v-if="w.step"> · {{ w.step }}</template><template v-if="w.eta"> · {{ t('eta', dur(w.eta)) }}</template></div></div>`,
  };

  // the window for a new film or a new series
  TF.parts['tf-dub-add'] = {
    props: { start: { default: 'film' } },
    emits: ['close', 'added'],
    mixins: [TF.layer],
    // start: film | series | hand (the delay will be set by hand, nothing is measured) | tracks (one film, its tracks)
    data() {
      const good = this.start === 'series' ? '' : TF.dubGood || '';                      // the film that was chosen on the page Tools
      TF.dubGood = '';
      return { mode: this.start === 'series' ? 'series' : 'film', good, dub: '', step: good && this.start !== 'tracks' ? 2 : 1, busy: false, n: { good: 0, dub: 0 } };
    },
    computed: {
      series() { return this.mode === 'series'; },
      hand() { return this.start === 'hand'; },
      solo() { return this.start === 'tracks'; },
      can() { return !!this.good && (!this.series && !this.hand || !!this.dub) && this.good !== this.dub && !this.busy; },
      title() { return t(this.hand ? 'tool_hand' : this.solo ? 'tool_tracks' : 'dub_add'); },
    },
    watch: { mode() { this.good = this.dub = ''; this.step = 1; } },
    methods: {
      name(p) { return p.split(/[\\/]/).pop(); },
      set(side, path) { this[side] = path; if (side === 'good' && !this.series && !this.solo && this.S.narrow) this.step = 2; },
      async add() {
        this.busy = true;
        const r = await api(this.series ? '/api/dubs/series' : '/api/dubs', { good: this.good, dub: this.dub, hand: this.hand });
        this.busy = false;
        if (!r.ok) return toast(t('err_' + (r.data.detail || 'unknown')), 'warn');
        if (this.series) toast(t('dub_series_added', r.data.paired, r.data.films), r.data.paired === r.data.films ? 'info' : 'warn');
        this.$emit('added', r.data); TF.poll();
        if (this.hand || this.solo) TF.go('dubs', String(r.data.id));
      },
    },
    template: `
<div class="hb-modal-ov" role="dialog" aria-modal="true"><div class="hb-card hb-modal max-w-6xl space-y-3" data-dub-add>
  <div class="hb-modal-head flex items-center gap-3 flex-wrap"><div class="text-base font-black text-strong">{{ title }}</div><div v-if="!hand && !solo" class="hb-seg"><button v-for="m in ['film', 'series']" :key="m" type="button" :class="mode === m ? 'is-on' : ''" @click="mode = m" :data-mode="m">{{ t('dub_mode_' + m) }}</button></div><tf-sq class="ml-auto" icon="x" :label="t('close')" @click="$emit('close')"></tf-sq></div>
  <div v-if="S.narrow && !solo" class="hb-seg w-full"><button v-for="n in 2" :key="n" type="button" class="flex-1" :class="step === n ? 'is-on' : ''" @click="step = n">{{ n }}. {{ t(n === 1 ? 'dub_good_s' : 'dub_bad_s') }}</button></div>
  <div class="grid grid-cols-[minmax(0,1fr)] gap-3" :class="solo ? '' : 'md:grid-cols-2'" :key="mode">
    <tf-pick v-show="solo || !S.narrow || step === 1" :kind="series ? 'dir' : 'video'" side="good" :title="t(series ? 'dub_good_dir' : solo ? 'dub_solo' : 'dub_good')" :hint="t(series ? 'dub_good_dir_h' : solo ? 'dub_solo_h' : 'dub_good_h')" :value="good" @pick="p => set('good', p)"><span v-if="!solo" class="hb-badge hb-badge-accent">1</span></tf-pick>
    <tf-pick v-if="!solo" v-show="!S.narrow || step === 2" :kind="series ? 'dir' : 'video'" side="dub" :title="t(series ? 'dub_bad_dir' : 'dub_bad')" :hint="t(series ? 'dub_bad_dir_h' : 'dub_bad_h')" :value="dub" @pick="p => set('dub', p)"><span class="hb-badge hb-badge-accent">2</span></tf-pick></div>
  <div class="hb-modal-foot flex items-center gap-3 flex-wrap"><div class="flex-1 min-w-[14rem] text-xs space-y-1"><div class="truncate"><span v-if="!solo" class="text-mute">1.</span> <b v-if="good" class="text-ink">{{ name(good) }}</b><span v-else class="text-faint">{{ t('dub_not_chosen') }}</span></div>
      <div v-if="!solo" class="truncate"><span class="text-mute">2.</span> <b v-if="dub" class="text-ink">{{ name(dub) }}</b><button v-if="dub && !series" type="button" class="hb-link ml-2" @click="dub = ''">{{ t('dub_drop') }}</button><span v-if="!dub" class="text-faint">{{ t(good && !series && !hand ? 'dub_no_second' : 'dub_not_chosen') }}</span></div></div>
    <button type="button" class="hb-btn hb-btn-sec" @click="$emit('close')">{{ t('close') }}</button><button type="button" class="hb-btn hb-btn-pri" :disabled="!can" @click="add" data-dub-add-yes><tf-ico n="plus"></tf-ico>{{ t(series ? 'dub_add_series' : dub || !good ? 'dub_add_film' : 'dub_add_single') }}</button></div>
</div></div>`,
  };

  TF.pages.dubs = {
    data: () => ({ k: keep, films: [], groups: [], loaded: false, add: '', find: false, busy: false, subsFor: 0 }),
    computed: {
      one() { return Number(this.S.sub) || 0; },
      pills() {
        const n = { all: this.films.length };
        for (const f of this.films) { const s = TF.dubState(f); n[s] = (n[s] || 0) + 1; }
        return PILLS.filter(([id]) => ALWAYS.includes(id) || n[id]).map(([id, tone]) => ({ id, tone: n[id] ? tone : '', n: n[id] || 0 }));
      },
      shown() {
        const words = this.k.q.toLowerCase().split(/\s+/).filter(Boolean);
        return this.films.filter(f => (this.k.state === 'all' || TF.dubState(f) === this.k.state) && words.every(w => (f.good + ' ' + f.dub).toLowerCase().includes(w)));
      },
      blocks() {
        const out = [], by = Object.fromEntries(this.groups.map(g => [g.id, g]));
        for (const g of this.groups) { const rows = this.shown.filter(f => f.group === g.id); if (rows.length) out.push({ g, rows }); }
        const alone = this.shown.filter(f => !by[f.group]).reverse();
        return alone.length ? [{ g: null, rows: alone }, ...out] : out;
      },
      free() { return this.shown.filter(f => f.state !== 'running'); },
      picked() { return new Set(this.k.sel); },
      sel() { return this.films.filter(f => this.picked.has(f.id)); },
      selReady() { return this.sel.filter(f => f.state === 'ready').length; },
      selCheck() { return this.sel.filter(f => TF.dubState(f) === 'check' && ['unverified', 'optical', 'unsure', 'captions'].includes(f.why_code)).length; },
    },
    watch: { 'S.revs.dubs'() { this.load(); }, one(v) { if (!v) this.load(); }, 'S.sub'() { this.asked(); } },
    mounted() { this.asked(); this.load(); this.timer = setInterval(() => { if (!this.one && (this.groups.some(g => g.want) || this.films.some(f => f.work || ['reading', 'measuring'].includes(f.state)))) this.load(); }, 1500); },
    beforeUnmount() { clearInterval(this.timer); },
    methods: {
      chip: f => TF.dubChip(f),
      async load() {
        if (this.one) return;
        const r = await api('/api/dubs');
        if (!r.ok) return;
        this.films = r.data.films; this.groups = r.data.groups; this.loaded = true;
        const ids = new Set(this.films.map(f => f.id));
        this.k.sel = this.k.sel.filter(i => ids.has(i));
      },
      // from the page Tools: the window for what its card says
      asked() {
        const w = this.S.sub;
        if (!['film', 'series', 'hand', 'tracks', 'find'].includes(w)) return;
        TF.go('dubs', '', true);
        if (w === 'find') this.find = true; else this.add = w;
      },
      open(f) { TF.go('dubs', String(f.id)); },
      toggle(f) { this.k.sel = this.picked.has(f.id) ? this.k.sel.filter(i => i !== f.id) : [...this.k.sel, f.id]; },
      pickAll(rows) { const ids = rows.filter(f => this.free.includes(f)).map(f => f.id), all = ids.every(i => this.picked.has(i)); this.k.sel = all ? this.k.sel.filter(i => !ids.includes(i)) : [...new Set([...this.k.sel, ...ids])]; },
      async act(ids, action, confirm) {
        if (this.busy || !ids.length) return;
        this.busy = true;
        const r = await api('/api/dubs/action', { ids, action, confirm: !!confirm });
        this.busy = false;
        if (!r.ok) return TF.fail(r);
        if (action === 'queue') TF.dubQueued(r.data);
        if (action === 'delete' || action === 'queue') this.k.sel = this.k.sel.filter(i => !ids.includes(i));
        this.load(); TF.poll();
      },
      del(ids, key) { if (TF.confirmed(key)) this.act(ids, 'delete'); },
      async pair(g, action) {
        const r = await api(`/api/dubs/series/${g.id}`, { action });
        if (!r.ok) toast(t('err_' + (r.data.detail || 'unknown')), 'warn');
        this.load(); TF.poll();
      },
      async subtitles(path) {
        const g = this.subsFor; this.subsFor = 0;
        const r = await api(`/api/dubs/series/${g}/subtitles`, { path });
        if (!r.ok) return toast(t('err_' + (r.data.detail || 'unknown')), 'warn');
        toast(tn('sub_series', r.data.films, r.data.files)); this.load(); TF.poll();
      },
      added(r) { this.add = ''; this.k.state = 'all'; this.load(); },
      second(f) { return f.own ? t('own_row') : f.dub_name || t(['lone', 'pairing'].includes(f.state) ? 'dub_lone' : 'dub_none'); },
      line(f) { return f.error || (f.job && f.job.reason) || f.text || f.why; },
      ready(rows) { return rows.filter(f => f.state === 'ready').map(f => f.id); },
    },
    template: `
<tf-dub v-if="one" :id="one" :key="one"></tf-dub>
<div v-else class="space-y-3.5" data-dubs>
  <div class="hb-card hb-tab-head"><div class="flex items-center gap-1.5 flex-wrap"><span class="hb-eyebrow mr-1 w-full sm:w-auto">{{ t('state_lbl') }}</span>
    <div class="hb-states"><button v-for="p in pills" :key="p.id" type="button" class="hb-pill" :class="[p.tone ? 'hb-pill-' + p.tone : '', k.state === p.id ? 'is-on' : '']" :data-pill="p.id" @click="k.state = p.id"><span class="hb-pill-l">{{ t('dpl_' + p.id) }}<span class="hb-pill-sep">:</span></span><span class="hb-pill-n">{{ num(p.n) }}</span></button></div>
    <div class="flex items-center gap-2 ml-auto pt-1 sm:pt-0 flex-wrap justify-end"><input v-if="k.searching || k.q" v-model.trim="k.q" type="search" class="hb-field w-40 sm:w-56" :placeholder="t('search_film')" autofocus><tf-sq icon="search" :label="t('search')" :class="k.searching || k.q ? 'is-on' : ''" @click="k.searching = !k.searching; k.searching || (k.q = '')"></tf-sq>
      <tf-sq icon="cog" :label="t('dub_settings')" @click="go('settings', 'dubs')"></tf-sq><span class="hb-tb-sep"></span>
      <button type="button" class="hb-btn-sq hb-sq-main hb-sq-pri" :disabled="!S.tools.ready" @click="add = 'film'" data-add-film><tf-ico n="plus"></tf-ico><span>{{ t('dub_btn_film') }}</span></button><button type="button" class="hb-btn-sq hb-sq-main" :disabled="!S.tools.ready" @click="add = 'series'" data-add-series><tf-ico n="stack"></tf-ico><span>{{ t('dub_btn_series') }}</span></button><button type="button" class="hb-btn-sq hb-sq-main" @click="find = true" data-find-open><tf-ico n="search"></tf-ico><span>{{ t('dub_btn_find') }}</span></button></div></div></div>

  <div v-if="loaded && !films.length" class="hb-card p-6 sm:p-10 space-y-6" data-dubs-empty><div class="text-center space-y-2"><div class="text-lg font-black text-strong">{{ t('dub_empty') }}</div><p class="text-sm text-mute max-w-2xl mx-auto leading-relaxed">{{ t('dub_empty_text') }}</p></div>
    <ol class="grid sm:grid-cols-3 gap-3 max-w-4xl mx-auto"><li v-for="n in 3" :key="n" class="hb-well p-4 space-y-1.5"><div class="flex items-center gap-2"><span class="hb-badge hb-badge-accent">{{ n }}</span><b class="text-sm text-ink">{{ t('dub_how' + n) }}</b></div><p class="hb-help">{{ t('dub_how' + n + '_d') }}</p></li></ol>
    <div class="flex justify-center gap-2 flex-wrap"><button type="button" class="hb-btn hb-btn-pri" :disabled="!S.tools.ready" @click="add = 'film'"><tf-ico n="plus"></tf-ico>{{ t('dub_btn_film') }}</button><button type="button" class="hb-btn hb-btn-sec" :disabled="!S.tools.ready" @click="add = 'series'"><tf-ico n="stack"></tf-ico>{{ t('dub_btn_series') }}</button><button type="button" class="hb-btn hb-btn-sec" @click="find = true"><tf-ico n="search"></tf-ico>{{ t('dub_btn_find') }}</button><button type="button" class="hb-btn hb-btn-ghost" @click="go('tools')">{{ t('dub_to_tools') }}</button><button type="button" class="hb-btn hb-btn-ghost" @click="go('library')">{{ t('dub_to_library') }}</button></div></div>
  <tf-state v-else-if="loaded && !shown.length" icon="check" :title="t('nothing_filter')" text=""></tf-state>

  <div v-for="b in blocks" :key="b.g ? b.g.id : 0" class="hb-card" :data-group="b.g ? b.g.id : 0">
    <div v-if="b.g" class="flex items-center gap-2.5 px-3.5 py-3 border-b border-line flex-wrap"><input type="checkbox" class="hb-check" :checked="b.rows.every(f => picked.has(f.id))" @change="pickAll(b.rows)" :aria-label="t('pick_page')"><button type="button" class="flex items-center gap-2 min-w-0 cursor-pointer" @click="k.shut[b.g.id] = !k.shut[b.g.id]" :aria-expanded="!k.shut[b.g.id]"><tf-ico :n="k.shut[b.g.id] ? 'chevron-right' : 'chevron-down'" class="text-mute"></tf-ico><span class="hb-title truncate">{{ b.g.name }}</span></button><span class="hb-chip">{{ tn('episodes', b.rows.length) }}</span>
      <span v-if="b.g.spare.length" class="hb-dev" :data-tip-text="t('dub_spare_tip', b.g.spare.map(x => x.name).slice(0, 12).join(', '))">{{ tn('dub_spare', b.g.spare.length) }}</span>
      <template v-if="b.g.want"><tf-work v-if="b.g.work" :w="b.g.work" class="w-56"></tf-work><span v-else class="hb-chip hb-chip-accent">{{ t('dst_waits') }}</span><tf-sq icon="stop-sign" :label="t('dub_stop')" class="hb-sq-stop" @click="pair(b.g, 'stop')"></tf-sq></template>
      <template v-else-if="b.g.lone"><button type="button" class="hb-btn hb-btn-sec" :disabled="busy || !S.tools.ready" @click="pair(b.g, 'pair')" :data-tip-text="t('dub_pair_tip')" data-pair-sound><tf-ico n="audio"></tf-ico>{{ tn('dub_pair', b.g.lone) }}<span class="hb-tag">ALFA</span></button><span v-if="b.g.error" class="text-xs text-warn-text">{{ b.g.error === 'none' ? t('dub_pair_none') : b.g.error }}</span></template>
      <div class="ml-auto flex gap-2"><button v-if="ready(b.rows).length" type="button" class="hb-btn hb-btn-pri" :disabled="busy" @click="act(ready(b.rows), 'queue')"><tf-ico n="queue-add"></tf-ico>{{ t('dub_queue_ready', ready(b.rows).length) }}</button><tf-sq icon="doc" :label="t('sub_series_btn')" @click="subsFor = b.g.id" data-series-subs></tf-sq><tf-sq icon="trash" :label="t('dub_remove_series')" :armed="'grp' + b.g.id" :question="t('dub_q_remove')" class="hb-sq-danger" @click="del(b.rows.map(f => f.id), 'grp' + b.g.id)"></tf-sq></div></div>
    <div v-show="!b.g || !k.shut[b.g.id]" class="divide-y divide-line">
      <div v-for="f in b.rows" :key="f.id" class="p-3.5 grid gap-x-4 gap-y-2.5 md:grid-cols-[1.25rem_minmax(0,1.35fr)_minmax(0,1fr)_minmax(0,1.1fr)_7.25rem] items-start" :class="picked.has(f.id) ? 'bg-accent-tint/25' : ''" :data-dub="f.id" :data-state="f.state">
        <input type="checkbox" class="hb-check mt-1 hidden md:block" :checked="picked.has(f.id)" :disabled="f.state === 'running'" @change="toggle(f)" :aria-label="t('pick_film', f.name)">
        <div class="min-w-0 flex gap-2.5"><input type="checkbox" class="hb-check mt-1 md:hidden" :checked="picked.has(f.id)" :disabled="f.state === 'running'" @change="toggle(f)" :aria-label="t('pick_film', f.name)"><div class="min-w-0"><button type="button" class="block max-w-full text-left font-bold text-sm text-ink hover:text-accent-text break-words cursor-pointer" @click="open(f)">{{ f.name }}</button><div class="text-xs mt-0.5 flex items-start gap-1.5 min-w-0" :class="f.dub_name ? 'text-soft' : 'text-mute'"><tf-ico v-if="f.dub_name" n="plus" c="w-3 h-3" class="text-accent-text mt-0.5"></tf-ico><span class="break-words min-w-0">{{ second(f) }}</span></div></div></div>
        <tf-dub-tracks :f="f"></tf-dub-tracks>
        <div class="min-w-0 space-y-1.5"><div class="flex flex-wrap gap-1.5"><button v-if="f.job && ['queued', 'running'].includes(f.state)" type="button" class="hb-chip hb-chip-go" :class="chip(f).c" @click="reveal(f.job.id)">{{ chip(f).t }}<tf-ico n="chevron-right" c="w-3 h-3"></tf-ico></button><span v-else class="hb-chip" :class="chip(f).c">{{ chip(f).t }}</span>
          <span v-if="f.parts > 1" class="hb-dev is-info" :data-tip-text="t('dub_parts_tip')">{{ tn('dub_parts', f.parts) }}</span><span v-if="f.repaired" class="hb-dev is-info" :data-tip-text="t('dub_repaired_tip')">{{ t('dub_repaired') }}</span><span v-if="f.best" class="hb-dev is-info" :data-tip-text="t('dub_best_tip')" data-best>{{ t('dub_best') }}</span><span v-if="f.poor" class="hb-dev" :data-tip-text="f.poor">{{ t('dub_poor') }}</span><span v-if="f.why_code === 'manual'" class="hb-dev is-info">{{ t('dub_manual') }}</span><span v-if="f.in_place" class="hb-dev">{{ t('res_over_s') }}</span><span v-if="f.by" class="hb-dev is-info" :data-tip-text="t('by_tip', f.by)" data-by><tf-ico n="key" c="w-3 h-3"></tf-ico>{{ f.by }}</span></div>
          <tf-work v-if="f.work" :w="f.work"></tf-work><div v-else class="text-xs leading-snug break-words" :class="f.error || (f.job && f.job.reason) ? 'text-bad-text' : chip(f).c === 'hb-chip-warn' ? 'text-warn-text' : 'text-mute'">{{ line(f) }}</div><div v-if="f.out" class="text-[11px] text-mute font-mono break-all">{{ f.out }}</div></div>
        <div class="flex gap-1.5 justify-end" :class="S.narrow ? 'hb-touch' : ''"><tf-sq v-if="f.state === 'ready'" icon="queue-add" :label="t('act_queue')" class="hb-sq-pri" :disabled="busy" @click="act([f.id], 'queue')" size="w-5 h-5" data-row-queue></tf-sq><tf-sq v-if="f.work || ['reading', 'measuring'].includes(f.state)" icon="stop-sign" :label="t('dub_stop')" class="hb-sq-stop" @click="act([f.id], 'stop')"></tf-sq>
          <tf-sq icon="pencil" :label="t('dub_open')" class="text-accent-text" @click="open(f)" size="w-5 h-5" data-row-open></tf-sq><tf-sq v-if="!['queued', 'running'].includes(f.state)" icon="trash" :label="t('dub_remove')" :armed="'dub' + f.id" :question="t('dub_q_remove')" class="hb-sq-danger" @click="del([f.id], 'dub' + f.id)"></tf-sq></div>
      </div></div></div>
  <div v-if="k.sel.length" class="h-28 sm:h-16"></div>
  <div v-if="k.sel.length" class="hb-dock" data-dub-dock><b class="text-strong text-sm">{{ tn('selected', k.sel.length) }}</b><span class="hb-tb-sep hidden sm:block"></span>
    <button v-if="selReady" type="button" class="hb-btn hb-btn-pri" :disabled="busy" @click="act(k.sel, 'queue')"><tf-ico n="queue-add"></tf-ico>{{ t('dub_queue_ready', selReady) }}</button>
    <button v-if="selCheck" type="button" class="hb-btn" :class="S.arm === 'force' ? 'hb-btn-warn hb-pulse' : 'hb-btn-sec'" :disabled="busy" @click="TFconfirmed('force') && act(k.sel, 'queue', true)">{{ S.arm === 'force' ? t('dub_q_force') : t('dub_force_n', selCheck) }}</button>
    <tf-sq icon="refresh" :label="t('dub_measure_again')" @click="act(k.sel, 'measure')"></tf-sq><tf-sq icon="trash" :label="t('dub_remove')" armed="seldel" :question="t('dub_q_remove')" class="hb-sq-danger" @click="del(k.sel, 'seldel')"></tf-sq><tf-sq icon="x" :label="t('unselect')" @click="k.sel = []"></tf-sq></div>
  <tf-find v-if="find" @close="find = false" @added="find = false; added()"></tf-find>
  <tf-dub-add v-if="add" :start="add" @close="add = ''" @added="added"></tf-dub-add>
  <tf-pick-win v-if="subsFor" kind="dir" side="track" :title="t('sub_series_btn')" :hint="t('sub_series_h')" :yes="t('pick_this_dir')" @done="subtitles" @close="subsFor = 0"></tf-pick-win>
</div>`,
    created() { this.TFconfirmed = TF.confirmed; },
  };
  // the answer of "into the queue", the same from the list and from one film
  TF.dubQueued = r => {
    if (r.added) toast(tn('toast_queued', r.added));
    for (const [why, n] of Object.entries(r.skipped || {})) toast(t('dub_skip_' + why, n), 'warn');
  };
})();
