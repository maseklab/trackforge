// Completed jobs.
(() => {
  const { t, tn, api, toast } = TF;
  const keep = Vue.reactive({ q: '', searching: false, sort: 'finished', desc: true, sel: [] });
  TF.pages.done = {
    data: () => ({ k: keep, rows: [], total: 0, all: 0, saved: 0, loaded: false, menu: false }),
    computed: { picked() { return new Set(this.k.sel); }, query() { const k = this.k; return new URLSearchParams({ q: k.q, sort: k.sort, desc: k.desc }).toString(); } },
    watch: { query() { this.load(); }, 'S.revs.done'() { this.load(); } },
    mounted() { this.load(); },
    methods: {
      async load(more) {
        const want = this.query, no = this.asked = (this.asked || 0) + 1, r = await api(`/api/done?${want}&offset=${more ? this.rows.length : 0}&limit=${more ? 100 : Math.max(100, this.rows.length)}`);
        if (!r.ok || want !== this.query || no < this.got) return;
        this.got = no;
        this.rows = more ? this.rows.concat(r.data.rows) : r.data.rows;
        Object.assign(this, { total: r.data.total, all: r.data.all, saved: r.data.saved, loaded: true });
      },
      sortBy(c) { if (this.k.sort === c) this.k.desc = !this.k.desc; else { this.k.sort = c; this.k.desc = c !== 'name'; } },
      pick(id) { this.k.sel = this.picked.has(id) ? this.k.sel.filter(x => x !== id) : [...this.k.sel, id]; },
      pickAll() { this.k.sel = this.k.sel.length === this.rows.length ? [] : this.rows.map(r => r.id); },
      async remove(ids, ask) {
        if (!TF.confirmed(ask)) return;
        const r = await api('/api/jobs/action', { ids, action: 'delete' });
        if (!r.ok) return TF.fail(r);
        this.k.sel = this.k.sel.filter(i => !ids.includes(i)); this.load(); TF.poll();
      },
      async clear() { if (!TF.confirmed('clear')) return; this.menu = false; const r = await api('/api/done', undefined, 'DELETE'); if (r.ok) { toast(tn('toast_cleared', r.data.removed)); TF.poll(); this.load(); } },
      open(id) { TF.openWindow('job', id); },
      chip(r) { return { fixed: 'hb-chip-ok', waiting: 'hb-chip-warn' }[r.outcome] || ''; },
    },
    template: `
<div class="space-y-3.5"><div class="hb-card hb-tab-head space-y-3"><div class="flex items-center gap-1.5 flex-wrap"><span class="hb-eyebrow mr-1">{{ t('state_lbl') }}</span>
    <span class="hb-pill hb-pill-ok !cursor-default">{{ t('done_count') }} {{ num(total) }}<template v-if="total !== all"> / {{ num(all) }}</template></span><span v-if="saved > 0" class="text-xs text-mute ml-2">{{ t('done_saved') }} <b class="text-ok-text font-mono">{{ size(saved) }}</b></span>
    <div class="flex items-center gap-2 ml-auto"><tf-sq icon="search" :label="t('search')" :class="k.searching ? 'is-on' : ''" @click="k.searching = !k.searching; k.searching || (k.q = '')"></tf-sq>
      <div v-if="all" class="relative"><tf-sq icon="dots" :label="t('more')" @click.stop="menu = !menu"></tf-sq><div v-if="menu" class="fixed inset-0 z-20" @click="menu = false"></div><div v-if="menu" class="hb-menu absolute right-0 top-full mt-2 w-64 z-30"><button type="button" class="hb-menu-item hb-menu-item-danger" :class="S.arm === 'clear' ? 'is-armed' : ''" @click="clear"><tf-ico n="trash"></tf-ico>{{ t(S.arm === 'clear' ? 'q_clear_done' : 'clear_done') }}</button></div></div></div></div>
    <input v-if="k.searching" v-model.trim="k.q" type="search" class="hb-field w-full" :placeholder="t('search_film')" autofocus></div>
  <tf-state v-if="loaded && !rows.length" icon="clock" :title="t(k.q ? 'nothing_filter' : 'done_empty')" :text="k.q ? '' : t('done_empty_text')"></tf-state>
  <div v-else-if="rows.length && !S.narrow" class="hb-card overflow-x-auto"><table class="hb-tbl"><thead><tr><th class="w-10"><input type="checkbox" class="hb-check" :checked="k.sel.length > 0 && k.sel.length === rows.length" @change="pickAll" :aria-label="t('pick_page')"></th>
      <th v-for="x in ['finished', 'name', 'size', 'seconds']" :key="x" :class="x === 'name' ? 'w-1/2' : ''"><button type="button" :class="k.sort === x ? 'is-on' : ''" @click="sortBy(x)">{{ t('dsort_' + x) }}<tf-ico :n="k.sort === x && !k.desc ? 'chevron-up' : 'chevron-down'" c="w-3 h-3" :class="k.sort === x ? '' : 'opacity-30'"></tf-ico></button></th><th></th></tr></thead>
    <tbody><tr v-for="r in rows" :key="r.id" :class="[picked.has(r.id) ? 'is-sel' : '', S.flash === r.id ? 'hb-flash' : '']" :data-job="r.id"><td><input type="checkbox" class="hb-check mt-1" :checked="picked.has(r.id)" @click="pick(r.id)" :aria-label="t('pick_film', r.name)"></td>
      <td class="whitespace-nowrap font-mono text-xs"><span class="text-mute">#{{ r.id }}</span><div class="text-soft">{{ when(r.finished) }}</div></td>
      <td class="max-w-0"><button type="button" class="block max-w-full truncate text-left font-bold text-ink hover:text-accent-text cursor-pointer" @click="open(r.id)">{{ r.name }}</button><div class="flex flex-wrap gap-1.5 mt-1.5"><span class="hb-chip" :class="chip(r)">{{ t(r.kind === 'dub' && r.outcome === 'fixed' ? 'out_made' : 'out_' + r.outcome) }}</span><span v-for="x in r.fixes" :key="x" class="hb-chip hb-chip-accent">{{ t('job_' + x) }}</span><span v-if="r.outcome === 'fixed'" class="hb-chip" :class="r.in_place ? 'hb-chip-warn' : ''">{{ t(r.in_place ? 'res_over_s' : 'res_new_s') }}</span></div><div v-if="r.out_name && !r.in_place" class="text-[11px] text-mute font-mono mt-1 truncate">{{ r.out_name }}</div><div v-if="r.reason && r.outcome !== 'waiting'" class="text-[11px] text-mute mt-1">{{ r.reason }}</div></td>
      <td class="font-mono text-xs whitespace-nowrap"><template v-if="r.size_after">{{ size(r.size_before) }} → {{ size(r.size_after) }}<div v-if="r.size_before - r.size_after > 1048576" class="text-ok-text">−{{ size(r.size_before - r.size_after) }}</div></template><span v-else class="text-mute">{{ t('unchanged') }}</span></td>
      <td class="font-mono text-xs text-soft whitespace-nowrap">{{ dur(r.seconds) }}</td>
      <td><div class="flex gap-1.5 justify-end"><tf-sq icon="info" :label="t('act_detail')" class="text-accent-text" size="w-5 h-5" @click="open(r.id)"></tf-sq><tf-sq icon="trash" :label="t('act_hist_delete')" :armed="'hd' + r.id" :question="t('q_delete')" class="text-bad-line" @click="remove([r.id], 'hd' + r.id)"></tf-sq></div></td></tr></tbody></table></div>
  <div v-else class="space-y-2.5"><div v-for="r in rows" :key="r.id" class="hb-card p-3.5 space-y-2" :class="S.flash === r.id ? 'hb-flash' : ''" :data-job="r.id"><div class="flex justify-between gap-2 text-xs font-mono text-mute"><span>#{{ r.id }} · {{ when(r.finished) }}</span><span class="hb-chip" :class="chip(r)">{{ t(r.kind === 'dub' && r.outcome === 'fixed' ? 'out_made' : 'out_' + r.outcome) }}</span></div>
      <button type="button" class="block text-left font-bold text-sm text-ink break-words" @click="open(r.id)">{{ r.name }}</button><div class="flex flex-wrap gap-1.5"><span v-for="x in r.fixes" :key="x" class="hb-chip hb-chip-accent">{{ t('job_' + x) }}</span><span v-if="r.outcome === 'fixed'" class="hb-chip" :class="r.in_place ? 'hb-chip-warn' : ''">{{ t(r.in_place ? 'res_over_s' : 'res_new_s') }}</span><span v-if="r.size_before - r.size_after > 1048576 && r.size_after" class="hb-chip hb-chip-ok font-mono">−{{ size(r.size_before - r.size_after) }}</span></div>
      <div class="flex gap-2 justify-end"><tf-sq icon="info" :label="t('act_detail')" class="!w-11 !h-11 text-accent-text" size="w-5 h-5" @click="open(r.id)"></tf-sq><tf-sq icon="trash" :label="t('act_hist_delete')" :armed="'hd' + r.id" :question="t('q_delete')" class="!w-11 !h-11 text-bad-line" @click="remove([r.id], 'hd' + r.id)"></tf-sq></div></div></div>
  <div v-if="rows.length && rows.length < total" class="text-center"><button type="button" class="hb-btn hb-btn-sec" @click="load(true)">{{ t('more_rows', num(rows.length), num(total)) }}</button></div>
  <div v-if="k.sel.length" class="h-24"></div><div v-if="k.sel.length" class="hb-dock"><b class="text-strong text-sm">{{ tn('selected', k.sel.length) }}</b><span class="hb-tb-sep"></span><tf-sq icon="trash" :label="t('act_hist_delete')" armed="dsel" :question="tn('q_delete_n', k.sel.length)" class="hb-sq-danger" @click="remove(k.sel, 'dsel')"></tf-sq><tf-sq icon="x" :label="t('unselect')" @click="k.sel = []"></tf-sq></div>
</div>`,
  };
})();
