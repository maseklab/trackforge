// One film with a dub: the tracks of the result, how the films fit, samples, setting by hand, where the result goes.
(() => {
  const { t, tn, api, toast } = TF;
  const LANGS = ['cze', 'slo', 'eng', 'ger', 'fre', 'spa', 'ita', 'pol', 'hun', 'rus', 'jpn', 'und'];
  TF.parts['tf-dub'] = {
    props: { id: Number },
    data: () => ({ d: null, busy: 0, pend: false, win: '', manual: false, own: null, ownMap: null, err: false, listenOpen: false, caps: '' }),
    computed: {
      // what stands between this film and the queue is said at the top, with the way to what decides it
      look() { const d = this.d; return d.state === 'check' && !!d.sync && !this.locked && !['captions', 'no_audio', 'nothing_added'].includes(d.why_code); },
      kinds() { return this.d ? ['audio', 'subs'].map(k => ({ k, rows: this.d.plan.filter(e => e.kind === k) })) : []; },
      locked() { return this.d && ['running', 'reading'].includes(this.d.state); },
      chip() { return TF.dubChip(this.d); },
      can() { return this.d.state === 'ready'; },
      force() { return ['unverified', 'optical', 'unsure', 'captions'].includes(this.d.why_code) && this.d.state === 'check'; },
      places() {
        const s = this.d.sync; if (!s) return [];
        const dur = this.d.films[0].duration, out = [];
        for (const a of s.added) { for (const u of a.unsure || []) out.push({ t: Math.max(0, u.from - 1), why: t('place_unsure') }); for (const e of a.edits || []) if (Math.abs(e.ms) >= 80) out.push({ t: Math.max(0, e.t - 4), why: t('place_edit', e.ms) }); }
        for (const m of s.maps || []) for (const j of m.joins) if (j.ask) out.push({ t: Math.max(0, j.a - 4), why: t('map_ask') });
        for (const c of s.checks) for (const j of c.jumps || []) out.push({ t: Math.max(0, j.p / 100 * dur - 4), why: t('place_jump', j.ms) });
        return out.slice(0, 12);
      },
      nav() { const s = this.d.series; if (!s) return null; const i = s.films.indexOf(this.d.id); return { prev: s.films[i - 1], next: s.films[i + 1], n: i + 1, of: s.films.length }; },
      capsOf() { return this.caps && this.d ? this.d.plan.find(e => e.key === this.caps && e.fit && !['waiting', 'unreadable'].includes(e.fit.status)) : null; },
      dubTracks() { return this.d.films[1] ? this.d.films[1].audio : []; },
    },
    watch: { 'S.revs.dubs'() { if (!this.busy && !this.pend) this.load(); } },
    mounted() { this.load(); this.timer = setInterval(() => { if (this.d && !this.busy && !this.pend && ['reading', 'measuring', 'running', 'queued'].includes(this.d.state)) this.load(); }, 1500); },
    beforeUnmount() { clearInterval(this.timer); this.flush(); if (this.sorters) this.sorters.forEach(s => s.destroy()); },
    updated() { this.sortable(); },
    methods: {
      async load() {
        const r = await api('/api/dubs/' + this.id);
        if (this.busy || this.pend) return;
        if (!r.ok) { if (r.status === 404) TF.go('dubs', '', true); return; }
        if (!this.d && r.data.opts.hand && !r.data.sync) this.manual = true;
        this.d = r.data;
      },
      async post(body, path) {
        this.busy++;
        const r = await api(`/api/dubs/${this.id}${path || ''}`, body);
        this.busy--;
        if (!r.ok) { toast(t('err_' + (r.data.detail || 'unknown')), 'warn'); this.load(); return false; }
        if (r.data.id && !this.busy && !this.pend) this.d = r.data;
        TF.poll();
        return true;
      },
      // the page shows the change at once, the server gets the whole plan a moment later (several quick clicks = one request)
      planned(now) {
        clearTimeout(this.wait); this.pend = true;
        this.wait = setTimeout(() => this.flush(), now ? 0 : 450);
      },
      // what was changed and not sent yet, before anything is done with the film and before the page is left
      async flush() {
        clearTimeout(this.wait);
        if (!this.pend) return true;
        this.pend = false;
        return this.post({ plan: this.d.plan.map(e => ({ key: e.key, include: e.include, name: e.name, default: e.default, forced: e.forced, comment: e.comment, vi: e.vi, hi: e.hi, ...(e.file ? { delay_ms: e.delay_ms, lang: e.lang } : {}) })) });
      },
      flip(e, k) { if (this.locked) return; e[k] = !e[k]; this.planned(); },
      drop(e) { this.d.plan = this.d.plan.filter(x => x !== e); this.planned(true); },
      sortable() {
        if (this.locked || !this.d) return;
        this.sorters = (this.sorters || []).filter(s => { const ok = document.contains(s.el); if (!ok) s.destroy(); return ok; });
        for (const el of this.$el.querySelectorAll ? this.$el.querySelectorAll('[data-plan]') : []) {
          if (this.sorters.some(s => s.el === el)) continue;
          this.sorters.push(Sortable.create(el, { handle: '.hb-grip', animation: 150, ghostClass: 'sortable-ghost', draggable: '[data-key]', onEnd: e => {
            if (e.oldIndex === e.newIndex) return;
            const keys = [...el.querySelectorAll('[data-key]')].map(x => x.dataset.key), by = Object.fromEntries(this.d.plan.map(x => [x.key, x])), mine = new Set(keys);
            el.insertBefore(e.item, el.children[e.oldIndex + (e.oldIndex > e.newIndex ? 1 : 0)] || null);     // Vue draws the order itself
            const rows = keys.map(k => by[k]), rest = this.d.plan.filter(x => !mine.has(x.key));
            this.d.plan = el.dataset.plan === 'audio' ? [...rows, ...rest] : [...rest, ...rows];
            this.planned(true);
          } }));
        }
      },
      opts(o) { Object.assign(this.d.opts, o); return this.post({ opts: o }); },
      async act(action, confirm) {
        if (!await this.flush()) return;
        const r = await api('/api/dubs/action', { ids: [this.id], action, confirm: !!confirm });
        if (!r.ok) return TF.fail(r);
        if (action === 'queue') { TF.dubQueued(r.data); if (r.data.added) { const n = this.nav && this.nav.next; if (!n) TF.go('dubs'); else TF.go('dubs', String(n), true); } }
        if (action === 'delete') TF.go('dubs');
        TF.poll(); this.load();
      },
      queue() { if (this.force ? TF.confirmed('dubforce') : (!this.d.opts.in_place || TF.confirmed('dubforce'))) this.act('queue', this.force); },
      async handmade(v, verify) { if (await this.post({ manual: v })) { if (verify) this.act('verify'); else toast(t('toast_saved')); } },
      async remap(m, rows, verify) { if (await this.post({ map: rows, track: m.track, verify })) { this.ownMap = null; toast(t(verify ? 'map_saved_measuring' : 'toast_saved')); } },
      show(ref) { const e = this.$refs[ref]; if (e) e.scrollIntoView({ block: 'start', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' }); },
      async byHand() { this.manual = true; await this.$nextTick(); this.show('sync'); },
      hear(at) { const l = this.$refs.listen; if (!l) return; l.$el.scrollIntoView({ block: 'center', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' }); l.go(at); },
      async refit(e, by, pins) { if (await this.post({ key: e.key, by: by || 'auto', pins: pins || null }, '/captions') && pins && pins.length) toast(t('toast_saved')); },
      mapName(m) { return this.d.sync.maps.length > 1 ? `[${m.track}] ${m.lang}` : ''; },
      async series() { const r = await api(`/api/dubs/${this.id}/series`, {}); if (r.ok) toast(tn('dub_series_set', r.data.changed)); else TF.fail(r); },
      async picked(path) {
        const w = this.win; this.win = '';
        if (w === 'track') this.post({ path }, '/file');
        else if (w === 'out') this.opts({ out_dir: path });
        else if (w === 'dub') this.post({ dub: path });
      },
      ref(side, ev) { const r = [...(this.d.ref || [0, 0])]; r[side] = Number(ev.target.value); this.opts({ ref: r }); },
      LANGS: () => LANGS,
    },
    template: `
<div v-if="d" class="space-y-4 pb-24" data-dub-page>
  <div class="hb-card hb-tab-head flex items-start gap-3 flex-wrap"><tf-sq icon="chevron-right" class="rotate-180" :aria-label="t('back')" label="" @click="go('dubs')" data-back></tf-sq>
    <div class="flex-1 min-w-[14rem]"><h1 class="text-base sm:text-lg font-black text-strong break-words leading-snug">{{ d.name }}</h1><div class="flex flex-wrap gap-1.5 mt-1.5 items-center"><button v-if="d.job && ['queued', 'running'].includes(d.state)" type="button" class="hb-chip hb-chip-go" :class="chip.c" @click="reveal(d.job.id)">{{ chip.t }}<tf-ico n="chevron-right" c="w-3 h-3"></tf-ico></button><span v-else class="hb-chip" :class="chip.c" data-dub-state>{{ chip.t }}</span><span v-if="d.why && !['reading', 'measuring'].includes(d.state)" class="text-xs" :class="d.state === 'check' ? 'text-warn-text' : 'text-mute'">{{ d.why }}</span></div></div>
    <div v-if="nav" class="flex items-center gap-1.5"><tf-sq icon="chevron-right" class="rotate-180" label="" :aria-label="t('prev_ep')" :disabled="!nav.prev" @click="go('dubs', String(nav.prev), true)"></tf-sq><span class="text-xs text-mute font-mono">{{ nav.n }} / {{ nav.of }}</span><tf-sq icon="chevron-right" :label="t('next_ep')" :disabled="!nav.next" @click="go('dubs', String(nav.next), true)"></tf-sq></div>
    <div class="flex items-center gap-2 ml-auto"><tf-sq v-if="!['queued', 'running'].includes(d.state)" icon="trash" :label="t('dub_remove')" armed="dubdel" :question="t('dub_q_remove')" class="hb-sq-danger" @click="TFconfirmed('dubdel') && act('delete')"></tf-sq>
      <button v-if="d.job && ['queued', 'running'].includes(d.state)" type="button" class="hb-btn hb-btn-sec" @click="reveal(d.job.id)"><tf-ico n="list"></tf-ico>{{ t('tab_queue') }}</button>
      <button v-else type="button" class="hb-btn" :class="S.arm === 'dubforce' ? 'hb-btn-warn hb-pulse' : can ? 'hb-btn-pri' : 'hb-btn-sec'" :disabled="!can && !force" @click="queue" data-dub-queue><tf-ico n="queue-add"></tf-ico>{{ S.arm === 'dubforce' ? t(force ? 'dub_q_force' : 'q_overwrite') : t(force ? 'dub_force' : 'act_queue') }}</button></div></div>

  <div v-if="d.work || ['reading', 'measuring'].includes(d.state)" class="hb-card p-4 flex items-center gap-4" data-dub-work><div class="flex-1"><tf-work v-if="d.work" :w="d.work"></tf-work><div v-else class="text-sm text-mute">{{ t('dub_waits') }}</div></div><button type="button" class="hb-btn hb-btn-sec" @click="act('stop')"><tf-ico n="stop-sign"></tf-ico>{{ t('dub_stop') }}</button></div>
  <div v-if="d.error" class="hb-well !border-bad p-3.5 text-sm text-bad-text flex items-center gap-3 flex-wrap"><span class="flex-1 min-w-[14rem] break-words">{{ t('dub_error') }} {{ d.error }}</span><button type="button" class="hb-btn hb-btn-sec" @click="act('read')">{{ t('again') }}</button></div>
  <div v-if="d.job && d.job.reason && d.state !== 'done'" class="hb-well !border-bad p-3.5 text-sm text-bad-text">{{ t('dub_job_failed', d.job.id) }} {{ d.job.reason }}</div>
  <div v-if="d.state === 'done'" class="hb-well !border-ok p-3.5 text-sm text-ok-text flex items-center gap-2"><tf-ico n="check"></tf-ico><span class="break-all">{{ t('dub_done_as') }} <b>{{ d.out }}</b></span></div>

  <div v-if="look" class="hb-well !border-warn p-3.5 space-y-2.5" data-dub-look><div class="text-sm text-warn-text leading-relaxed">{{ d.sync.text }}</div><div class="flex gap-2 flex-wrap">
    <button v-if="places.length" type="button" class="hb-btn hb-btn-pri" @click="hear(places[0].t)" data-look-hear><tf-ico n="play"></tf-ico>{{ t('dub_look_listen') }}</button><button type="button" class="hb-btn hb-btn-sec" @click="show('sync')" data-look-sync><tf-ico n="chevron-down"></tf-ico>{{ t('dub_look_more') }}</button><button type="button" class="hb-btn hb-btn-sec" @click="byHand" data-look-hand><tf-ico n="sliders"></tf-ico>{{ t('man_open') }}</button></div></div>

  <section v-if="d.own && d.films[0]" class="hb-card p-4 space-y-2" data-own><div class="flex items-center gap-2"><b class="text-xs text-soft flex-1">{{ t('own_title') }}</b><span class="hb-tag">ALFA</span></div><div class="text-sm text-ink break-words">{{ d.films[0].path }}</div><div class="flex gap-1.5 flex-wrap"><span class="hb-chip font-mono">{{ len(d.films[0].duration) }}</span><span class="hb-chip font-mono">{{ size(d.films[0].size) }}</span></div><p class="hb-help">{{ t('own_text') }}</p></section>
  <section v-else class="hb-card p-4 grid md:grid-cols-2 gap-3"><div v-for="(f, n) in d.films" :key="n" class="hb-well p-3.5 min-w-0"><div class="flex items-center gap-2"><span class="hb-badge hb-badge-accent">{{ n + 1 }}</span><b class="text-xs text-soft">{{ t(n ? 'dub_bad_s' : 'dub_good_s') }}</b><button v-if="n && !locked" type="button" class="hb-link text-xs ml-auto" @click="win = 'dub'">{{ t(f ? 'dub_change' : 'dub_choose') }}</button></div>
      <template v-if="f"><div class="text-sm text-ink break-words mt-1.5">{{ f.path }}</div><div class="flex gap-1.5 flex-wrap mt-2"><span class="hb-chip font-mono">{{ len(f.duration) }}</span><span v-if="f.fps" class="hb-chip font-mono">{{ f.fps }} fps</span><span class="hb-chip font-mono">{{ size(f.size) }}</span></div></template><div v-else class="text-sm text-mute mt-1.5">{{ t('dub_none_text') }}</div></div></section>

  <section v-if="d.plan.length" class="hb-card p-4 space-y-4" data-tracks><div class="flex items-center gap-2 flex-wrap"><h2 class="hb-grp-h">{{ t('trk_title') }}</h2><div class="ml-auto flex gap-2 flex-wrap"><button v-if="d.series" type="button" class="hb-btn hb-btn-sec" @click="series" data-to-series><tf-ico n="stack"></tf-ico>{{ t('trk_series') }}</button><button type="button" class="hb-btn hb-btn-sec" :disabled="locked || d.state === 'measuring'" @click="act('listen')" data-listen-roles><tf-ico n="audio"></tf-ico>{{ t('trk_listen') }}</button><button type="button" class="hb-btn hb-btn-sec" :disabled="locked" @click="win = 'track'" data-add-track><tf-ico n="plus"></tf-ico>{{ t('trk_file') }}</button></div></div>
    <p class="hb-help">{{ t('trk_text') }}</p>
    <div v-for="g in kinds" :key="g.k" v-show="g.rows.length"><div class="hb-eyebrow mb-1.5">{{ t('trk_' + g.k) }}</div>
      <div class="hb-well divide-y divide-line" :data-plan="g.k"><div v-for="e in g.rows" :key="e.key" class="flex items-start gap-2.5 p-2.5 flex-wrap sm:flex-nowrap" :data-key="e.key">
        <span class="hb-grip cursor-grab text-faint pt-1" :class="locked ? 'invisible' : ''" :aria-label="t('drag')"><tf-ico n="grip"></tf-ico></span><input type="checkbox" class="hb-check mt-1.5" :checked="e.include" :disabled="locked" @change="flip(e, 'include')" :aria-label="t('trk_include', e.lang + ' ' + e.label)">
        <div class="w-[10.5rem] shrink-0 min-w-0" :class="e.include ? '' : 'opacity-50'"><div class="text-xs font-mono font-bold text-ink flex items-center gap-1.5 flex-wrap"><select v-if="e.file" v-model="e.lang" class="hb-field !h-6 !px-1 text-xs" @change="planned()" :aria-label="t('trk_lang')"><option v-for="l in LANGS()" :key="l" :value="l">{{ l }}</option></select><template v-else>{{ e.lang }}</template> {{ e.label }}</div><div class="text-[11px] text-mute font-mono">{{ e.rate ? (e.est ? '~' : '') + e.rate + ' kb/s' : e.frames ? tn('captions', e.frames) : '' }}</div></div>
        <span class="hb-chip mt-0.5" :class="[e.src === 1 ? 'hb-chip-accent' : '', e.include ? '' : 'opacity-50']">{{ t('src_' + (e.taken ? 'taken' : e.src)) }}</span>
        <div class="flex-1 min-w-[12rem] space-y-1.5" :class="e.include ? '' : 'opacity-50'"><input :value="e.name" class="hb-field !h-7 w-full text-xs" :placeholder="t('trk_name')" :disabled="locked" @input="e.name = $event.target.value; planned()" :aria-label="t('trk_name')">
          <div class="flex gap-1 flex-wrap"><button v-for="k in (g.k === 'audio' ? ['default', 'comment', 'vi'] : ['default', 'forced', 'hi', 'comment'])" :key="k" type="button" class="hb-chip cursor-pointer !h-6" :class="e[k] ? 'hb-chip-accent' : 'opacity-60'" :aria-pressed="e[k]" :disabled="locked" @click="flip(e, k)">{{ t('fl_' + k) }}</button>
            <span v-if="e.file" class="flex items-center gap-1 text-[11px] text-mute"><input v-model.number="e.delay_ms" type="number" step="10" class="hb-field !h-6 w-20 font-mono text-right text-xs" @change="planned()" :aria-label="t('man_delay')">ms</span></div>
          <div v-if="e.role" class="text-[11px]" :class="e.role.warn ? 'text-warn-text' : 'text-mute'" :data-tip-text="e.role.tip">{{ e.role.text }}</div><div v-if="e.quality" class="text-[11px]" :class="e.quality.grade === 'poor' ? 'text-warn-text' : 'text-mute'" data-quality>{{ e.quality.text }}</div><div v-if="e.file" class="text-[11px] text-mute font-mono break-all">{{ e.file }}</div><tf-caps-line v-if="e.fit" :e="e" :open="caps === e.key" :locked="locked || d.state === 'measuring'" @open="caps = caps === e.key ? '' : e.key" @again="by => refit(e, by)"></tf-caps-line><div v-else-if="e.title && e.title !== e.name" class="text-[11px] text-faint break-words">{{ t('trk_was', e.title) }}</div></div>
        <tf-sq v-if="e.file" icon="x" :label="t('trk_drop')" @click="drop(e)"></tf-sq></div></div></div></section>

  <tf-caps v-if="capsOf" :key="caps" :id="d.id" :e="capsOf" :duration="d.films[0].duration" :locked="locked || d.state === 'measuring'" :dub="!!(d.sync && d.sync.status !== 'refused_parts')" :solo="!d.films[1]" :rev="JSON.stringify(capsOf.fit)" @save="pins => refit(capsOf, 'auto', pins)" @close="caps = ''"></tf-caps>

  <section v-if="d.films[1] && d.plan.length" ref="sync" class="hb-card p-4 space-y-4 scroll-mt-3" data-sync><div class="flex items-center gap-2 flex-wrap"><h2 class="hb-grp-h">{{ t(d.own ? 'own_sync' : 'syn_title') }}</h2><div class="ml-auto flex gap-2 flex-wrap"><button type="button" class="hb-btn hb-btn-sec" :disabled="locked || d.state === 'measuring' || !d.ref" @click="act('measure')" data-measure><tf-ico n="refresh"></tf-ico>{{ t(d.sync ? 'dub_measure_again' : 'dub_measure') }}</button><button type="button" class="hb-btn hb-btn-sec" :disabled="locked || d.state === 'measuring' || !d.ref" @click="act('whole')" :data-tip-text="t('dub_whole_h')" data-whole><tf-ico n="film"></tf-ico>{{ t('dub_whole') }}</button><button type="button" class="hb-btn" :class="manual ? 'hb-btn-pri' : 'hb-btn-sec'" @click="manual = !manual" data-manual-open><tf-ico n="sliders"></tf-ico>{{ t('man_open') }}</button></div></div>
    <div v-if="d.sync" class="text-sm leading-relaxed" :class="d.state === 'check' ? 'text-warn-text' : 'text-ink'" data-sync-text>{{ d.sync.text }}</div><div v-else class="text-sm text-mute">{{ t(d.ref ? 'syn_none' : 'dub_why_no_reference') }}</div>
    <ul v-if="d.sync && d.sync.added.length" class="space-y-1"><li v-for="a in d.sync.added" :key="a.track" class="text-xs flex gap-2"><tf-ico :n="a.ok ? 'check' : 'alert'" :class="a.ok ? 'text-ok-text' : 'text-warn-text'"></tf-ico><span class="text-soft"><b class="text-ink">[{{ a.track }}] {{ a.lang }}</b> {{ a.text + (a.error ? '; ' + a.error : '') }}</span></li></ul>
    <template v-if="d.sync"><tf-map v-for="m in d.sync.maps" :key="m.track" :m="m" :name="mapName(m)" :duration="d.films[0].duration" :fill="d.opts.fill" :locked="locked" @listen="hear" @edit="v => ownMap = v" @save="(rows, v) => remap(m, rows, v)"></tf-map>
      <div v-if="d.sync.maps.some(m => m.pieces.some(p => p.kind !== 'dub'))" class="hb-row"><div><div class="text-sm font-bold text-ink">{{ t('map_fill') }}</div><div class="hb-help">{{ t('map_fill_h') }}</div></div><div class="hb-seg"><button v-for="x in ['original', 'silence']" :key="x" type="button" :class="d.opts.fill === x ? 'is-on' : ''" :disabled="locked" @click="opts({ fill: x })" :data-fill="x">{{ t('fill_' + x) }}</button></div></div></template>
    <tf-manual v-if="manual" :d="d" @save="handmade" @change="v => own = v"></tf-manual>
    <div v-if="d.sync && d.sync.checks.length" class="grid lg:grid-cols-2 gap-4"><tf-fit v-for="(c, i) in d.sync.checks" :key="i" :c="c" :duration="d.films[0].duration"></tf-fit></div>
    <details class="text-xs"><summary class="hb-link !no-underline inline-block py-1">{{ t('syn_ref') }}</summary><p class="hb-help mt-1">{{ t('syn_ref_h') }}</p><div class="grid sm:grid-cols-2 gap-2 mt-2"><select v-for="n in [0, 1]" :key="n" class="hb-field" :value="d.ref ? d.ref[n] : ''" :disabled="locked" @change="ref(n, $event)" :aria-label="t(n ? 'dub_bad_s' : 'dub_good_s')"><option v-for="a in d.films[n].audio" :key="a.idx" :value="a.idx">{{ n + 1 }}: [{{ a.idx }}] {{ a.lang }} {{ a.label }} {{ a.title }}</option></select></div></details></section>

  <section v-if="d.plan.length && d.films[0].duration" class="hb-card p-4 space-y-4"><div class="flex items-center gap-2"><h2 class="hb-grp-h"><tf-ico n="audio"></tf-ico>{{ t('listen_title') }}</h2></div><tf-listen ref="listen" :solo="!d.films[1]" :parts="ownMap" :id="d.id" :duration="d.films[0].duration" :places="places" :tracks="dubTracks" :tempo="manual && own ? own.tempo : null" :delay="manual && own ? own.delay_ms : null"></tf-listen></section>

  <section v-if="d.plan.length" class="hb-card p-4 space-y-4" data-result><h2 class="hb-grp-h"><tf-ico n="save"></tf-ico>{{ t('out_title') }}</h2>
    <div v-if="d.can_replace" class="grid sm:grid-cols-2 gap-2"><button type="button" class="hb-choice" :class="!d.opts.in_place ? 'is-on' : ''" :disabled="locked" @click="opts({ in_place: false })"><div class="hb-title">{{ t('out_new') }}</div><div class="hb-help mt-0.5">{{ t('out_new_h') }}</div></button><button type="button" class="hb-choice" :class="d.opts.in_place ? 'is-on' : ''" :disabled="locked" @click="opts({ in_place: true })"><div class="hb-title">{{ t('res_over') }}</div><div class="hb-help mt-0.5">{{ t('out_over_h') }}</div></button></div>
    <template v-if="!d.opts.in_place"><div class="hb-row"><label class="text-sm font-bold text-ink" for="out-name">{{ t('out_name') }}</label><div class="flex items-center gap-1 w-full sm:w-[28rem] max-w-full"><input id="out-name" class="hb-field flex-1 min-w-0" :value="d.opts.out_name" :placeholder="(d.out_path.split('/').pop() || '').replace(/\\.mkv$/, '')" :disabled="locked" @change="opts({ out_name: $event.target.value })"><span class="text-xs text-mute">.mkv</span></div></div>
      <div class="hb-row"><div class="min-w-0"><div class="text-sm font-bold text-ink">{{ t('out_dir') }}</div><div class="text-xs text-mute font-mono break-all">{{ d.out_folder || t('out_no_dir') }}</div></div><div class="flex gap-2"><button v-if="d.opts.out_dir" type="button" class="hb-btn hb-btn-sec" @click="opts({ out_dir: '' })">{{ t('out_dir_default') }}</button><button type="button" class="hb-btn hb-btn-sec" :disabled="locked" @click="win = 'out'"><tf-ico n="folder"></tf-ico>{{ t('out_dir_pick') }}</button></div></div>
      <div v-if="d.out_exists && d.state !== 'done'" class="text-xs text-warn-text">{{ t('out_exists', d.out_path.split('/').pop()) }}</div></template>
    <div class="flex flex-wrap gap-x-8 gap-y-3"><tf-sw :on="d.opts.chapters_good" :label="t('out_chapters')" @set="v => opts({ chapters_good: v })"></tf-sw><template v-if="d.films[1] && !d.own"><tf-sw :on="d.opts.chapters_dub" :label="t('out_chapters_dub')" @set="v => opts({ chapters_dub: v })"></tf-sw><tf-sw :on="d.opts.trim" :label="t('out_trim')" k="out_trim_h" @set="v => opts({ trim: v })"></tf-sw></template></div>
    <div v-if="d.finish.length" class="hb-well p-3 text-xs text-soft space-y-1"><div class="text-mute">{{ t('fin_title') }} <button type="button" class="hb-link" @click="go('settings', 'dubs')">{{ t('fin_change') }}</button></div><div v-for="x in d.finish" :key="x" class="flex gap-1.5"><tf-ico n="check" c="w-3 h-3" class="text-ok-text mt-0.5"></tf-ico>{{ x }}</div></div></section>

  <tf-pick-win v-if="win === 'track'" kind="track" side="track" :title="t('trk_file')" :hint="t('trk_file_h')" @done="picked" @close="win = ''"></tf-pick-win>
  <tf-pick-win v-if="win === 'out'" kind="out" side="out" :title="t('out_dir_pick')" :hint="t('out_dir_h')" :yes="t('pick_this_dir')" @done="picked" @close="win = ''"></tf-pick-win>
  <tf-pick-win v-if="win === 'dub'" kind="video" side="dub" :title="t('dub_bad')" :hint="t('dub_bad_h')" @done="picked" @close="win = ''"></tf-pick-win>
</div><div v-else class="p-16 text-center text-mute text-sm">{{ t('loading') }}</div>`,
    created() { this.TFconfirmed = TF.confirmed; },
  };
})();
