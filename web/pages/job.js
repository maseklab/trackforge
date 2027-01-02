// Window with one job: what is set, what was done to every track, its log. A job that does not run can be changed here.
(() => {
  const { t, api, toast } = TF;
  TF.parts['tf-job'] = {
    data: () => ({ d: null, log: null, inPlace: false, fixes: [], busy: false }),
    computed: {
      dub() { return this.d && this.d.kind === 'dub'; },
      editable() { return this.d && !this.dub && ['WAITING', 'PAUSED', 'ERROR', 'CANCELLED'].includes(this.d.status); },
      changed() { return this.editable && (this.inPlace !== this.d.in_place || this.fixes.length !== this.d.fixes.length); },
      saved() { return this.d.size_before - this.d.size_after; },
      toolIcon() { return TF.toolIcon(this.d.tool); },
    },
    watch: { 'S.revs.queue'() { this.load(true); }, 'S.revs.done'() { this.load(true); } },
    mounted() { this.load(); },
    methods: {
      async load(quiet) {
        const r = await api(`/api/jobs/${this.S.job}`);
        if (!r.ok) return this.close();
        this.d = r.data;
        if (!quiet) { this.inPlace = r.data.in_place; this.fixes = [...r.data.fixes]; }
      },
      close() { TF.closeWindow('job'); },
      async save() {
        if (this.inPlace && !this.d.in_place && !TF.confirmed('job')) return;
        this.busy = true;
        const r = await api(`/api/jobs/${this.d.id}`, { in_place: this.inPlace, fixes: this.fixes });
        this.busy = false;
        if (!r.ok) return toast(t('toast_job_runs'), 'warn');
        toast(t('toast_saved')); this.close();
      },
      async again() {
        this.busy = true;
        const r = await api('/api/jobs/action', { ids: [this.d.id], action: 'requeue' });
        this.busy = false;
        if (!r.ok) return TF.fail(r);
        if (!r.data.changed) return toast(t('toast_not_requeued'), 'warn');
        TF.poll(); this.close();
      },
      async openLog() { const r = await api(`/api/logs/history?days=30&job=${this.d.id}`); this.log = r.ok ? r.data.rows : []; },
      words() { const id = this.d.words.film; this.S.job = 0; TF.openWindow('words', id); },
      film() { const id = this.d.film_id; this.S.job = 0; TF.go('library'); TF.openWindow('film', id); },
      tool() { const id = this.d.tool; this.S.job = 0; TF.go('tools', id); },
      show() { TF.desk.show(this.d.out_path); },
      pair() { const id = this.d.dub_id; this.S.job = 0; TF.go('dubs', String(id)); },
    },
    template: `
<div class="hb-modal-ov" role="dialog" aria-modal="true" @click.self="close"><div v-if="d" class="hb-card hb-modal hb-modal-m space-y-4" data-job-window>
  <div class="hb-modal-head flex items-start gap-3"><div class="min-w-0 flex-1"><div class="flex items-center gap-2 flex-wrap"><span class="hb-chip font-mono">ID:{{ d.id }}</span><span v-if="d.outcome" class="hb-chip" :class="{ fixed: 'hb-chip-ok', waiting: 'hb-chip-warn', kept: '', nothing: '' }[d.outcome]">{{ t(dub && d.outcome === 'fixed' ? 'out_made' : 'out_' + d.outcome) }}</span><span v-if="d.by" class="hb-dev is-info" :data-tip-text="t('by_tip', d.by)" data-by><tf-ico n="key" c="w-3 h-3"></tf-ico>{{ d.by }}</span></div>
    <div class="text-base font-black text-strong break-words mt-1.5">{{ d.name }}</div><div class="text-[11px] text-mute font-mono break-all mt-0.5">{{ d.path }}</div></div><tf-sq icon="x" :label="t('close')" @click="close"></tf-sq></div>

  <template v-if="editable"><section v-if="!d.tool && (d.fixes.length > 1 || fixes.length > 1)" class="hb-well p-4 space-y-3"><div class="hb-title">{{ t('job_what') }}</div>
      <tf-sw v-for="x in d.fixes" :key="x" :on="fixes.includes(x)" :label="t('fix_' + x)" @set="fixes = $event ? [...fixes, x] : fixes.filter(y => y !== x)"></tf-sw></section>
    <section class="space-y-2"><div class="hb-eyebrow">{{ t('result_lbl') }}</div><div class="grid sm:grid-cols-2 gap-2"><button type="button" class="hb-choice" :class="!inPlace ? 'is-on' : ''" @click="inPlace = false"><div class="hb-title">{{ t('res_new') }}</div><div class="hb-help mt-0.5">{{ t('res_new_text') }}</div></button>
      <button type="button" class="hb-choice" :class="inPlace ? 'is-on' : ''" @click="inPlace = true"><div class="hb-title">{{ t('res_over') }}</div><div class="hb-help mt-0.5">{{ t('res_over_text') }}</div></button></div></section></template>

  <section class="hb-well p-4 space-y-3"><div class="flex items-center gap-2"><div class="hb-title flex-1 flex items-center gap-2"><tf-ico v-if="d.tool" :n="toolIcon" class="text-accent-text"></tf-ico>{{ t(dub ? 'job_dub_tracks' : d.tool ? 'tool_' + d.tool : 'job_found') }}</div><button v-if="d.tool" type="button" class="hb-btn hb-btn-sec hb-btn-s" @click="tool" data-job-tool-open>{{ t('job_open_tool') }}</button><button v-if="dub && d.dub_id" type="button" class="hb-btn hb-btn-sec hb-btn-s" @click="pair" data-job-pair><tf-ico n="pencil" c="w-3.5 h-3.5"></tf-ico>{{ t('job_open_dub') }}</button></div><template v-if="dub"><div v-if="d.found.dub" class="text-xs text-soft break-words">+ {{ d.found.dub }}</div><tf-dub-tracks v-if="d.found.audio" :f="d.found"></tf-dub-tracks></template><template v-else><div v-if="d.said" class="text-xs text-soft break-words">{{ d.said }}</div><tf-found :f="d.found" :only="d.fixes"></tf-found></template><div v-for="x in d.confirmed_text" :key="x" class="text-xs text-mute">{{ t('confirmed') }}: {{ x }}</div></section>

  <section v-if="d.outcome" class="hb-well p-4 space-y-3" data-job-result><div class="hb-title">{{ t('job_result') }}</div>
    <ul class="space-y-1.5"><li v-for="(x, i) in [...d.result.gap, ...d.result.dts]" :key="i" class="text-xs flex gap-2"><tf-ico :n="x.ok ? 'check' : 'info'" :class="x.ok ? 'text-ok-text' : 'text-mute'"></tf-ico><span class="text-soft">{{ t('track_no', x.track) + (x.lang ? ' ' + x.lang : '') + (x.ms ? ' (' + ms(x.ms) + ')' : '') + ' – ' + x.text }}</span></li><li v-for="(x, i) in d.result.more" :key="'m' + i" class="text-xs flex gap-2"><tf-ico :n="x.warn ? 'alert' : 'check'" :class="x.warn ? 'text-warn-text' : 'text-ok-text'"></tf-ico><span class="text-soft">{{ x.text }}</span></li></ul>
    <button v-if="d.words" type="button" class="hb-btn hb-btn-sec hb-btn-s" @click="words" data-job-words><tf-ico n="eye" c="w-3.5 h-3.5"></tf-ico>{{ t('rd_open') }}</button>
    <div v-if="d.outcome === 'fixed'" class="text-xs text-mute flex gap-2"><tf-ico n="shield"></tf-ico><span>{{ t(dub ? 'job_dub_checked' : 'job_checked') }}</span></div>
    <div v-if="d.outcome === 'waiting'" class="text-xs text-warn-text">{{ t('job_waits_text') }} <button type="button" class="hb-link" @click="film">{{ t('job_open_film') }}</button></div>
    <div v-if="d.outcome === 'nothing'" class="text-xs text-mute">{{ t('job_nothing_text') }}</div>
    <div v-if="d.reason" class="text-xs text-mute">{{ t('kept_because') }} {{ d.reason }}</div>
    <div v-if="d.out_path" class="text-[11px] font-mono text-mute break-all">{{ d.out_path }}</div><button v-if="d.out_path && (S.desktop || {}).here" type="button" class="hb-btn hb-btn-sec hb-btn-s" @click="show" data-job-show><tf-ico n="folder" c="w-3.5 h-3.5"></tf-ico>{{ t('desk_show') }}</button>
    <div v-if="d.outcome === 'fixed'" class="flex flex-wrap gap-1.5"><span class="hb-chip font-mono">{{ size(d.size_before) }} → {{ size(d.size_after) }}</span><span v-if="saved > 1048576" class="hb-chip hb-chip-ok font-mono">−{{ size(saved) }}</span><span class="hb-chip font-mono"><tf-ico n="clock" c="w-3 h-3"></tf-ico>{{ dur(d.seconds) }}</span></div></section>
  <section v-else-if="d.reason" class="hb-well !border-bad p-4 space-y-2"><div class="hb-title text-bad-text hb-cap">{{ d.reason }}</div><div v-if="d.detail" class="text-[11px] font-mono text-mute break-words whitespace-pre-wrap">{{ d.detail }}</div></section>

  <section><button v-if="!log" type="button" class="hb-btn hb-btn-sec hb-btn-s" @click="openLog"><tf-ico n="doc"></tf-ico>{{ t('job_log') }}</button>
    <div v-else class="hb-well p-2 font-mono text-[11px] max-h-64 overflow-auto"><div v-if="!log.length" class="text-mute p-2">{{ t('log_empty') }}</div><div v-for="(r, i) in log" :key="i" class="hb-log-row" :class="{ warn: 'text-warn-text', error: 'text-bad-text' }[r.level]"><span class="text-mute">{{ when(r.ts) }}</span><span></span><span class="hb-log-msg">{{ r.msg }}</span></div></div></section>
  <div class="hb-modal-foot flex justify-end gap-2"><button v-if="changed" type="button" class="hb-btn" :class="S.arm === 'job' ? 'hb-btn-warn hb-pulse' : 'hb-btn-pri'" :disabled="busy || !fixes.length" @click="save"><tf-ico n="check"></tf-ico>{{ S.arm === 'job' ? t('q_overwrite') : t('save') }}</button><button v-else-if="['ERROR', 'CANCELLED'].includes(d.status)" type="button" class="hb-btn hb-btn-pri" :disabled="busy" @click="again" data-job-again><tf-ico n="refresh"></tf-ico>{{ t('act_requeue') }}</button><button type="button" class="hb-btn hb-btn-sec" @click="close">{{ t('close') }}</button></div>
</div></div>`,
  };
})();
