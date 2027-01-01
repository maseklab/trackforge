// Library: what the check found in the films and which of them go into the queue.
(() => {
  const { t, tn, api, toast, fmt } = TF;
  const PILLS = [['all', ''], ['fix', ''], ['check', 'warn'], ['queue', 'accent'], ['done', 'ok'], ['kept', ''], ['ok', ''], ['error', 'bad']];
  const ALWAYS = ['all', 'fix', 'check', 'ok'];
  // the choice stays when the user goes to another page and back
  const keep = Vue.reactive({ state: 'fix', find: '', folder: '', q: '', sort: 'name', desc: false, sel: [], inPlace: null, searching: false, fixes: null });

  TF.pages.library = {
    data: () => ({ k: keep, rows: [], total: 0, loading: true, busy: false, last: -1, menu: false }),
    computed: {
      pills() {
        const n = this.S.library.states || {};
        return PILLS.filter(([id]) => ALWAYS.includes(id) || n[id]).map(([id, tone]) => ({ id, tone: n[id] ? tone : '', n: n[id] || 0 }));
      },
      c() { return this.S.check || {}; },
      percent() { return this.c.total ? Math.min(100, this.c.done / this.c.total * 100) : 0; },
      picked() { return new Set(this.k.sel); },
      pageAll() { const r = this.free; return r.length > 0 && r.every(x => this.picked.has(x.id)); },
      watch() { return this.S.settings.watch || []; },
      kinds() { const n = this.S.library.kinds || {}; return TF.KINDS.map(k => ({ k, n: n[k] || 0, on: this.watch.includes(k) })); },
      // what can be repaired: what the user watches, and the finding he is looking at now
      free() { return this.rows.filter(r => !r.job && r.state !== 'error' && this.open_(r).length); },
      selKinds() { const has = new Set(this.selRows.flatMap(r => this.open_(r))); return TF.KINDS.filter(k => has.has(k)); },
      fixes() { return (this.k.fixes || (this.k.find ? [this.k.find] : this.watch)).filter(k => this.selKinds.includes(k) || this.selRows.length < this.k.sel.length); },
      selRows() { return this.rows.filter(r => this.picked.has(r.id)); },
      selSaving() { return this.selRows.reduce((a, r) => a + (r.dts === 'todo' || r.dts === 'check' ? r.saving : 0), 0); },
      allCheck() { return this.selRows.length > 0 && this.selRows.length === this.k.sel.length && this.selRows.every(r => r.dts === 'check'); },
      // films with a dub nobody measured yet
      waiting() { return (this.S.library.dubs || {}).wait || 0; },
      withDub() { return Object.values(this.S.library.dubs || {}).reduce((a, n) => a + n, 0); },
      inPlace() { return this.k.inPlace === null ? !!this.S.settings.in_place : this.k.inPlace; },
      readOnly() {
        const w = Object.fromEntries((this.S.storage.folders || []).map(f => [f.name, f.writable]));
        return this.selRows.some(r => w[r.folder] === false);
      },
      query() { const k = this.k; return new URLSearchParams({ state: k.state, q: k.q, folder: k.folder, find: k.find, sort: k.sort, desc: k.desc }).toString(); },
      empty() { return this.S.loaded && !(this.S.library.states || {}).all; },
    },
    watch: {
      query() { this.k.sel = []; this.k.fixes = null; this.load(); },
      'S.revs.library'() { this.load(true); },
    },
    mounted() { this.load(); },
    methods: {
      // a dub that has to be heard first is not repaired from here
      open_(r) { return TF.KINDS.filter(k => (r[k] === 'todo' || r[k] === 'check' && k === 'dts') && (this.watch.includes(k) || k === this.k.find)); },
      // a finding that is not watched is seen only among all films; the second click goes back to where the user was
      look(k) {
        if (this.k.find === k) { this.k.find = ''; this.k.state = this.k.before || this.k.state; return; }
        if (!this.k.find) this.k.before = this.k.state;
        this.k.find = k; this.k.state = this.watch.includes(k) ? 'fix' : 'all';
      },
      fix(k) { const now = this.fixes; this.k.fixes = now.includes(k) ? now.filter(x => x !== k) : [...now, k]; },
      async load(quiet, more) {
        if (!quiet && !more) this.loading = true;
        const want = this.query, n = more ? this.rows.length : 0, no = this.asked = (this.asked || 0) + 1;
        const r = await api(`/api/library?${want}&offset=${n}&limit=${more ? 100 : Math.max(100, quiet ? this.rows.length : 100)}`);
        if (want !== this.query || no < this.got) return;      // an older answer never replaces a newer one
        this.got = no;
        this.loading = false;
        if (!r.ok) return;
        this.rows = more ? this.rows.concat(r.data.rows) : r.data.rows;
        this.total = r.data.total;
      },
      sortBy(col) {
        if (this.k.sort === col) this.k.desc = !this.k.desc;
        else { this.k.sort = col; this.k.desc = ['size', 'gap', 'dts'].includes(col); }
      },
      pick(row, i, ev) {
        // Shift marks everything between the last click and this one, as in HB Cluster
        const on = !this.picked.has(row.id), set = new Set(this.k.sel);
        const from = ev.shiftKey && this.last >= 0 ? Math.min(this.last, i) : i, to = ev.shiftKey && this.last >= 0 ? Math.max(this.last, i) : i;
        for (let x = from; x <= to; x++) { const r = this.rows[x]; if (r && this.free.includes(r)) on ? set.add(r.id) : set.delete(r.id); }
        this.k.sel = [...set]; this.last = i;
      },
      pickPage() { const ids = this.free.map(r => r.id), all = this.pageAll; this.k.sel = all ? this.k.sel.filter(i => !ids.includes(i)) : [...new Set([...this.k.sel, ...ids])]; },
      async pickEverything() { const r = await api(`/api/library/ids?${this.query}`); if (r.ok) this.k.sel = r.data.ids; },
      async check(body) {
        this.menu = false;
        const r = await api('/api/library/check', body || {});
        if (r.ok) { if (body && (body.listen || body.dubs || body.texts)) this.k.sel = []; TF.poll(); }
        else toast(t(r.data.detail === 'tools_missing' ? 'toast_no_tools' : 'toast_check_running'), 'warn');
      },
      async stop() { await api('/api/library/stop', {}); TF.poll(); },
      async send(ids, confirm, fixes) {
        if (this.busy) return;
        this.busy = true;
        const r = await api('/api/library/queue', { films: ids, in_place: this.inPlace, confirm: !!confirm, fixes: fixes || null });
        this.busy = false;
        if (!r.ok) return TF.fail(r);
        const s = r.data.skipped || {};
        if (r.data.added) toast(tn('toast_queued', r.data.added));
        if (s.confirm) toast(tn('toast_need_confirm', s.confirm), 'warn');
        if (s.listen) toast(tn('toast_need_listen', s.listen), 'warn');
        if (s.read) toast(tn('toast_need_read', s.read), 'warn');
        if (!r.data.added && !s.confirm && !s.listen && !s.read) toast(t('toast_nothing_queued'), 'warn');
        this.k.sel = this.k.sel.filter(i => !ids.includes(i));
        this.k.inPlace = null; this.k.fixes = null;
        TF.poll();
      },
      async leave() {
        const r = await api('/api/library/leave', { films: this.k.sel });
        if (!r.ok) return TF.fail(r);
        toast(tn('toast_left', r.data.changed)); this.k.sel = []; TF.poll();
      },
      sendRow(row) {
        if (row.dts === 'check') return TF.openWindow('film', row.id);       // a shifted core: first see what would change
        if (!this.inPlace || TF.confirmed('row' + row.id)) this.send([row.id], false, this.k.find ? [this.k.find] : null);
      },
      sendSel() {
        const hard = this.inPlace || this.allCheck;
        if (!hard || TF.confirmed('sel')) this.send(this.k.sel, this.allCheck, this.allCheck ? null : this.fixes);
      },
      open(row) { TF.openWindow('film', row.id); },
      words(row) { TF.openWindow('words', row.id); },
      stateChip(r) {
        if (r.job) return r.job.status === 'RUNNING' ? { c: 'hb-chip-run', t: t('st_running') } : { c: 'hb-chip-accent', t: t(r.job.status === 'PAUSED' ? 'st_paused' : 'st_queue') };
        return { fix: { c: '', t: t('st_fix') }, check: { c: 'hb-chip-warn', t: t('st_check') }, done: { c: 'hb-chip-ok', t: t('st_done') }, kept: { c: '', t: t('st_kept') },
          ok: { c: 'hb-chip-ok', t: t('st_ok') }, error: { c: 'hb-chip-bad', t: t('st_error') } }[r.state];
      },
      why(r) {
        if (r.job) return `#${r.job.id}`;
        if (r.state === 'check') return r.proposals.map(p => t('core_plays', p.text)).join('; ') || t(r.sync === 'check' ? 'why_listen' : r.text === 'check' ? 'why_read' : 'why_check');
        if (r.state === 'error') return r.error;
        if (r.state === 'done') return fmt.when(r.fixed_at);
        return r.reason.join('; ');
      },
    },
    template: `
<div class="space-y-3.5">
  <div class="hb-card hb-tab-head space-y-3" data-lib-head>
    <div class="flex items-center gap-1.5 flex-wrap">
      <span class="hb-eyebrow mr-1 w-full sm:w-auto">{{ t('state_lbl') }}</span>
      <div class="hb-states"><button v-for="p in pills" :key="p.id" type="button" class="hb-pill" :class="[p.tone ? 'hb-pill-' + p.tone : '', k.state === p.id ? 'is-on' : '']" :data-pill="p.id" @click="k.state = p.id">
        <span class="hb-pill-l">{{ t('st_' + p.id + '_f') }}<span class="hb-pill-sep">:</span></span><span class="hb-pill-n">{{ num(p.n) }}</span></button></div>
      <div class="flex items-center gap-2 ml-auto pt-1 sm:pt-0">
        <tf-sq icon="search" :label="t('search')" :class="k.searching || k.q ? 'is-on' : ''" @click="k.searching = !k.searching; k.searching || (k.q = '')" data-lib-search></tf-sq>
        <tf-sq icon="cog" :label="t('lib_settings')" @click="go('settings', 'library')"></tf-sq>
        <span class="hb-tb-sep"></span>
        <button v-if="c.running" type="button" class="hb-btn-sq hb-sq-main hb-sq-stop" @click="stop" data-lib-stop><tf-ico n="stop-sign"></tf-ico><span>{{ t('check_stop') }}</span></button>
        <div v-else class="relative flex">
          <button type="button" class="hb-btn-sq hb-sq-main hb-sq-pri !rounded-r-none" @click="check()" :disabled="!S.tools.ready" data-lib-check><tf-ico n="refresh"></tf-ico><span>{{ t('check_btn') }}</span></button>
          <button type="button" class="hb-btn-sq hb-sq-pri !rounded-l-none !border-l-0 !w-7 !min-w-0" @click.stop="menu = !menu" :aria-label="t('check_more')" :aria-expanded="menu" :disabled="!S.tools.ready"><tf-ico n="chevron-down" c="w-3.5 h-3.5"></tf-ico></button>
          <div v-if="menu" class="fixed inset-0 z-20" @click="menu = false"></div>
          <div v-if="menu" class="hb-menu absolute right-0 top-full mt-2 w-72 z-30">
            <button v-for="f in S.storage.folders" :key="f.name" type="button" class="hb-menu-item" @click="check({ folders: [f.name] })"><tf-ico n="folder"></tf-ico><span class="truncate">{{ t('check_folder', f.name) }}</span></button>
            <button type="button" class="hb-menu-item" @click="check({ again: true })"><tf-ico n="refresh"></tf-ico><span>{{ t('check_again_all') }}</span></button>
            <div v-if="withDub" class="border-t border-line my-1"></div>
            <button v-if="waiting" type="button" class="hb-menu-item" @click="check({ dubs: true })" :data-tip-text="t('dubs_check_h')" data-lib-dubs><tf-ico n="audio"></tf-ico><span class="flex-1 text-left">{{ tn('dubs_check', waiting) }}</span><span class="hb-tag">ALFA</span></button>
            <button v-if="withDub > waiting" type="button" class="hb-menu-item" @click="check({ dubs: true, again: true })" data-lib-dubs-again><tf-ico n="audio"></tf-ico><span class="flex-1 text-left">{{ t('dubs_check_again') }}</span><span v-if="!waiting" class="hb-tag">ALFA</span></button>
          </div>
        </div>
      </div>
    </div>
    <div class="flex items-center gap-2 flex-wrap">
      <span class="hb-eyebrow w-full sm:w-auto">{{ t('find_lbl') }}</span><div class="flex flex-wrap gap-1.5" role="group" :aria-label="t('find_lbl')" data-kinds><button v-for="x in kinds" :key="x.k" type="button" class="hb-chip cursor-pointer !h-7 !px-2.5" :class="k.find === x.k ? '!bg-accent !border-accent-text !text-on' : x.on && x.n ? 'hb-chip-accent' : x.n ? '' : 'opacity-50'" :aria-pressed="k.find === x.k" :data-kind="x.k" @click="look(x.k)" :data-tip-text="t('kind_' + x.k + '_d') + (x.on ? '' : ' ' + t('kind_off'))">{{ t('kind_' + x.k) }}<b class="font-mono ml-1">{{ num(x.n) }}</b></button></div>
      <select v-if="S.storage.folders.length > 1" v-model="k.folder" class="hb-field max-w-[12rem]" :aria-label="t('folder_lbl')"><option value="">{{ t('folder_all') }}</option><option v-for="f in S.storage.folders" :key="f.name" :value="f.name">{{ f.name }}</option></select>
      <select v-if="S.narrow" class="hb-field" :value="k.sort" @change="sortBy($event.target.value)" :aria-label="t('sort_lbl')"><option v-for="x in ['name', 'gap', 'dts', 'size', 'state']" :key="x" :value="x">{{ t('sort_' + x) }}</option></select>
      <input v-if="k.searching || k.q" v-model.trim="k.q" type="search" class="hb-field flex-1 min-w-[10rem]" :placeholder="t('search_film')" autofocus data-lib-q>
      <span v-if="S.library.saving > 0" class="text-xs text-mute ml-auto">{{ t('lib_saving') }} <b class="text-ok-text font-mono">{{ size(S.library.saving) }}</b></span>
    </div>
    <div v-if="c.running" class="hb-well px-3 py-2.5 space-y-2" data-lib-progress>
      <div class="flex items-center justify-between gap-3 text-xs">
        <span class="font-bold text-accent-text truncate">{{ c.phase === 'list' ? t('check_listing', num(c.total)) : t({ roles: 'check_hearing', sync: 'check_dubs', text: 'check_texts' }[c.deep] || 'check_reading', num(c.done), num(c.total)) }}</span>
        <span class="text-mute shrink-0">{{ t('check_found', num(c.found)) }}<template v-if="c.unchanged"> · {{ t('check_unchanged', num(c.unchanged)) }}</template></span>
      </div>
      <div class="hb-bar"><i class="is-check" :class="c.phase === 'list' ? 'hb-pulse' : ''" :style="{ width: (c.phase === 'list' ? 100 : percent) + '%' }"></i></div>
      <div class="text-[11px] text-faint font-mono truncate">{{ c.now }}</div>
    </div>
    <div v-for="w in c.warnings || []" :key="w.folder" class="hb-well border-warn px-3 py-2.5 text-xs text-warn-text flex gap-2"><tf-ico n="alert"></tf-ico><span>{{ t('warn_' + w.code, w.folder) }}</span></div>
  </div>

  <tf-state v-if="S.storage.known && !S.storage.folders.length" icon="folder" :title="t('no_folders')" :text="t('no_folders_text')"></tf-state>
  <tf-state v-else-if="empty && !c.running" icon="film" :title="t('lib_empty')" :text="t('lib_empty_text')"><button type="button" class="hb-btn hb-btn-pri" @click="check()" :disabled="!S.tools.ready"><tf-ico n="refresh"></tf-ico>{{ t('check_btn') }}</button></tf-state>
  <tf-state v-else-if="!loading && !rows.length && !empty" icon="check" :title="t(k.q || k.folder || k.find ? 'lib_none_filter' : 'lib_none_' + k.state)" :text="''"></tf-state>

  <div v-else-if="rows.length && !S.narrow" class="hb-card overflow-x-auto" data-lib-table>
    <table class="hb-tbl">
      <thead><tr>
        <th class="w-10"><input type="checkbox" class="hb-check" :checked="pageAll" :disabled="!free.length" @change="pickPage" :aria-label="t('pick_page')"></th>
        <template v-for="x in ['name', 'found', 'size', 'state']" :key="x"><th v-if="x === 'found' && !['gap', 'dts'].includes(k.find)" class="w-[38%]">{{ t('sort_found') }}</th><th v-else :class="{ name: 'w-[34%]', found: 'w-[38%]' }[x]"><button type="button" :class="k.sort === (x === 'found' ? k.find : x) ? 'is-on' : ''" @click="sortBy(x === 'found' ? k.find : x)">{{ t('sort_' + (x === 'found' ? k.find : x)) }}<tf-ico :n="k.sort === (x === 'found' ? k.find : x) && !k.desc ? 'chevron-up' : 'chevron-down'" c="w-3 h-3" :class="k.sort === (x === 'found' ? k.find : x) ? '' : 'opacity-30'"></tf-ico></button></th></template>
        <th></th></tr></thead>
      <tbody><tr v-for="(r, i) in rows" :key="r.id" :class="picked.has(r.id) ? 'is-sel' : ''" :data-film="r.id">
        <td><input type="checkbox" class="hb-check mt-1" :checked="picked.has(r.id)" :disabled="!free.includes(r)" @click="pick(r, i, $event)" :aria-label="t('pick_film', r.name)"></td>
        <td class="max-w-0"><button type="button" class="block max-w-full text-left font-bold text-ink hover:text-accent-text truncate cursor-pointer" @click="open(r)">{{ r.name }}</button><div class="text-[11px] text-mute font-mono truncate">{{ r.dir }}</div></td>
        <td><tf-found :f="r.found" :only="k.find ? [k.find] : watch" :dim="['done', 'kept'].includes(r.state) && !k.find"></tf-found></td>
        <td class="font-mono text-xs text-soft whitespace-nowrap">{{ size(r.size) }}<div class="text-mute text-[11px]">{{ len(r.duration) }}</div></td>
        <td class="min-w-[8.5rem]"><button v-if="r.job" type="button" class="hb-chip hb-chip-go" :class="stateChip(r).c" @click="reveal(r.job.id)">{{ stateChip(r).t }}<tf-ico n="chevron-right" c="w-3 h-3"></tf-ico></button>
          <span v-else class="hb-chip" :class="stateChip(r).c">{{ stateChip(r).t }}</span><div class="text-[11px] mt-1 leading-snug" :class="r.state === 'check' ? 'text-warn-text' : 'text-mute'">{{ why(r) }}</div></td>
        <td><div class="flex gap-1.5 justify-end">
          <tf-sq v-if="free.includes(r)" icon="queue-add" :label="t(r.dts === 'check' ? 'act_look' : 'act_queue')" :armed="'row' + r.id" :question="t('q_overwrite')" :disabled="busy" :class="r.dts === 'check' ? 'hb-sq-warn' : 'hb-sq-pri'" @click="sendRow(r)" size="w-5 h-5"></tf-sq>
          <tf-sq v-else-if="!r.job && r.sync === 'check' && watch.includes('sync')" icon="play" :label="t('act_listen')" class="hb-sq-warn" @click="open(r)" size="w-5 h-5"></tf-sq>
          <tf-sq v-else-if="!r.job && r.text === 'check'" icon="eye" :label="t('rd_open')" class="hb-sq-warn" @click="words(r)" size="w-5 h-5"></tf-sq>
          <tf-sq icon="info" :label="t('act_detail')" class="text-accent-text" @click="open(r)" size="w-5 h-5"></tf-sq></div></td>
      </tr></tbody>
    </table>
  </div>

  <div v-else-if="rows.length" class="space-y-2.5" data-lib-cards>
    <div v-for="(r, i) in rows" :key="r.id" class="hb-card p-3.5 space-y-2" :class="picked.has(r.id) ? '!border-accent-hi' : ''" :data-film="r.id">
      <div class="flex items-start gap-2.5"><input type="checkbox" class="hb-check mt-1" :checked="picked.has(r.id)" :disabled="!free.includes(r)" @click="pick(r, i, $event)" :aria-label="t('pick_film', r.name)">
        <button type="button" class="flex-1 min-w-0 text-left" @click="open(r)"><div class="font-bold text-sm text-ink break-words">{{ r.name }}</div><div class="text-[11px] text-mute font-mono truncate">{{ r.dir }} · {{ size(r.size) }} · {{ len(r.duration) }}</div></button>
        <button v-if="r.job" type="button" class="hb-chip hb-chip-go" :class="stateChip(r).c" @click="reveal(r.job.id)">{{ stateChip(r).t }}<tf-ico n="chevron-right" c="w-3 h-3"></tf-ico></button><span v-else class="hb-chip" :class="stateChip(r).c">{{ stateChip(r).t }}</span></div>
      <tf-found :f="r.found" :only="k.find ? [k.find] : watch" :dim="['done', 'kept'].includes(r.state) && !k.find" class="pl-6"></tf-found>
      <div v-if="why(r) && !r.job" class="text-xs pl-6" :class="r.state === 'check' ? 'text-warn-text' : 'text-mute'">{{ why(r) }}</div>
      <div class="flex gap-2 justify-end"><tf-sq v-if="free.includes(r)" icon="queue-add" :label="t('act_queue')" :armed="'row' + r.id" :question="t('q_overwrite')" :disabled="busy" :class="r.dts === 'check' ? 'hb-sq-warn' : 'hb-sq-pri'" class="!w-11 !h-11" @click="sendRow(r)" size="w-5 h-5"></tf-sq>
        <tf-sq v-else-if="!r.job && r.sync === 'check' && watch.includes('sync')" icon="play" :label="t('act_listen')" class="hb-sq-warn !w-11 !h-11" @click="open(r)" size="w-5 h-5"></tf-sq>
        <tf-sq v-else-if="!r.job && r.text === 'check'" icon="eye" :label="t('rd_open')" class="hb-sq-warn !w-11 !h-11" @click="words(r)" size="w-5 h-5"></tf-sq>
        <tf-sq icon="info" :label="t('act_detail')" class="!w-11 !h-11 text-accent-text" @click="open(r)" size="w-5 h-5"></tf-sq></div>
    </div>
  </div>
  <div v-if="rows.length && rows.length < total" class="text-center"><button type="button" class="hb-btn hb-btn-sec" @click="load(false, true)">{{ t('more_rows', num(rows.length), num(total)) }}</button></div>
  <div v-if="k.sel.length" class="h-28 sm:h-16"></div>

  <div v-if="k.sel.length" class="hb-dock" data-dock>
    <div class="text-xs text-soft"><b class="text-strong text-sm">{{ tn('selected', k.sel.length) }}</b><span v-if="selSaving && selRows.length === k.sel.length"> · {{ t('sel_saving', size(selSaving)) }}</span>
      <button v-if="k.sel.length < total && pageAll && rows.length < total" type="button" class="hb-link ml-2" @click="pickEverything">{{ t('pick_all', num(total)) }}</button></div>
    <span class="hb-tb-sep hidden sm:block"></span>
    <div v-if="selKinds.length > 1 && !allCheck" class="flex gap-1 flex-wrap" role="group" :aria-label="t('dock_fixes')" data-dock-fixes><button v-for="x in selKinds" :key="x" type="button" class="hb-chip cursor-pointer !h-7" :class="fixes.includes(x) ? 'hb-chip-accent' : 'opacity-60'" :aria-pressed="fixes.includes(x)" @click="fix(x)">{{ t('kind_' + x) }}</button></div>
    <div class="hb-seg" role="group" :aria-label="t('result_lbl')"><button type="button" :class="!inPlace ? 'is-on' : ''" @click="k.inPlace = false">{{ t('res_new') }}</button><button type="button" :class="inPlace ? 'is-on' : ''" @click="k.inPlace = true" data-overwrite>{{ t('res_over') }}</button></div>
    <button type="button" class="hb-btn" :class="S.arm === 'sel' ? 'hb-btn-warn hb-pulse' : 'hb-btn-pri'" :disabled="busy || readOnly || (!allCheck && !fixes.length)" @click="sendSel" data-send><tf-ico n="queue-add"></tf-ico>{{ S.arm === 'sel' ? (allCheck ? tn('q_confirm_cores', k.sel.length) : tn('q_overwrite_n', k.sel.length)) : t(allCheck ? 'act_confirm_cores' : 'act_queue') }}</button>
    <button v-if="allCheck" type="button" class="hb-btn hb-btn-sec" @click="leave" data-leave>{{ t('act_leave') }}</button>
    <tf-sq icon="audio" :label="t('hear_sel')" @click="check({ films: k.sel, listen: true })" data-hear></tf-sq>
    <tf-sq icon="sliders" :label="t('dubs_sel')" @click="check({ films: k.sel, dubs: true })" data-dubs-sel></tf-sq>
    <tf-sq v-if="selRows.some(r => r.text)" icon="doc" :label="t('rd_sel')" @click="check({ films: k.sel, texts: true })" data-read-sel></tf-sq>
    <tf-sq icon="refresh" :label="t('check_again_sel')" @click="check({ films: k.sel })"></tf-sq>
    <tf-sq icon="x" :label="t('unselect')" @click="k.sel = []"></tf-sq>
    <div v-if="readOnly" class="w-full text-xs text-warn-text text-center">{{ t('read_only_sel') }}</div>
  </div>
</div>`,
  };
})();
