// Queue: what runs, what waits. Buttons, states and confirmations as in HB Cluster.
(() => {
  const { t, tn, api, toast } = TF;
  const keep = Vue.reactive({ state: 'all', q: '', searching: false, sel: [] });
  const ST = { RUNNING: ['is-run', 'st_running'], DUB: ['is-run', 'st_making'], WAITING: ['is-wait', 'st_waiting'], PAUSED: ['is-hold', 'st_paused'], ERROR: ['is-err', 'st_failed'], CANCELLED: ['', 'st_cancelled'] };
  const FILTER = { all: () => true, run: j => j.status === 'RUNNING', wait: j => j.status === 'WAITING', hold: j => j.status === 'PAUSED', err: j => j.status === 'ERROR', cancel: j => j.status === 'CANCELLED' };

  TF.pages.queue = {
    data: () => ({ k: keep, jobs: [], loaded: false, last: -1, busy: false, place: '', at: Date.now(), now: Date.now() }),
    computed: {
      pills() {
        const n = f => this.jobs.filter(FILTER[f]).length;
        return [['all', ''], ['run', 'ok'], ['wait', 'accent'], ['hold', 'warn'], ['err', 'bad'], ['cancel', '']].map(([id, tone]) => ({ id, tone, n: n(id) })).filter(p => p.id === 'all' || p.id === 'run' || p.id === 'wait' || p.n);
      },
      view() {
        const w = this.k.q.toLowerCase().split(/\s+/).filter(Boolean);
        return this.jobs.filter(FILTER[this.k.state]).filter(j => w.every(x => (j.name + ' ' + j.folder + ' #' + j.id).toLowerCase().includes(x)));
      },
      active() { return this.view.filter(j => j.status === 'RUNNING'); },
      rest() { return this.view.filter(j => j.status !== 'RUNNING'); },
      waiting() { return this.jobs.filter(j => ['WAITING', 'PAUSED'].includes(j.status)); },
      picked() { return new Set(this.k.sel); },
      selJobs() { return this.jobs.filter(j => this.picked.has(j.id)); },
      canDrag() { return !this.S.narrow && !this.k.q && ['all', 'wait'].includes(this.k.state) && this.waiting.length > 1; },
    },
    watch: {
      'S.revs.queue'() { this.load(); },
      canDrag() { this.$nextTick(this.dragging); },
    },
    mounted() {
      this.load();
      this.tick = setInterval(() => { this.now = Date.now(); if (!document.hidden && this.active.length && this.now - this.at > 1500) this.load(); }, 500);
      this.$nextTick(this.dragging);
    },
    unmounted() { clearInterval(this.tick); if (this.sorter) this.sorter.destroy(); },
    methods: {
      async load() {
        const r = await api('/api/queue');
        this.at = Date.now();
        if (!r.ok) return;
        this.jobs = r.data.jobs; this.loaded = true;
        this.k.sel = this.k.sel.filter(i => this.jobs.some(j => j.id === i && j.status !== 'RUNNING'));
        this.$nextTick(this.dragging);
      },
      dragging() {
        const el = this.$refs.list;
        if (this.sorter && (!this.canDrag || this.sorter.el !== el)) { this.sorter.destroy(); this.sorter = null; }
        if (el && this.canDrag && !this.sorter) this.sorter = Sortable.create(el, { handle: '.hb-grip', animation: 150, ghostClass: 'sortable-ghost', draggable: '[data-wait]', onEnd: async e => {
          if (e.oldIndex === e.newIndex) return;
          const ids = [...el.querySelectorAll('[data-wait]')].map(x => Number(x.dataset.job));
          // Vue draws the order itself: put the moved card back and let the new order come from the data
          const by = Object.fromEntries(this.jobs.map(j => [j.id, j])), others = this.jobs.filter(j => !ids.includes(j.id));
          el.insertBefore(e.item, el.children[e.oldIndex + (e.oldIndex > e.newIndex ? 1 : 0)] || null);
          const run = others.filter(j => j.status === 'RUNNING');
          this.jobs = [...run, ...ids.map((i, n) => ({ ...by[i], no: n + 1 })), ...others.filter(j => j.status !== 'RUNNING')];
          const r = await api('/api/jobs/order', { ids });
          if (!r.ok) TF.fail(r);
        } });
      },
      live(j) {
        // between two answers of the server the numbers go on smoothly
        const d = j.paused ? 0 : (this.now - this.at) / 1000, per = j.elapsed > 5 ? j.progress / j.elapsed : 0;
        return { p: Math.min(99.9, (j.progress || 0) + per * d), el: (j.elapsed || 0) + d, eta: Math.max(0, (j.eta || 0) - d) };
      },
      stOf(j) { return j.paused ? ['is-hold', 'st_frozen'] : ST[j.status === 'RUNNING' && j.kind === 'dub' ? 'DUB' : j.status]; },
      note(j) {
        if (j.paused && j.aside) return { c: 'text-warn-text', t: t('q_aside') };
        if (j.status === 'WAITING' && j.info) return { c: 'text-mute', t: t('info_' + j.info) + (j.reason ? ` (${j.reason})` : '') };
        return j.status === 'ERROR' && j.reason ? { c: 'text-bad-text', t: j.reason } : null;
      },
      async act(ids, action, ask) {
        if (ask && !TF.confirmed(ask)) return;
        this.place = '';
        this.busy = true;
        const r = await api('/api/jobs/action', { ids, action });
        this.busy = false;
        if (!r.ok) return TF.fail(r);
        if (!r.data.changed && action === 'requeue') toast(t('toast_not_requeued'), 'warn');
        this.load(); TF.poll();
      },
      pick(j, i, ev) {
        const on = !this.picked.has(j.id), set = new Set(this.k.sel), a = ev.shiftKey && this.last >= 0 ? Math.min(this.last, i) : i, b = ev.shiftKey && this.last >= 0 ? Math.max(this.last, i) : i;
        for (let x = a; x <= b; x++) if (this.rest[x]) on ? set.add(this.rest[x].id) : set.delete(this.rest[x].id);
        this.k.sel = [...set]; this.last = i;
      },
      pickAll() { this.k.sel = this.rest.every(j => this.picked.has(j.id)) ? [] : this.rest.map(j => j.id); },
      some(...st) { return this.selJobs.some(j => st.includes(j.status)); },
      open(j) { TF.openWindow('job', j.id); },
    },
    template: `
<div class="space-y-3.5">
  <div class="hb-card hb-tab-head space-y-3" data-q-head><div class="flex items-center gap-1.5 flex-wrap">
    <span class="hb-eyebrow mr-1 w-full sm:w-auto">{{ t('state_lbl') }}</span>
    <div class="hb-states"><button v-for="p in pills" :key="p.id" type="button" class="hb-pill" :class="[p.tone && p.n ? 'hb-pill-' + p.tone : '', k.state === p.id ? 'is-on' : '']" @click="k.state = p.id"><span class="hb-pill-l">{{ t('qf_' + p.id) }}<span class="hb-pill-sep">:</span></span><span class="hb-pill-n">{{ p.n }}</span></button></div>
    <div class="flex items-center gap-2 ml-auto pt-1 sm:pt-0"><tf-sq icon="search" :label="t('search')" :class="k.searching ? 'is-on' : ''" @click="k.searching = !k.searching; k.searching || (k.q = '')"></tf-sq>
      <tf-sq v-if="rest.length" icon="check" :label="t('pick_page')" :class="k.sel.length ? 'is-on' : ''" @click="pickAll"></tf-sq><span class="hb-tb-sep"></span>
      <button type="button" class="hb-btn-sq hb-sq-main hb-sq-pri" @click="go('dubs')"><tf-ico n="plus"></tf-ico><span>{{ t('q_add') }}</span></button></div></div>
    <input v-if="k.searching" v-model="k.q" type="search" class="hb-field w-full" :placeholder="t('search_job')" autofocus></div>

  <div v-if="S.settings.intake === false && waiting.length" class="hb-card !border-warn px-4 py-3 flex items-center gap-3 flex-wrap text-sm text-warn-text"><tf-ico n="intake-off" c="w-5 h-5"></tf-ico><span class="flex-1">{{ t('intake_off_note') }}</span></div>

  <div v-for="j in active" :key="j.id" class="hb-job is-run flex-col xl:flex-row xl:items-center" :class="[j.paused ? 'is-held' : '', S.flash === j.id ? 'hb-flash' : '']" :data-job="j.id" data-run>
    <div class="flex flex-col sm:flex-row sm:items-center gap-3 flex-1 min-w-0">
      <div class="w-full sm:w-40 shrink-0 flex sm:flex-col items-center sm:items-stretch gap-1.5"><div class="flex gap-1.5"><span class="hb-chip font-mono">ID:{{ j.id }}</span><span v-if="j.attempts" class="hb-chip hb-chip-bad" :data-tip-text="t('tip_attempts')">{{ j.attempts }}/3</span></div><div class="hb-job-st" :class="stOf(j)[0]">{{ t(stOf(j)[1]) }}</div></div>
      <div class="flex-1 min-w-0 space-y-1.5"><button type="button" class="block max-w-full truncate text-left text-sm sm:text-base font-bold text-strong hover:text-accent-text cursor-pointer" @click="open(j)">{{ j.name }}</button><tf-jobline :j="j"></tf-jobline><div v-if="note(j)" class="text-xs break-words" :class="note(j).c">{{ note(j).t }}</div></div></div>
    <div class="w-full xl:w-[30rem] shrink-0 flex flex-col sm:flex-row sm:items-center gap-2.5 pt-2 xl:pt-0 border-t border-line xl:border-0">
      <div class="flex-1 min-w-0 space-y-1.5"><div class="flex items-end justify-between gap-2 flex-wrap"><div class="flex items-center gap-2 min-w-0"><span class="font-mono font-bold" :class="j.paused ? 'text-warn-text' : 'text-ok-text'">{{ live(j).p.toFixed(1) }}%</span><span v-if="j.step" class="hb-chip hb-chip-accent max-w-[15rem]"><span class="truncate">{{ j.step }}</span></span></div>
        <div class="flex items-center gap-1.5"><span class="hb-chip font-mono">{{ dur(live(j).el) }}</span><span v-if="j.eta" class="hb-chip hb-badge-warn !border-transparent font-mono">ETA: {{ dur(live(j).eta) }}</span></div></div>
        <div class="hb-bar"><i :class="j.paused ? 'is-held' : ''" :style="{ width: live(j).p + '%' }"></i></div></div>
      <div class="flex gap-1.5 justify-end"><tf-sq icon="info" :label="t('act_detail')" class="text-accent-text" size="w-5 h-5" @click="open(j)"></tf-sq>
        <button v-if="j.paused" type="button" class="hb-btn-armed is-go hb-pulse" :disabled="busy" @click="act([j.id], 'unfreeze')"><tf-ico n="play"></tf-ico>{{ t('act_go_on') }}</button>
        <tf-sq v-else icon="pause" :label="t('act_freeze')" class="text-warn-line" :disabled="busy" @click="act([j.id], 'freeze')"></tf-sq>
        <tf-sq icon="stop-sign" :label="t('act_stop')" :armed="'stop' + j.id" :question="t('q_stop')" class="hb-sq-stop" size="w-5 h-5" :disabled="busy" @click="act([j.id], 'cancel', 'stop' + j.id)"></tf-sq></div></div>
  </div>
  <div v-if="active.length && rest.length" class="flex items-center gap-4 my-4"><div class="flex-1 h-px bg-line"></div><span class="hb-eyebrow">{{ t('waiting_sep', rest.length) }}</span><div class="flex-1 h-px bg-line"></div></div>

  <div ref="list" class="space-y-2.5">
    <div v-for="(j, i) in rest" :key="j.id" class="hb-job flex-col xl:flex-row xl:items-center" :class="[picked.has(j.id) ? 'is-sel' : '', j.status === 'ERROR' ? 'is-err' : '', S.flash === j.id ? 'hb-flash' : '']" :data-job="j.id" :data-wait="['WAITING', 'PAUSED'].includes(j.status) ? 1 : null">
      <div class="flex items-start sm:items-center gap-3 flex-1 min-w-0"><div class="flex items-center gap-2 shrink-0 pt-0.5 sm:pt-0"><span v-if="!S.narrow" class="ico-box p-1" :class="canDrag && j.no ? 'hb-grip cursor-grab text-mute hover:text-ink' : 'text-faint opacity-30'"><tf-ico n="grip" c="w-5 h-5"></tf-ico></span><input type="checkbox" class="hb-check" :checked="picked.has(j.id)" @click="pick(j, i, $event)" :aria-label="t('pick_film', j.name)"></div>
        <div class="flex flex-col sm:flex-row sm:items-center gap-2 sm:gap-3 flex-1 min-w-0"><div class="w-full sm:w-40 shrink-0 flex sm:flex-col items-center sm:items-stretch gap-1.5"><div class="flex gap-1.5"><span class="hb-chip font-mono">ID:{{ j.id }}</span><span v-if="j.no" class="hb-chip hb-chip-accent font-mono">#{{ j.no }}</span><span v-if="j.attempts" class="hb-chip hb-chip-bad" :data-tip-text="t('tip_attempts')">{{ j.attempts }}/3</span></div><div class="hb-job-st" :class="stOf(j)[0]">{{ t(stOf(j)[1]) }}</div></div>
          <div class="flex-1 min-w-0 space-y-1.5"><button type="button" class="block max-w-full truncate text-left text-sm sm:text-base font-bold text-ink hover:text-accent-text cursor-pointer" @click="open(j)">{{ j.name }}</button><tf-jobline :j="j"></tf-jobline><div v-if="note(j)" class="text-xs break-words" :class="note(j).c">{{ note(j).t }}</div></div></div></div>
      <div class="flex flex-wrap items-center justify-end gap-1.5 shrink-0"><tf-sq icon="info" :label="t('act_detail')" class="text-accent-text" size="w-5 h-5" @click="open(j)"></tf-sq>
        <div v-if="j.no" class="relative"><tf-sq icon="sort" :label="t('mv_place')" :class="place === j.id ? 'is-on' : ''" :disabled="busy" @click="place = place === j.id ? '' : j.id" data-place-btn></tf-sq><tf-place v-if="place === j.id" :running="active.length" :one="true" :up="i > rest.length - 3 && rest.length > 3" @pick="m => act([j.id], m)" @close="place = ''"></tf-place></div>
        <tf-sq v-if="j.status === 'WAITING' && !S.narrow" icon="pause" :label="t('act_postpone')" :disabled="busy" @click="act([j.id], 'pause')"></tf-sq>
        <tf-sq v-if="j.status !== 'WAITING'" icon="refresh" :label="t('act_requeue')" class="text-ok-line" :disabled="busy" @click="act([j.id], 'requeue')"></tf-sq>
        <tf-sq icon="trash" :label="t('act_delete')" :armed="'del' + j.id" :question="t('q_delete')" class="text-bad-line" :disabled="busy" @click="act([j.id], 'delete', 'del' + j.id)"></tf-sq></div>
    </div>
  </div>
  <tf-state v-if="loaded && !jobs.length" icon="list" :title="t('q_empty')" :text="t('q_empty_text')"><div class="flex justify-center gap-2 flex-wrap"><button type="button" class="hb-btn hb-btn-pri" @click="go('dubs')"><tf-ico n="audio"></tf-ico>{{ t('tab_dubs') }}</button><button type="button" class="hb-btn hb-btn-sec" @click="go('library')"><tf-ico n="film"></tf-ico>{{ t('tab_library') }}</button></div></tf-state>
  <tf-state v-else-if="loaded && !view.length" icon="search" :title="t('nothing_filter')" text=""></tf-state>
  <div v-if="k.sel.length" class="h-24"></div>
  <div v-if="k.sel.length" class="hb-dock"><b class="text-strong text-sm">{{ tn('selected', k.sel.length) }}</b><span class="hb-tb-sep"></span>
    <div v-if="some('WAITING', 'PAUSED')" class="relative"><tf-sq icon="sort" :label="t('mv_place')" :class="place === 'sel' ? 'is-on' : ''" @click="place = place === 'sel' ? '' : 'sel'" data-place-sel></tf-sq><tf-place v-if="place === 'sel'" :running="active.length" up @pick="m => act(k.sel, m)" @close="place = ''"></tf-place></div>
    <tf-sq v-if="some('WAITING')" icon="pause" :label="t('act_postpone')" @click="act(k.sel, 'pause')"></tf-sq><tf-sq v-if="some('PAUSED', 'ERROR', 'CANCELLED')" icon="refresh" :label="t('act_requeue')" class="text-ok-line" @click="act(k.sel, 'requeue')"></tf-sq>
    <tf-sq icon="trash" :label="t('act_delete')" armed="delsel" :question="tn('q_delete_n', k.sel.length)" class="hb-sq-danger" @click="act(k.sel, 'delete', 'delsel')"></tf-sq><tf-sq icon="x" :label="t('unselect')" @click="k.sel = []"></tf-sq></div>
</div>`,
  };

  // place in the queue: one menu instead of arrows, as in HB Cluster; on a phone also one step up or down, because nothing is dragged there
  TF.parts['tf-place'] = {
    props: { running: Number, up: Boolean, one: Boolean },
    emits: ['pick', 'close'],
    computed: { rows() { return [['now', 'play'], ['top', 'chevron-double-up'], ['bottom', 'chevron-double-down'], ...(this.one && this.S.narrow ? [['up', 'arrow-up-thin'], ['down', 'arrow-down-thin']] : [])]; } },
    mounted() { this.off = e => { if (e.type === 'keydown' ? e.key === 'Escape' : !this.$el.parentElement.contains(e.target)) this.$emit('close'); }; document.addEventListener('pointerdown', this.off); document.addEventListener('keydown', this.off); },
    beforeUnmount() { document.removeEventListener('pointerdown', this.off); document.removeEventListener('keydown', this.off); },
    template: `<div class="hb-menu hb-place" :class="up ? 'is-up' : ''" role="menu" data-place><div class="hb-eyebrow px-3 pt-1 pb-1.5">{{ t('mv_place') }}</div>
      <button v-for="r in rows" :key="r[0]" type="button" role="menuitem" class="hb-menu-item !items-start" @click="$emit('pick', r[0])" :data-place-to="r[0]"><tf-ico :n="r[1]" class="text-accent-text mt-0.5"></tf-ico><span class="min-w-0"><b class="block text-ink">{{ t('mv_' + r[0]) }}</b><span v-if="!['up', 'down'].includes(r[0])" class="block text-xs font-normal text-mute leading-snug">{{ t('mv_' + r[0] + '_d' + (r[0] === 'now' && !running ? '0' : '')) }}</span></span></button></div>`,
  };

  // line under the name of a job: where it lies, what will be done, where the result goes
  TF.parts['tf-jobline'] = {
    props: { j: Object, done: Boolean },
    template: `<div class="space-y-1.5"><div v-if="j.folder" class="text-xs text-mute flex items-center gap-1.5 min-w-0"><tf-ico n="film" c="w-3.5 h-3.5"></tf-ico><span class="truncate">{{ j.folder }}</span></div>
      <div class="flex flex-wrap gap-1.5"><tf-jobwhat :j="j"></tf-jobwhat><span class="hb-chip font-mono">{{ size(j.size_before) }}</span><span class="hb-chip" :class="j.in_place ? 'hb-chip-warn' : ''">{{ t(j.in_place ? 'res_over_s' : 'res_new_s') }}</span><span v-if="j.confirmed" class="hb-dev is-info" :data-tip-text="t('tip_confirmed')">{{ t('confirmed') }}</span></div>
      <template v-if="j.kind === 'dub'"><div v-if="j.found.dub" class="text-xs text-soft flex items-start gap-1.5 min-w-0"><tf-ico n="plus" c="w-3 h-3" class="text-accent-text mt-0.5"></tf-ico><span class="break-words min-w-0">{{ j.found.dub }}</span></div><tf-dub-tracks v-if="!done && j.found.audio" :f="j.found"></tf-dub-tracks></template>
      <template v-else-if="!done"><div v-if="j.said" class="text-xs text-soft break-words">{{ j.said }}</div><tf-found :f="j.found" :only="j.fixes"></tf-found></template></div>`,
  };
  // what a job does: the repairs of the library, or the tool it came from; and the program that has set it
  TF.parts['tf-jobwhat'] = {
    props: { j: Object },
    computed: { icon() { return TF.toolIcon(this.j.tool); } },
    template: `<span v-if="j.tool" class="hb-chip hb-chip-accent" data-job-tool><tf-ico :n="icon" c="w-3 h-3"></tf-ico>{{ t('tool_' + j.tool) }}</span><template v-else><span v-for="x in j.fixes" :key="x" class="hb-chip hb-chip-accent">{{ t('job_' + x) }}</span></template><span v-if="j.by" class="hb-dev is-info" :data-tip-text="t('by_tip', j.by)" data-by><tf-ico n="key" c="w-3 h-3"></tf-ico>{{ j.by }}</span>`,
  };
})();
