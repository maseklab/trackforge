// Window with one film of the library: its tracks, what was found, what would be done and what it means.
(() => {
  const { t, tn, api, toast } = TF;
  TF.parts['tf-film'] = {
    data: () => ({ d: null, inPlace: false, fixes: [], drop: [], busy: false, all: false }),
    computed: {
      found() { return this.d ? TF.KINDS.filter(k => this.d[k]) : []; },
      kinds() { return this.d ? TF.KINDS.filter(k => ['todo', 'check'].includes(this.d[k])) : []; },
      can() { return this.d && !this.d.job && !this.d.error && this.kinds.length > 0; },
      send_() { return this.fixes.filter(k => k !== 'roles' || this.drop.length); },
      needsYes() { return this.fixes.includes('dts') && this.d.dts === 'check'; },
      writable() { const f = (this.S.storage.folders || []).find(x => x.name === this.d.folder); return !f || f.writable; },
      nothing() { return !this.found.length && !this.d.error; },
      subs() { const s = this.d.found.subs || {}; return ['ass', 'empty', 'twice', 'forced'].filter(k => (s[k] || []).length).map(k => ({ k, langs: [...new Set(s[k])].join(', ') })); },
      junk() { const c = this.d.found.clean || {}; return [c.title && t('fnd_title') + ': ' + c.title, c.tags && t('fnd_tags_n', c.tags), c.attachments && t('fnd_att_n', c.attachments), c.pictures && t('fnd_pic')].filter(Boolean); },
      style() { const y = this.d.found.style || {}; return [y.order && t('fnd_order'), y.names && t('fnd_names_n', y.names), y.defaults && t('fnd_defaults_n', y.defaults)].filter(Boolean); },
    },
    mounted() { this.load(); },
    methods: {
      async load() {
        const r = await api(`/api/library/${this.S.film}`);
        if (!r.ok) return this.close();
        this.d = r.data; this.inPlace = !!this.S.settings.in_place;
        const w = this.S.settings.watch || [];
        this.fixes = this.kinds.filter(k => w.includes(k)); if (!this.fixes.length) this.fixes = [...this.kinds];
        this.drop = this.d.found.roles.map(x => x.idx);
      },
      close() { TF.closeWindow('film'); },
      toggle(k) { this.fixes = this.fixes.includes(k) ? this.fixes.filter(x => x !== k) : [...this.fixes, k]; },
      flip(i) { this.drop = this.drop.includes(i) ? this.drop.filter(x => x !== i) : [...this.drop, i]; },
      async send() {
        if ((this.inPlace || this.needsYes) && !TF.confirmed('film')) return;
        this.busy = true;
        const r = await api('/api/library/queue', { films: [this.d.id], in_place: this.inPlace, fixes: this.send_, confirm: this.needsYes, drop: this.send_.includes('roles') ? this.drop : null });
        this.busy = false;
        if (!r.ok || !r.data.added) return toast(t('toast_nothing_queued'), 'warn');
        toast(tn('toast_queued', 1)); TF.poll(); this.close();
      },
      async leave() { const r = await api('/api/library/leave', { films: [this.d.id] }); if (!r.ok) return TF.fail(r); toast(tn('toast_left', 1)); TF.poll(); this.close(); },
      async again(listen) { const r = await api('/api/library/check', { films: [this.d.id], listen: !!listen }); if (r.ok) { toast(t(listen ? 'toast_hearing' : 'toast_checking')); TF.poll(); this.close(); } else toast(t('toast_check_running'), 'warn'); },
      // the tracks by hand: the same page as for a film with a dub, only without the second film
      async edit() { const r = await api('/api/dubs', { good: this.d.path }); if (!r.ok) return toast(t('err_' + (r.data.detail || 'unknown')), 'warn'); this.S.film = 0; TF.go('dubs', String(r.data.id)); },
      flags(x) { return [['forced', 'fl_forced'], ['comment', 'fl_comment'], ['vi', 'fl_vi'], ['hi', 'fl_hi'], ['default', 'fl_default']].filter(f => x[f[0]]).map(f => t(f[1])); },
    },
    template: `
<div class="hb-modal-ov" role="dialog" aria-modal="true" @click.self="close"><div v-if="d" class="hb-card hb-modal hb-modal-m space-y-4" data-film-window>
  <div class="hb-modal-head flex items-start gap-3"><div class="min-w-0 flex-1"><div class="text-base font-black text-strong break-words">{{ d.name }}</div><div class="text-[11px] text-mute font-mono break-all mt-0.5">{{ d.path }}</div></div>
    <tf-sq icon="x" :label="t('close')" @click="close"></tf-sq></div>
  <div class="flex flex-wrap gap-1.5"><span class="hb-chip font-mono">{{ size(d.size) }}</span><span class="hb-chip font-mono">{{ len(d.duration) }}</span><span class="hb-chip"><tf-ico n="folder" c="w-3 h-3"></tf-ico>{{ d.folder }}</span>
    <span v-if="d.links > 1" class="hb-dev is-info" :data-tip-text="t('tip_links')">{{ t('linked') }}</span><span v-if="d.heard" class="hb-dev is-info" :data-tip-text="t('tip_heard')">{{ t('heard') }}</span></div>
  <div v-if="d.error" class="hb-well border-bad p-3 text-xs text-bad-text break-words">{{ d.error }}<div class="text-mute font-mono text-[11px] mt-1">{{ d.error_detail }}</div></div>

  <section v-if="d.tracks.audio.length || d.tracks.subs.length" class="hb-well p-3 text-xs" data-film-tracks><div v-for="g in ['audio', 'subs']" :key="g" v-show="d.tracks[g].length" class="py-1"><div class="flex flex-wrap gap-1.5 items-center"><span class="hb-eyebrow !text-[11px] w-16">{{ t('trk_' + g) }}</span><span v-for="x in (all || d.tracks[g].length < 9 ? d.tracks[g] : d.tracks[g].slice(0, 8))" :key="x.idx" class="hb-tag" :data-tip-text="[x.title, ...flags(x)].filter(Boolean).join(' · ') || ('[' + x.idx + ']')"><span>{{ x.lang }} {{ x.label }}</span><span v-if="x.forced || x.comment || x.vi || x.hi" class="hb-tag-sub">{{ flags(x)[0] }}</span></span><button v-if="!all && d.tracks[g].length > 8" type="button" class="hb-link" @click="all = true">+{{ d.tracks[g].length - 8 }}</button></div></div>
    <div class="flex gap-2 mt-2 flex-wrap"><button type="button" class="hb-btn hb-btn-sec hb-btn-s" @click="edit" data-film-edit><tf-ico n="pencil" c="w-3.5 h-3.5"></tf-ico>{{ t('film_edit') }}</button><button type="button" class="hb-btn hb-btn-sec hb-btn-s" :disabled="S.check.running" @click="again(true)" :data-tip-text="t('film_hear_h')" data-film-hear><tf-ico n="audio" c="w-3.5 h-3.5"></tf-ico>{{ t('film_hear') }}</button></div></section>

  <section v-for="k in found" :key="k" class="hb-well p-4 space-y-2.5" :class="d[k] === 'check' ? '!border-warn' : ''" :data-find="k">
    <div class="flex items-center gap-3"><button v-if="can && kinds.includes(k)" type="button" role="switch" :aria-checked="fixes.includes(k)" :aria-label="t('fix_' + k)" @click="toggle(k)" class="hb-sw" :class="fixes.includes(k) ? 'is-on' : ''"><i></i></button><div class="hb-title flex-1">{{ t('fix_' + k) }}</div><b v-if="k === 'dts'" class="text-ok-text font-mono text-xs">{{ t('saves', size(d.saving)) }}</b></div>
    <p class="hb-help">{{ t('fix_' + k + '_text') }}</p>
    <ul v-if="k === 'gap'" class="space-y-1.5"><li v-for="(g, i) in d.found.gaps" :key="i" class="text-xs flex flex-wrap gap-x-2 gap-y-0.5"><b class="text-ink">{{ g.lang }} {{ g.label }}</b><span class="text-warn-text">{{ t('from_ms', ms(g.ms)) }}</span><span class="text-mute">{{ t(g.settled ? 'how_settled' : 'how_' + g.method) }}</span></li>
      <li v-for="(g, i) in d.found.lost" :key="'l' + i" class="text-xs flex flex-wrap gap-x-2"><b class="text-ink">{{ g.lang }} {{ g.label }}</b><span class="text-warn-text">{{ t('early_ms', ms(g.ms)) }}</span><span class="text-mute">{{ t('how_lost') }}</span></li></ul>
    <template v-if="k === 'dts'"><ul class="space-y-1.5"><li v-for="(p, i) in d.found.pairs" :key="i" class="text-xs"><b class="text-ink">{{ p.lang }} {{ p.hd }}</b> <span class="text-mute">+ {{ p.core }} · {{ size(p.saving) }}</span></li></ul>
      <div v-for="(p, i) in d.proposals" :key="'pr' + i" class="border-t border-line pt-2.5 space-y-1"><div class="text-xs font-bold text-warn-text">{{ t('core_plays', p.text) }}</div><div v-for="(n, x) in p.notes" :key="x" class="text-xs" :class="n.warn ? 'text-warn-text' : 'text-mute'">{{ n.text }}</div></div></template>
    <div v-if="k === 'ac3'" class="flex flex-wrap gap-1.5"><span v-for="a in d.found.ac3" :key="a.idx" class="hb-tag"><span>{{ a.lang }} {{ a.label }}</span></span></div>
    <ul v-if="k === 'roles'" class="space-y-1"><li v-for="a in d.found.roles" :key="a.idx"><label class="flex items-center gap-2 text-xs cursor-pointer"><input type="checkbox" class="hb-check" :checked="drop.includes(a.idx)" :disabled="!can || !fixes.includes('roles')" @change="flip(a.idx)"><b class="text-ink">[{{ a.idx }}] {{ a.lang }} {{ a.label }}</b><span class="text-mute">{{ t('role_' + a.role) }}<template v-if="a.title"> · {{ a.title }}</template></span></label></li></ul>
    <ul v-if="k === 'subs'" class="space-y-1 text-xs"><li v-for="x in subs" :key="x.k"><b class="text-ink">{{ x.langs }}</b> <span class="text-mute">{{ t('how_' + x.k) }}</span></li></ul>
    <ul v-if="k === 'clean'" class="space-y-1 text-xs text-soft"><li v-for="x in junk" :key="x" class="break-words">{{ x }}</li></ul>
    <ul v-if="k === 'style'" class="space-y-1 text-xs text-soft"><li v-for="x in style" :key="x">{{ x }}</li></ul>
  </section>
  <div v-for="x in d.reason" :key="x" class="text-xs text-mute">{{ t('kept_because') }} {{ x }}</div>
  <div v-if="nothing" class="text-sm text-ok-text font-bold flex items-center gap-2"><tf-ico n="check"></tf-ico>{{ t('film_ok') }}</div>

  <section v-if="can" class="space-y-2"><div class="hb-eyebrow">{{ t('result_lbl') }}</div>
    <div class="grid sm:grid-cols-2 gap-2"><button type="button" class="hb-choice" :class="!inPlace ? 'is-on' : ''" @click="inPlace = false"><div class="hb-title">{{ t('res_new') }}</div><div class="hb-help mt-0.5">{{ t('res_new_text') }}</div></button>
      <button type="button" class="hb-choice" :class="inPlace ? 'is-on' : ''" @click="inPlace = true"><div class="hb-title">{{ t('res_over') }}</div><div class="hb-help mt-0.5">{{ t('res_over_text') }}</div></button></div>
    <div v-if="!writable" class="text-xs text-warn-text">{{ t('read_only_film') }}</div></section>
  <div v-if="d.jobs.length" class="text-xs text-mute flex flex-wrap gap-2 items-center">{{ t('film_jobs') }}<button v-for="j in d.jobs" :key="j.id" type="button" class="hb-link px-2 py-2 -my-2" @click="reveal(j.id, j.status === 'COMPLETED')">#{{ j.id }}</button></div>
  <div class="hb-modal-foot flex items-center justify-end gap-2"><tf-sq icon="refresh" :label="t('check_again_one')" @click="again(false)"></tf-sq>
    <button v-if="can && d.dts === 'check'" type="button" class="hb-btn hb-btn-sec" @click="leave" data-film-leave>{{ t('act_leave') }}</button>
    <button v-if="can" type="button" class="hb-btn" :class="S.arm === 'film' ? 'hb-btn-warn hb-pulse' : 'hb-btn-pri'" :disabled="busy || !send_.length || !writable" @click="send" data-film-send><tf-ico n="queue-add"></tf-ico>{{ S.arm === 'film' ? t(inPlace ? 'q_overwrite' : 'q_core') : t(needsYes ? 'act_confirm_core' : 'act_queue') }}</button>
    <button v-else type="button" class="hb-btn hb-btn-sec" @click="close">{{ t('close') }}</button></div>
</div></div>`,
  };
})();
