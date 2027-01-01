// Choosing a film, a folder or a separate track from the connected folders. The folder opened last is remembered for every purpose.
(() => {
  const { t, api, toast } = TF;
  const mem = { get(k) { try { return localStorage.getItem('tf-pick-' + k) || ''; } catch (e) { return ''; } }, set(k, v) { try { localStorage.setItem('tf-pick-' + k, v); } catch (e) { /* only a convenience */ } } };

  TF.parts['tf-pick'] = {
    props: { kind: { default: 'video' }, side: { default: 'good' }, title: String, hint: String, value: { default: '' } },
    emits: ['pick'],
    data: () => ({ d: { path: '', shown: '', dirs: [], files: [], parent: null }, q: '', loading: true, slow: false, newest: false, asking: false }),
    computed: {
      crumbs() {
        const parts = this.d.shown ? this.d.shown.split('/') : [], base = this.d.path.slice(0, this.d.path.length - this.d.shown.length);
        return parts.map((name, i) => ({ name, path: base + parts.slice(0, i + 1).join('/') }));
      },
      rows() {
        const words = this.q.toLowerCase().split(/\s+/).filter(Boolean), ok = x => words.every(w => x.name.toLowerCase().includes(w));
        const order = a => (this.newest ? [...a].sort((x, y) => (y.mtime || 0) - (x.mtime || 0)) : a);
        return { dirs: order(this.d.dirs.filter(ok)), files: order(this.d.files.filter(ok)) };
      },
      folder() { return this.kind === 'dir' || this.kind === 'out'; },
      place() { return this.kind === 'place'; },                       // a film, or the whole folder that is open
      natives() { return { dir: ['folder'], out: ['folder'], track: ['track'], place: ['film', 'folder'] }[this.kind] || ['video']; },
    },
    mounted() { this.newest = mem.get(this.side + '-new') === '1'; this.open(this.value || mem.get(this.side + '-' + this.kind)); },
    methods: {
      async open(path) {
        this.loading = true; this.slow = false;
        const wait = setTimeout(() => { this.slow = true; }, 1500);
        const r = await api('/api/browse?' + new URLSearchParams({ path: path || '', kind: this.kind }));
        clearTimeout(wait); this.loading = this.slow = false;
        if (!r.ok) return toast(t('err_' + (r.data.detail || 'folder_unreadable')), 'warn');
        this.d = r.data; this.q = '';
        mem.set(this.side + '-' + this.kind, this.d.path);
        if (this.$refs.list) this.$refs.list.scrollTop = 0;
        if (this.folder || this.place) this.$emit('pick', this.d.path, this.d);
      },
      sort() { this.newest = !this.newest; mem.set(this.side + '-new', this.newest ? '1' : ''); },
      // the Windows application: the usual window of Windows, a file or a folder from anywhere on the computer
      async own(what) {
        this.asking = true;
        const r = await TF.desk.pick(what);
        this.asking = false;
        if (!r) return;
        await this.open(r.path);
        if (what !== 'folder') this.$emit('pick', r.path, r);
      },
      async more() { const r = await TF.desk.add(this.kind !== 'out' && this.side !== 'good'); if (r) this.open(r.path); },      // the Windows application: one more folder
      choose(f) { if (!this.folder) this.$emit('pick', f.path, f); },
    },
    template: `
<div class="hb-well flex flex-col min-h-0" :data-pick="side">
  <div class="p-3 space-y-2 border-b border-line"><div v-if="title" class="hb-title flex items-center gap-2"><slot></slot>{{ title }}</div><p v-if="hint" class="hb-help">{{ hint }}</p>
    <div v-if="(S.desktop || {}).here" class="flex gap-2 items-center flex-wrap"><button v-for="x in natives" :key="x" type="button" class="hb-btn hb-btn-pri hb-btn-s" :disabled="asking" @click="own(x)" :data-pick-own="x"><tf-ico :n="x === 'folder' ? 'folder' : x === 'track' ? 'doc' : 'film'" c="w-3.5 h-3.5"></tf-ico>{{ t(x === 'folder' ? 'desk_own_folder' : 'desk_own_file') }}</button><span v-if="asking" class="text-xs text-accent-text hb-pulse">{{ t('desk_asking') }}</span></div>
    <div class="flex items-center gap-1 text-xs flex-wrap min-w-0"><button type="button" class="hb-link !no-underline px-1 py-1" @click="open('')">{{ t('pick_roots') }}</button><template v-for="(c, i) in crumbs" :key="c.path"><span class="text-faint">/</span><button type="button" class="px-1 py-1 font-semibold truncate max-w-[14rem] cursor-pointer" :class="i === crumbs.length - 1 ? 'text-ink' : 'text-accent-text'" @click="open(c.path)">{{ c.name }}</button></template></div>
    <div class="flex gap-2"><tf-sq icon="chevron-up" :label="t('pick_up')" :disabled="!d.path" @click="open(d.parent || '')"></tf-sq><input v-model.trim="q" type="search" class="hb-field flex-1 min-w-0" :placeholder="t('pick_filter')" :aria-label="t('pick_filter')"><tf-sq icon="clock" :label="t('pick_newest')" :class="newest ? 'is-on' : ''" @click="sort"></tf-sq></div></div>
  <div ref="list" class="overflow-y-auto h-[38vh] min-h-[11rem] p-1.5" :class="loading ? 'opacity-60' : ''">
    <div v-if="slow" class="p-3 text-xs text-warn-text hb-pulse">{{ t('pick_slow') }}</div>
    <button v-for="x in rows.dirs" :key="x.path" type="button" class="hb-menu-item !py-2" @click="open(x.path)"><tf-ico :n="x.source ? 'download' : 'folder'" class="text-accent-text"></tf-ico><span class="truncate flex-1">{{ x.name }}</span><span v-if="x.source" class="text-[11px] text-mute">{{ t('pick_source') }}</span><tf-ico n="chevron-right" c="w-3.5 h-3.5" class="text-faint"></tf-ico></button>
    <button v-for="x in rows.files" :key="x.path" type="button" class="hb-menu-item !py-2" :class="[value === x.path ? '!border-accent-line bg-accent-tint/60' : '', folder ? '!cursor-default opacity-70' : '']" :aria-pressed="value === x.path" @click="choose(x)" data-file><tf-ico :n="kind === 'track' ? 'doc' : 'film'" :class="value === x.path ? 'text-accent-text' : 'text-mute'"></tf-ico><span class="flex-1 min-w-0 break-words">{{ x.name }}</span><span class="text-[11px] text-mute font-mono shrink-0">{{ kind === 'track' ? Math.max(1, Math.round(x.size / 1024)) + ' kB' : size(x.size) }}</span></button>
    <button v-if="(S.desktop || {}).here && !d.path && !loading" type="button" class="hb-menu-item !py-2 text-accent-text" @click="more" data-pick-more><tf-ico n="plus"></tf-ico><span class="flex-1">{{ t(kind === 'out' || side === 'good' ? 'desk_add_lib' : 'desk_add_src') }}</span></button>
    <div v-if="!loading && !rows.dirs.length && !rows.files.length" class="p-6 text-center text-xs text-mute">{{ t(q ? 'nothing_filter' : 'pick_empty') }}</div>
    <div v-if="d.more" class="p-2 text-xs text-warn-text">{{ t('pick_more') }}</div>
  </div>
</div>`,
  };

  // one picker in a window: a separate track, a folder for the result, another film with a dub
  TF.parts['tf-pick-win'] = {
    props: { kind: String, side: String, title: String, hint: String, yes: String },
    emits: ['done', 'close'],
    data: () => ({ v: '' }),
    computed: { short() { return this.v.split(/[\\/]/).pop(); } },
    template: `<div class="hb-modal-ov !z-[56]" role="dialog" aria-modal="true" @click.self="$emit('close')"><div class="hb-card hb-modal hb-modal-m space-y-3" data-pick-win>
      <div class="hb-modal-head flex items-start gap-3"><div class="flex-1 text-base font-black text-strong">{{ title }}</div><tf-sq icon="x" :label="t('close')" @click="$emit('close')"></tf-sq></div>
      <tf-pick :kind="kind" :side="side" :hint="hint" :value="v" @pick="p => v = p"></tf-pick>
      <div class="hb-modal-foot flex items-center justify-end gap-2 flex-wrap"><span v-if="kind === 'place'" class="flex-1 min-w-0 text-xs truncate" :class="v ? 'text-ink font-bold' : 'text-faint'">{{ v ? t('place_now', short) : t('dub_not_chosen') }}</span><button type="button" class="hb-btn hb-btn-sec" @click="$emit('close')">{{ t('close') }}</button><button type="button" class="hb-btn hb-btn-pri" :disabled="!v" @click="$emit('done', v)" data-pick-yes>{{ yes || t('pick_yes') }}</button></div></div></div>`,
  };
})();
