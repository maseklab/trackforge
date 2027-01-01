// Window with the subtitles that were read from pictures: the captions it is not sure of with their picture, to be put right by hand.
(() => {
  const { t, tn, api, toast } = TF;
  TF.parts['tf-read'] = {
    data: () => ({ d: null, track: '', which: 'doubt', q: '', rows: [], total: 0, seen: [], inPlace: false, busy: false }),
    computed: {
      x() { return (this.d && this.d.texts) || { tracks: [] }; },
      tracks() { return this.x.tracks.filter(r => r.status === 'read'); },
      now() { return this.tracks.find(r => r.file === this.track); },
      added() { return this.x.state === 'added'; },
      left() { return this.tracks.reduce((a, r) => a + r.doubt, 0); },
      // what is in the film already goes there again only when somebody has changed it
      can() { return this.d && !this.d.job && (!this.added || this.x.edited); },
    },
    watch: { which() { this.load(); }, q() { clearTimeout(this.timer); this.timer = setTimeout(() => this.load(), 250); } },
    async mounted() {
      const r = await api(`/api/library/${this.S.words}`);
      if (!r.ok || !r.data.texts) return this.close();
      this.d = r.data; this.inPlace = this.added || !!this.S.settings.in_place;
      const first = this.tracks.find(x => x.doubt) || this.tracks.find(x => x.role !== 'forced') || this.tracks[0];
      if (!first) return this.close();
      if (!first.doubt) this.which = 'all';
      this.pick(first.file);
    },
    methods: {
      close() { TF.closeWindow('words'); },
      name(r) { return TF.langName(r.lang) + (r.role === 'forced' ? ' · ' + t('fl_forced') : r.role === 'sdh' ? ' · SDH' : ''); },
      pick(file) { this.track = file; this.seen = []; this.load(); },
      async load(more) {
        const no = this.asked = (this.asked || 0) + 1, p = new URLSearchParams({ track: this.track, which: this.which, q: this.q, offset: more ? this.rows.length : 0 });
        const r = await api(`/api/library/${this.d.id}/texts?${p}`);
        if (no !== this.asked) return;
        if (!r.ok) return TF.fail(r);
        this.rows = more ? this.rows.concat(r.data.rows) : r.data.rows; this.total = r.data.total;
      },
      async send(body) {
        const r = await api(`/api/library/${this.d.id}/texts`, { track: this.track, ...body });
        if (!r.ok) { TF.fail(r); return false; }
        this.d = r.data;
        return true;
      },
      async write(row, ev) {
        const v = ev.target.value;
        if (v === row.text) return;
        if (await this.send({ texts: { [row.n]: v } })) { row.text = v; row.doubt = false; this.seen.push(row.n); }
      },
      async good(row) { if (await this.send({ done: [row.n] })) { row.doubt = false; this.seen.push(row.n); } },
      async allGood() { const ids = this.rows.filter(r => r.doubt).map(r => r.n); if (ids.length && await this.send({ done: ids })) this.rows.forEach(r => { r.doubt = false; }); },
      async put() {
        if ((this.inPlace || this.left) && !TF.confirmed('words')) return;
        this.busy = true;
        const r = await api(`/api/library/${this.d.id}/texts`, { add: true, in_place: this.inPlace });
        this.busy = false;
        if (!r.ok) return toast(t('toast_nothing_queued'), 'warn');
        toast(tn('toast_queued', 1)); TF.poll(); this.close();
      },
    },
    template: `
<div class="hb-modal-ov" role="dialog" aria-modal="true" @click.self="close"><div v-if="d" class="hb-card hb-modal hb-modal-m space-y-4" data-read-window>
  <div class="hb-modal-head flex items-start gap-3"><div class="min-w-0 flex-1"><div class="flex items-center gap-2"><div class="text-base font-black text-strong">{{ t('rd_title') }}</div><span class="hb-tag">ALFA</span></div><div class="text-xs text-soft break-words mt-0.5">{{ d.name }}</div></div><tf-sq icon="x" :label="t('close')" @click="close"></tf-sq></div>
  <p class="hb-help">{{ t('rd_text') }}</p>
  <div v-if="tracks.length > 1" class="flex flex-wrap gap-1.5" role="group" :aria-label="t('trk_subs')"><button v-for="r in tracks" :key="r.file" type="button" class="hb-chip cursor-pointer !h-8 !px-2.5" :class="track === r.file ? 'hb-chip-accent' : ''" :aria-pressed="track === r.file" @click="pick(r.file)" :data-read-track="r.file">{{ name(r) }}<b class="font-mono ml-1.5">{{ num(r.cues) }}</b><span v-if="r.doubt" class="text-warn-text ml-1.5">{{ r.doubt }}?</span></button></div>
  <div v-if="now" class="flex items-center gap-2 flex-wrap"><div class="hb-seg" role="group"><button type="button" :class="which === 'doubt' ? 'is-on' : ''" @click="which = 'doubt'" data-read-doubt>{{ t('rd_doubt', num(now.doubt)) }}</button><button type="button" :class="which === 'all' ? 'is-on' : ''" @click="which = 'all'" data-read-all>{{ t('rd_all', num(now.cues)) }}</button></div>
    <input v-model.trim="q" type="search" class="hb-field flex-1 min-w-[9rem]" :placeholder="t('rd_search')" :aria-label="t('rd_search')"></div>
  <div v-if="!rows.length" class="hb-well p-5 text-sm text-center" :class="q ? 'text-mute' : 'text-ok-text font-bold'">{{ t(q ? 'nothing_filter' : 'rd_none') }}</div>
  <ul class="space-y-2.5"><li v-for="r in rows" :key="track + r.n" class="hb-well p-3 space-y-2" :class="r.doubt ? '!border-warn' : ''" :data-cue="r.n">
    <img v-if="r.pic" :src="'data:image/png;base64,' + r.pic" :alt="t('rd_picture')" class="max-w-full max-h-28 rounded-lg">
    <textarea class="hb-field w-full !text-sm leading-relaxed" :rows="Math.max(1, r.text.split('\\n').length)" :value="r.text" @change="write(r, $event)" :aria-label="t('rd_field')" spellcheck="false"></textarea>
    <div class="flex items-center gap-2 text-[11px] text-mute"><span class="font-mono">{{ dur(r.a) }}</span><span v-if="r.doubt" class="text-warn-text">{{ t('rd_sure', Math.round(r.sure * 100)) }}</span><span v-else-if="seen.includes(r.n)" class="text-ok-text flex items-center gap-1"><tf-ico n="check" c="w-3.5 h-3.5"></tf-ico>{{ t('rd_done') }}</span>
      <button v-if="r.doubt" type="button" class="hb-btn hb-btn-sec hb-btn-s ml-auto" @click="good(r)" data-read-good><tf-ico n="check" c="w-3.5 h-3.5"></tf-ico>{{ t('rd_good') }}</button></div></li></ul>
  <div v-if="rows.length < total" class="text-center"><button type="button" class="hb-btn hb-btn-sec hb-btn-s" @click="load(true)">{{ t('more_rows', num(rows.length), num(total)) }}</button></div>
  <div v-if="which === 'doubt' && rows.filter(r => r.doubt).length > 1" class="text-center"><button type="button" class="hb-link text-xs" @click="allGood" data-read-allgood>{{ t('rd_allgood') }}</button></div>
  <div class="hb-modal-foot flex items-center justify-end gap-2 flex-wrap"><div v-if="can && !added" class="hb-seg mr-auto" role="group" :aria-label="t('result_lbl')"><button type="button" :class="!inPlace ? 'is-on' : ''" @click="inPlace = false">{{ t('res_new') }}</button><button type="button" :class="inPlace ? 'is-on' : ''" @click="inPlace = true">{{ t('res_over') }}</button></div>
    <button v-if="can" type="button" class="hb-btn" :class="S.arm === 'words' ? 'hb-btn-warn hb-pulse' : 'hb-btn-pri'" :disabled="busy" @click="put" data-read-add><tf-ico n="queue-add"></tf-ico>{{ S.arm === 'words' ? (inPlace ? t('q_overwrite') : tn('rd_q_left', left)) : t(added ? 'rd_save' : 'rd_add') }}</button><button type="button" class="hb-btn hb-btn-sec" @click="close">{{ t('close') }}</button></div>
</div></div>`,
  };
})();
