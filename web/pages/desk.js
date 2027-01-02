// Settings → Application: updates, and in the Windows application also its folders and settings. In the container the folders are given
// by docker-compose.yml.
(() => {
  const { t, api, toast } = TF;
  const desk = () => TF.S.desktop || {};
  TF.desk = {
    // the usual window of Windows; it opens on the screen of the computer TrackForge runs on
    async add(source, path) {
      if (path === undefined) {
        const r = await api('/api/desktop/pick', {});
        if (!r.ok) { toast(t(r.data.detail === 'only_here' ? 'err_only_here' : 'err_' + (r.data.detail || 'unknown')), 'warn'); return null; }
        path = r.data.path;
        if (!path) return null;
      }
      const r = await api('/api/desktop/folders', { path, source: !!source });
      if (!r.ok) { toast(t('err_' + (r.data.detail || 'unknown')), 'warn'); return null; }
      toast(t('desk_added', r.data.name)); TF.poll();
      return r.data;
    },
    // a film (film, video, track) or a folder anywhere on this computer, for quick work: it does not become a part of the library. null = the window was closed
    async pick(what) {
      const r = await api('/api/desktop/pick', { what });
      if (!r.ok) { toast(t('err_' + (r.data.detail || 'unknown')), 'warn'); return null; }
      if (!r.data.path) return null;
      const q = await api('/api/desktop/quick', { path: r.data.path });
      if (!q.ok) { toast(t('err_' + (q.data.detail || 'unknown')), 'warn'); return null; }
      return q.data;
    },
    async show(path) { const r = await api('/api/desktop/show', { path }); if (!r.ok) toast(t('err_' + (r.data.detail || 'unknown')), 'warn'); },
    async drop(path) { const r = await api('/api/desktop/folders/drop', { path }); if (!r.ok) TF.fail(r); TF.poll(); },
    async act(action) { const r = await api('/api/desktop/do', { action }); if (!r.ok) toast(t('err_' + (r.data.detail || 'unknown')), 'warn'); TF.poll(); return r.ok; },
    async save(v) { const r = await api('/api/desktop', { values: v }); if (!r.ok) toast(t('err_' + (r.data.detail || 'unknown')), 'warn'); TF.poll(); return r.data; },
  };

  // connected folders; in the Windows application they can be added and removed here
  TF.parts['tf-folders'] = {
    props: { short: { type: Boolean, default: false } },
    data: () => ({ busy: false, typed: '', kind: false }),
    computed: {
      rows() { const s = this.S.storage, all = [...(s.folders || []).map(f => ({ ...f, source: false })), ...(s.sources || []).map(f => ({ ...f, source: true }))]; return all; },
      desk() { return this.S.desktop; },
    },
    methods: {
      used(f) { return f.total ? Math.round((f.total - f.free) / f.total * 100) : 0; },
      async add(source) { this.busy = true; await TF.desk.add(source); this.busy = false; },
      async type() { const r = await TF.desk.add(this.kind, this.typed); if (r) this.typed = ''; },
      drop(f) { if (TF.confirmed('fold' + f.path)) TF.desk.drop(f.path); },
    },
    template: `<div class="space-y-3" data-folders>
      <div v-for="f in rows" :key="f.path" class="hb-well p-3.5 space-y-2" :data-folder="f.name"><div class="flex items-center gap-2 flex-wrap"><tf-ico :n="f.source ? 'download' : 'folder'" class="text-accent-text"></tf-ico><b class="text-sm text-ink">{{ f.name }}</b><span class="hb-chip" :class="f.source ? 'hb-chip-accent' : f.writable ? 'hb-chip-ok' : 'hb-chip-warn'">{{ t(f.source ? 'fold_source' : f.writable ? 'can_write' : 'read_only') }}</span>
          <span class="ml-auto text-xs font-mono" :class="f.total ? 'text-mute' : 'text-warn-text'">{{ f.total ? t('free_of', size(f.free), size(f.total)) : t('fold_away') }}</span><tf-sq v-if="desk" icon="x" :label="t('desk_drop')" :armed="'fold' + f.path" :question="t('desk_q_drop')" class="hb-sq-danger" @click="drop(f)"></tf-sq></div>
        <template v-if="!short"><div class="hb-bar !h-1.5"><i :class="used(f) > 97 ? 'is-held' : 'is-check'" :style="{ width: used(f) + '%' }"></i></div></template><div class="text-[11px] text-faint font-mono break-all">{{ f.path }}</div></div>
      <template v-if="desk"><div class="flex gap-2 flex-wrap"><button type="button" class="hb-btn hb-btn-pri" :disabled="busy" @click="add(false)" data-desk-add><tf-ico n="folder"></tf-ico>{{ t('desk_add_lib') }}</button><button type="button" class="hb-btn hb-btn-sec" :disabled="busy" @click="add(true)" data-desk-add-source><tf-ico n="download"></tf-ico>{{ t('desk_add_src') }}</button></div>
        <p v-if="busy" class="text-xs text-accent-text hb-pulse">{{ t('desk_picking') }}</p><p class="hb-help">{{ t('desk_folders_h') }}</p>
        <form v-if="!short" class="flex gap-2 flex-wrap items-center" @submit.prevent="type"><input v-model.trim="typed" class="hb-field flex-1 min-w-[14rem] font-mono text-xs" :placeholder="t('desk_path_eg')" :aria-label="t('desk_typed')"><label class="flex items-center gap-1.5 text-xs text-soft"><input type="checkbox" class="hb-check" v-model="kind">{{ t('fold_source') }}</label><button type="submit" class="hb-btn hb-btn-sec" :disabled="!typed">{{ t('desk_add') }}</button></form></template>
      <div v-if="S.storage.known && !rows.length" class="hb-well !border-warn p-3 text-xs text-warn-text">{{ t(desk ? 'desk_no_folders' : 'no_folders_text') }}</div></div>`,
  };

  // updates: the same card for both, each has its own way (update.py, container.py)
  TF.parts['tf-update'] = {
    computed: {
      box() { return this.S.container; },
      u() { return this.box || desk().update || {}; },
      auto() { return this.box ? this.S.settings.auto_update !== false : desk().auto_update !== false; },
      line() {
        const u = this.u;
        if (u.state) return t('upd_' + u.state, u.version, Math.round((u.progress || 0) * 100));
        if (u.error) return t('upd_failed', u.error);
        if (u.version) return t('upd_found', u.version);
        return u.checked ? t('upd_none', TF.fmt.when(u.checked)) : t('upd_later');
      },
      back() { const l = this.u.last; return l && !l.ok && Date.now() / 1000 - l.at < 86400 * 7 ? t('upd_back', l.to, l.from) : ''; },
      // the container can exchange itself, or the user does it
      able() { return !this.box || !this.u.why; },
      ready() { return this.u.state === 'ready' || this.box && this.able && this.u.version && !this.u.state; },
    },
    methods: {
      set(on) { if (this.box) TF.save({ auto_update: on }); else TF.desk.save({ auto_update: on }); },
      async act(action) {
        if (!this.box) { TF.desk.act(action); return; }
        const r = await api('/api/update', { action });
        if (!r.ok) toast(t('err_' + (r.data.detail || 'unknown')), 'warn');
        TF.poll();
      },
    },
    template: `<div class="hb-card hb-grp" data-update><div class="hb-grp-h"><tf-ico n="download"></tf-ico>{{ t('upd_title') }}</div><tf-sw v-if="able" :on="auto" :label="t('upd_auto')" :k="box ? 'upd_auto_box_h' : 'upd_auto_h'" @set="set"></tf-sw>
      <div class="flex items-center gap-3 flex-wrap"><div class="text-sm flex-1 min-w-[14rem]" :class="u.error ? 'text-warn-text' : 'text-soft'" data-update-line>{{ line }}</div><button v-if="ready" type="button" class="hb-btn hb-btn-pri" @click="act('install')" data-update-now><tf-ico n="refresh"></tf-ico>{{ t('upd_now') }}</button><button v-else type="button" class="hb-btn hb-btn-sec" :disabled="!!u.state" @click="act('check')" data-update-check><tf-ico n="refresh"></tf-ico>{{ t('upd_check') }}</button></div>
      <div v-if="u.state === 'downloading'" class="hb-bar !h-1.5"><i class="is-check" :style="{ width: Math.round(u.progress * 100) + '%' }"></i></div><p v-if="back" class="text-xs text-warn-text">{{ back }}</p>
      <template v-if="!able"><p class="hb-help" :data-update-why="u.why">{{ t('upd_why_' + u.why) }}</p><pre v-if="u.why === 'no_socket'" class="hb-well p-3 text-xs font-mono text-soft overflow-x-auto">    volumes:\n      - /var/run/docker.sock:/var/run/docker.sock</pre></template>
      <div v-if="box && u.image" class="text-[11px] text-faint font-mono break-all">{{ u.image }}</div></div>`,
  };

  // Settings → Application of the Windows application
  TF.parts['tf-desk'] = {
    data: () => ({ restart: false }),
    computed: { d() { return desk(); } },
    methods: {
      async set(v) { const r = await TF.desk.save(v); this.restart = !!r.restart; },
      port(ev) { this.set({ port: Number(ev.target.value) || 0 }); },
      quit() { if (TF.confirmed('quit')) TF.desk.act('quit'); },
    },
    template: `<div class="space-y-4" data-desk><tf-update></tf-update>
      <div class="hb-card hb-grp"><div class="hb-grp-h"><tf-ico n="sliders"></tf-ico>{{ t('desk_run') }}</div><tf-sw :on="!!d.autostart" :label="t('desk_auto')" k="desk_auto_h" @set="set({ autostart: $event })"></tf-sw>
        <tf-sw :on="!!d.explorer" :label="t('desk_explorer')" k="desk_explorer_h" @set="set({ explorer: $event })"></tf-sw>
        <div class="hb-row"><div class="text-sm font-bold text-ink">{{ t('desk_window') }}</div><div class="hb-seg"><button v-for="x in ['app', 'browser']" :key="x" type="button" :class="d.window === x ? 'is-on' : ''" @click="set({ window: x })">{{ t('desk_window_' + x) }}</button></div></div>
        <tf-sw :on="!!d.lan" :label="t('desk_lan')" k="desk_lan_h" @set="set({ lan: $event })"></tf-sw><div v-if="d.address" class="text-xs text-soft" data-desk-address>{{ t('desk_lan_at') }} <b class="font-mono text-ink select-all">{{ d.address }}</b></div>
        <div class="hb-row"><label class="text-sm font-bold text-ink" for="desk-port">{{ t('desk_port') }}</label><input id="desk-port" type="number" min="1024" max="65535" class="hb-field w-28 font-mono text-right" :value="d.port" @change="port"></div><p v-if="d.real_port && d.port !== d.real_port && !restart" class="text-xs text-warn-text">{{ t('desk_port_taken', d.port, d.real_port) }}</p>
        <div v-if="restart" class="hb-well !border-warn p-3 flex items-center gap-3 flex-wrap text-xs text-warn-text"><span class="flex-1 min-w-[12rem]">{{ t('desk_restart') }}</span><button type="button" class="hb-btn hb-btn-sec" @click="act('restart')">{{ t('desk_restart_now') }}</button></div></div>
      <div class="hb-card hb-grp"><div class="hb-row"><div class="min-w-0"><div class="text-sm font-bold text-ink">{{ t('desk_quit') }}</div><div class="hb-help">{{ t('desk_quit_h') }}</div></div><button type="button" class="hb-btn" :class="S.arm === 'quit' ? 'hb-btn-warn hb-pulse' : 'hb-btn-sec'" @click="quit">{{ t(S.arm === 'quit' ? 'desk_quit_q' : 'desk_quit') }}</button></div>
        <div class="text-[11px] text-faint font-mono break-all">{{ d.program }}<br>{{ d.data }}</div></div></div>`,
    created() { this.act = TF.desk.act; },
  };
})();
