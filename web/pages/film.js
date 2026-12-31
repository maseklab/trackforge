// Window with one film: what was found, what would be done and what it means.
(() => {
  const { t, api, toast } = TF;
  TF.parts['tf-film'] = {
    data: () => ({ d: null, inPlace: false, fixes: [], busy: false }),
    computed: {
      can() { return this.d && !this.d.job && ['fix', 'check'].includes(this.d.state); },
      kinds() { return this.d ? ['gap', 'dts'].filter(k => ['todo', 'check'].includes(this.d[k])) : []; },
      needsYes() { return this.fixes.includes('dts') && this.d.dts === 'check'; },
      writable() { const f = (this.S.storage.folders || []).find(x => x.name === this.d.folder); return !f || f.writable; },
    },
    mounted() { this.load(); },
    methods: {
      async load() {
        const r = await api(`/api/library/${this.S.film}`);
        if (!r.ok) return this.close();
        this.d = r.data; this.inPlace = !!this.S.settings.in_place; this.fixes = [...this.kinds];
      },
      close() { TF.closeWindow('film'); },
      toggle(k) { this.fixes = this.fixes.includes(k) ? this.fixes.filter(x => x !== k) : [...this.fixes, k]; },
      async send() {
        if ((this.inPlace || this.needsYes) && !TF.confirmed('film')) return;
        this.busy = true;
        const r = await api('/api/library/queue', { films: [this.d.id], in_place: this.inPlace, fixes: this.fixes, confirm: this.needsYes });
        this.busy = false;
        if (!r.ok || !r.data.added) return toast(t('toast_nothing_queued'), 'warn');
        toast(TF.tn('toast_queued', 1)); TF.poll(); this.close();
      },
      async leave() { const r = await api('/api/library/leave', { films: [this.d.id] }); if (!r.ok) return TF.fail(r); toast(TF.tn('toast_left', 1)); TF.poll(); this.close(); },
      async again() { const r = await api('/api/library/check', { films: [this.d.id] }); if (r.ok) { toast(t('toast_checking')); this.close(); } else toast(t('toast_check_running'), 'warn'); },
    },
    template: `
<div class="hb-modal-ov" role="dialog" aria-modal="true" @click.self="close"><div v-if="d" class="hb-card hb-modal hb-modal-m space-y-4" data-film-window>
  <div class="hb-modal-head flex items-start gap-3"><div class="min-w-0 flex-1"><div class="text-base font-black text-strong break-words">{{ d.name }}</div><div class="text-[11px] text-mute font-mono break-all mt-0.5">{{ d.path }}</div></div>
    <tf-sq icon="x" :label="t('close')" @click="close"></tf-sq></div>
  <div class="flex flex-wrap gap-1.5"><span class="hb-chip font-mono">{{ size(d.size) }}</span><span class="hb-chip font-mono">{{ len(d.duration) }}</span><span class="hb-chip"><tf-ico n="folder" c="w-3 h-3"></tf-ico>{{ d.folder }}</span>
    <span v-if="d.links > 1" class="hb-dev is-info" :data-tip-text="t('tip_links')">{{ t('linked') }}</span></div>
  <div v-if="d.error" class="hb-well border-bad p-3 text-xs text-bad-text break-words">{{ d.error }}<div class="text-mute font-mono text-[11px] mt-1">{{ d.error_detail }}</div></div>

  <section v-if="d.gap || d.found.gaps.length" class="hb-well p-4 space-y-2.5">
    <div class="flex items-center gap-3"><button v-if="can && kinds.includes('gap') && kinds.length > 1" type="button" role="switch" :aria-checked="fixes.includes('gap')" :aria-label="t('fix_gap')" @click="toggle('gap')" class="hb-sw" :class="fixes.includes('gap') ? 'is-on' : ''"><i></i></button><div class="hb-title">{{ t('fix_gap') }}</div></div>
    <p class="hb-help">{{ t('fix_gap_text') }}</p>
    <ul class="space-y-1.5"><li v-for="(g, i) in d.found.gaps" :key="i" class="text-xs flex flex-wrap gap-x-2 gap-y-0.5"><b class="text-ink">{{ g.lang }} {{ g.label }}</b><span class="text-warn-text">{{ t('from_ms', ms(g.ms)) }}</span><span class="text-mute">{{ t(g.settled ? 'how_settled' : 'how_' + g.method) }}</span></li>
      <li v-for="(g, i) in d.found.lost" :key="'l' + i" class="text-xs flex flex-wrap gap-x-2"><b class="text-ink">{{ g.lang }} {{ g.label }}</b><span class="text-warn-text">{{ t('early_ms', ms(g.ms)) }}</span><span class="text-mute">{{ t('how_lost') }}</span></li></ul>
  </section>
  <section v-if="d.found.pairs.length" class="hb-well p-4 space-y-2.5" :class="d.dts === 'check' ? '!border-warn' : ''">
    <div class="flex items-center gap-3"><button v-if="can && kinds.includes('dts') && kinds.length > 1" type="button" role="switch" :aria-checked="fixes.includes('dts')" :aria-label="t('fix_dts')" @click="toggle('dts')" class="hb-sw" :class="fixes.includes('dts') ? 'is-on' : ''"><i></i></button><div class="hb-title flex-1">{{ t('fix_dts') }}</div><b class="text-ok-text font-mono text-xs">{{ t('saves', size(d.saving)) }}</b></div>
    <p class="hb-help">{{ t('fix_dts_text') }}</p>
    <ul class="space-y-1.5"><li v-for="(p, i) in d.found.pairs" :key="i" class="text-xs"><b class="text-ink">{{ p.lang }} {{ p.hd }}</b> <span class="text-mute">+ {{ p.core }} · {{ size(p.saving) }}</span></li></ul>
    <div v-for="(p, i) in d.proposals" :key="'pr' + i" class="border-t border-line pt-2.5 space-y-1"><div class="text-xs font-bold text-warn-text">{{ t('core_plays', p.text) }}</div><div v-for="(n, x) in p.notes" :key="x" class="text-xs" :class="n.warn ? 'text-warn-text' : 'text-mute'">{{ n.text }}</div></div>
  </section>
  <div v-for="x in d.reason" :key="x" class="text-xs text-mute">{{ t('kept_because') }} {{ x }}</div>
  <div v-if="!d.found.gaps.length && !d.found.lost.length && !d.found.pairs.length && !d.error" class="text-sm text-ok-text font-bold flex items-center gap-2"><tf-ico n="check"></tf-ico>{{ t('film_ok') }}</div>

  <section v-if="can" class="space-y-2"><div class="hb-eyebrow">{{ t('result_lbl') }}</div>
    <div class="grid sm:grid-cols-2 gap-2"><button type="button" class="hb-choice" :class="!inPlace ? 'is-on' : ''" @click="inPlace = false"><div class="hb-title">{{ t('res_new') }}</div><div class="hb-help mt-0.5">{{ t('res_new_text') }}</div></button>
      <button type="button" class="hb-choice" :class="inPlace ? 'is-on' : ''" @click="inPlace = true"><div class="hb-title">{{ t('res_over') }}</div><div class="hb-help mt-0.5">{{ t('res_over_text') }}</div></button></div>
    <div v-if="!writable" class="text-xs text-warn-text">{{ t('read_only_film') }}</div></section>
  <div v-if="d.jobs.length" class="text-xs text-mute flex flex-wrap gap-2 items-center">{{ t('film_jobs') }}<button v-for="j in d.jobs" :key="j.id" type="button" class="hb-link px-2 py-2 -my-2" @click="reveal(j.id, j.status === 'COMPLETED')">#{{ j.id }}</button></div>
  <div class="hb-modal-foot flex items-center justify-end gap-2"><tf-sq icon="refresh" :label="t('check_again_one')" @click="again"></tf-sq>
    <button v-if="can && d.dts === 'check'" type="button" class="hb-btn hb-btn-sec" @click="leave" data-film-leave>{{ t('act_leave') }}</button>
    <button v-if="can" type="button" class="hb-btn" :class="S.arm === 'film' ? 'hb-btn-warn hb-pulse' : 'hb-btn-pri'" :disabled="busy || !fixes.length || !writable" @click="send" data-film-send><tf-ico n="queue-add"></tf-ico>{{ S.arm === 'film' ? t(inPlace ? 'q_overwrite' : 'q_core') : t(needsYes ? 'act_confirm_core' : 'act_queue') }}</button>
    <button v-else type="button" class="hb-btn hb-btn-sec" @click="close">{{ t('close') }}</button></div>
</div></div>`,
  };
})();
