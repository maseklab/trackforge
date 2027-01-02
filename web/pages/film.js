// Window with one film of the library: its tracks, what was found, what would be done and what it means.
(() => {
  const { t, tn, api, toast } = TF;
  // what was read in the picture subtitles of a film
  TF.parts['tf-texts'] = { props: { x: Object }, methods: { lang: a => TF.langName(a) }, template: `<ul class="space-y-1"><li v-for="a in x.tracks" :key="a.file" class="text-xs flex flex-wrap gap-x-2"><b class="text-ink">{{ lang(a.lang) }}<template v-if="a.role !== 'full'"> · {{ a.role === 'sdh' ? 'SDH' : t('fl_' + a.role) }}</template></b>
    <span v-if="a.status === 'read'" class="text-soft">{{ t(x.state === 'added' ? 'rd_st_added' : 'rd_st_read', num(a.cues)) }}</span><span v-else class="text-warn-text">{{ t('why_text_' + (a.status === 'strange' ? 'strange' : 'unread')) }}</span><span v-if="a.status === 'read' && a.doubt" class="text-warn-text">{{ tn('rd_left', a.doubt) }}</span></li></ul>` };
  TF.parts['tf-film'] = {
    data: () => ({ d: null, inPlace: false, fixes: [], drop: [], busy: false, all: false }),
    computed: {
      found() { return this.d ? TF.KINDS.filter(k => this.d[k]) : []; },
      kinds() { return this.d ? TF.KINDS.filter(k => this.d[k] === 'todo' || this.d[k] === 'check' && k === 'dts') : []; },
      can() { return this.d && !this.d.job && !this.d.error && this.kinds.length > 0; },
      send_() { return this.fixes.filter(k => k !== 'roles' || this.drop.length); },
      needsYes() { return this.fixes.includes('dts') && this.d.dts === 'check'; },
      writable() { const f = (this.S.storage.folders || []).find(x => x.name === this.d.folder); return !f || f.writable; },
      nothing() { return !this.found.length && !this.d.error; },
      // the dubs are shown also when they fit: then it is said how well
      dubs() { return this.d.dubs || { state: '', tracks: [] }; },
      texts() { return this.d.texts; },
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
      async leave(kind) { const r = await api('/api/library/leave', { films: [this.d.id], kind: kind || 'dts' }); if (!r.ok) return TF.fail(r); toast(tn('toast_left', 1)); TF.poll(); this.close(); },
      words() { const id = this.d.id; this.S.film = 0; TF.openWindow('words', id); },
      async again(listen, dubs, texts) { const r = await api('/api/library/check', { films: [this.d.id], listen: !!listen, dubs: !!dubs, texts: !!texts }); if (r.ok) { toast(t(texts ? 'toast_texts' : dubs ? 'toast_dubs' : listen ? 'toast_hearing' : 'toast_checking')); TF.poll(); this.close(); } else toast(t('toast_check_running'), 'warn'); },
      // the page of dubs with the film as both films: there the dub can be heard at every place and put in order by hand
      async listen() { const r = await api(`/api/library/${this.d.id}/dub`, {}); if (!r.ok) return toast(t('err_' + (r.data.detail || 'unknown')), 'warn'); this.S.film = 0; TF.go('dubs', String(r.data.id)); },
      // the tracks by hand: the same page as for a film with a dub, only without the second film
      async edit() { const r = await api('/api/dubs', { good: this.d.path }); if (!r.ok) return toast(t('err_' + (r.data.detail || 'unknown')), 'warn'); this.S.film = 0; TF.go('dubs', String(r.data.id)); },
      tools() { TF.toolPlace({ path: this.d.path, name: this.d.name }); this.S.film = 0; TF.go('tools'); },
      flags(x) { return [['forced', 'fl_forced'], ['comment', 'fl_comment'], ['vi', 'fl_vi'], ['hi', 'fl_hi'], ['default', 'fl_default']].filter(f => x[f[0]]).map(f => t(f[1])); },
    },
    template: `
<div class="hb-modal-ov" role="dialog" aria-modal="true" @click.self="close"><div v-if="d" class="hb-card hb-modal hb-modal-m space-y-4" data-film-window>
  <div class="hb-modal-head flex items-start gap-3"><div class="min-w-0 flex-1"><div class="text-base font-black text-strong break-words">{{ d.name }}</div><div class="text-[11px] text-mute font-mono break-all mt-0.5">{{ d.path }}</div></div>
    <tf-sq icon="x" :label="t('close')" @click="close"></tf-sq></div>
  <div class="flex flex-wrap gap-1.5"><span class="hb-chip font-mono">{{ size(d.size) }}</span><span class="hb-chip font-mono">{{ len(d.duration) }}</span><span class="hb-chip"><tf-ico n="folder" c="w-3 h-3"></tf-ico>{{ d.folder }}</span>
    <span v-if="d.links > 1" class="hb-dev is-info" :data-tip-text="t('tip_links')">{{ t('linked') }}</span><span v-if="d.heard" class="hb-dev is-info" :data-tip-text="t('tip_heard')">{{ t('heard') }}</span></div>
  <div v-if="d.error" class="hb-well !border-bad p-3.5 space-y-2.5" data-film-error><div class="text-sm font-bold text-bad-text hb-cap">{{ d.error }}</div><p class="hb-help">{{ t(d.slow ? 'film_slow_h' : 'film_bad_h') }}</p>
    <button type="button" class="hb-btn hb-btn-sec" @click="again(false)" data-film-again><tf-ico n="refresh"></tf-ico>{{ t('film_read_again') }}</button>
    <details v-if="!d.slow && d.error_detail" class="text-xs"><summary class="hb-link !no-underline inline-block py-1">{{ t('film_bad_more') }}</summary><div class="text-mute font-mono text-[11px] break-words mt-1">{{ d.error_detail }}</div></details></div>

  <section v-if="d.tracks.audio.length || d.tracks.subs.length" class="hb-well p-3 text-xs" data-film-tracks><div v-for="g in ['audio', 'subs']" :key="g" v-show="d.tracks[g].length" class="py-1"><div class="flex flex-wrap gap-1.5 items-center"><span class="hb-eyebrow !text-[11px] w-16">{{ t('trk_' + g) }}</span><span v-for="x in (all || d.tracks[g].length < 9 ? d.tracks[g] : d.tracks[g].slice(0, 8))" :key="x.idx" class="hb-tag" :data-tip-text="[x.title, ...flags(x)].filter(Boolean).join(' · ') || ('[' + x.idx + ']')"><span>{{ x.lang }} {{ x.label }}</span><span v-if="x.forced || x.comment || x.vi || x.hi" class="hb-tag-sub">{{ flags(x)[0] }}</span></span><button v-if="!all && d.tracks[g].length > 8" type="button" class="hb-link" @click="all = true">+{{ d.tracks[g].length - 8 }}</button></div></div>
    <div class="flex gap-2 mt-2 flex-wrap"><button type="button" class="hb-btn hb-btn-sec hb-btn-s" @click="edit" data-film-edit><tf-ico n="pencil" c="w-3.5 h-3.5"></tf-ico>{{ t('film_edit') }}</button><button type="button" class="hb-btn hb-btn-sec hb-btn-s" @click="tools" data-film-tools><tf-ico n="wrench" c="w-3.5 h-3.5"></tf-ico>{{ t('film_tools') }}</button><button type="button" class="hb-btn hb-btn-sec hb-btn-s" :disabled="S.check.running" @click="again(true)" :data-tip-text="t('film_hear_h')" data-film-hear><tf-ico n="audio" c="w-3.5 h-3.5"></tf-ico>{{ t('film_hear') }}</button></div></section>

  <section v-if="dubs.state && !d.error && !(found.includes('sync'))" class="hb-well p-3 text-xs space-y-1.5" data-film-dubs><div class="flex items-center gap-2"><span class="hb-eyebrow !text-[11px] flex-1">{{ t('dubs_title') }}</span><span class="hb-tag">ALFA</span></div>
    <div v-if="dubs.state === 'wait'" class="text-mute">{{ t('dubs_wait') }}</div><div v-else-if="dubs.tag === 'verified' && !dubs.tracks.length" class="text-ok-text flex gap-2"><tf-ico n="check"></tf-ico>{{ t('dubs_tag') }}</div>
    <div v-for="x in dubs.tracks" :key="x.idx" class="flex gap-2"><tf-ico :n="x.status === 'unknown' ? 'info' : 'check'" :class="x.status === 'unknown' ? 'text-mute' : 'text-ok-text'"></tf-ico><span class="text-soft"><b class="text-ink">{{ x.lang }} {{ x.label }}</b> {{ x.text }}</span></div>
    <button type="button" class="hb-btn hb-btn-sec hb-btn-s" :disabled="S.check.running" @click="again(false, true)" data-film-measure><tf-ico n="sliders" c="w-3.5 h-3.5"></tf-ico>{{ t(dubs.state === 'wait' ? 'dubs_measure' : 'dubs_measure_again') }}</button></section>

  <section v-if="texts && !found.includes('text') && !d.error" class="hb-well p-3 text-xs space-y-1.5" data-film-texts><div class="flex items-center gap-2"><span class="hb-eyebrow !text-[11px] flex-1">{{ t('rd_title') }}</span><span class="hb-tag">ALFA</span></div>
    <tf-texts :x="texts"></tf-texts><button type="button" class="hb-btn hb-btn-s" :class="texts.doubt ? 'hb-btn-pri' : 'hb-btn-sec'" @click="words" data-film-words><tf-ico n="eye" c="w-3.5 h-3.5"></tf-ico>{{ t('rd_open') }}</button></section>

  <section v-for="k in found" :key="k" class="hb-well p-4 space-y-2.5" :class="d[k] === 'check' ? '!border-warn' : ''" :data-find="k">
    <div class="flex items-center gap-3"><button v-if="can && kinds.includes(k)" type="button" role="switch" :aria-checked="fixes.includes(k)" :aria-label="t('fix_' + k)" @click="toggle(k)" class="hb-sw" :class="fixes.includes(k) ? 'is-on' : ''"><i></i></button><div class="hb-title flex-1">{{ t('fix_' + k) }}</div><span v-if="k === 'sync' || k === 'text'" class="hb-tag">ALFA</span><b v-if="k === 'dts'" class="text-ok-text font-mono text-xs">{{ t('saves', size(d.saving)) }}</b></div>
    <p class="hb-help">{{ t('fix_' + k + '_text') }}</p>
    <template v-if="k === 'sync'"><ul class="space-y-1.5"><li v-for="x in dubs.tracks" :key="x.idx" class="text-xs flex flex-wrap gap-x-2 gap-y-0.5"><b class="text-ink">{{ x.lang }} {{ x.label }}</b><span :class="x.status === 'fits' ? 'text-ok-text' : 'text-warn-text'">{{ x.text }}</span><span v-if="!x.sure" class="text-warn-text w-full">{{ t('dubs_unsure') }}</span></li></ul>
      <div v-if="dubs.ref" class="text-[11px] text-mute">{{ t('dubs_ref', dubs.ref.lang + ' ' + dubs.ref.label) }}</div>
      <div class="flex gap-2 flex-wrap"><button type="button" class="hb-btn hb-btn-s" :class="d.sync === 'check' ? 'hb-btn-pri' : 'hb-btn-sec'" @click="listen" data-film-listen><tf-ico n="play" c="w-3.5 h-3.5"></tf-ico>{{ t('dubs_open') }}</button><button v-if="d.sync !== 'kept'" type="button" class="hb-btn hb-btn-sec hb-btn-s" @click="leave('sync')" data-dub-leave>{{ t('act_leave') }}</button><button type="button" class="hb-btn hb-btn-sec hb-btn-s" :disabled="S.check.running" @click="again(false, true)">{{ t('dubs_measure_again') }}</button></div></template>
    <ul v-if="k === 'gap'" class="space-y-1.5"><li v-for="(g, i) in d.found.gaps" :key="i" class="text-xs flex flex-wrap gap-x-2 gap-y-0.5"><b class="text-ink">{{ g.lang }} {{ g.label }}</b><span class="text-warn-text">{{ t('from_ms', ms(g.ms)) }}</span><span class="text-mute">{{ t(g.settled ? 'how_settled' : 'how_' + g.method) }}</span></li>
      <li v-for="(g, i) in d.found.lost" :key="'l' + i" class="text-xs flex flex-wrap gap-x-2"><b class="text-ink">{{ g.lang }} {{ g.label }}</b><span class="text-warn-text">{{ t('early_ms', ms(g.ms)) }}</span><span class="text-mute">{{ t('how_lost') }}</span></li></ul>
    <template v-if="k === 'dts'"><ul class="space-y-1.5"><li v-for="(p, i) in d.found.pairs" :key="i" class="text-xs"><b class="text-ink">{{ p.lang }} {{ p.hd }}</b> <span class="text-mute">+ {{ p.core }} · {{ size(p.saving) }}</span></li></ul>
      <div v-for="(p, i) in d.proposals" :key="'pr' + i" class="border-t border-line pt-2.5 space-y-1"><div class="text-xs font-bold text-warn-text">{{ t('core_plays', p.text) }}</div><div v-for="(n, x) in p.notes" :key="x" class="text-xs" :class="n.warn ? 'text-warn-text' : 'text-mute'">{{ n.text }}</div></div></template>
    <div v-if="k === 'ac3'" class="flex flex-wrap gap-1.5"><span v-for="a in d.found.ac3" :key="a.idx" class="hb-tag"><span>{{ a.lang }} {{ a.label }}</span></span></div>
    <ul v-if="k === 'roles'" class="space-y-1"><li v-for="a in d.found.roles" :key="a.idx"><label class="flex items-center gap-2 text-xs cursor-pointer"><input type="checkbox" class="hb-check" :checked="drop.includes(a.idx)" :disabled="!can || !fixes.includes('roles')" @change="flip(a.idx)"><b class="text-ink">[{{ a.idx }}] {{ a.lang }} {{ a.label }}</b><span class="text-mute">{{ t('role_' + a.role) }}<template v-if="a.title"> · {{ a.title }}</template></span></label></li></ul>
    <ul v-if="k === 'subs'" class="space-y-1 text-xs"><li v-for="x in subs" :key="x.k"><b class="text-ink">{{ x.langs }}</b> <span class="text-mute">{{ t('how_' + x.k) }}</span></li></ul>
    <template v-if="k === 'text'"><tf-texts v-if="texts" :x="texts"></tf-texts><div v-else class="flex flex-wrap gap-1.5"><span v-for="(a, i) in d.found.text" :key="i" class="hb-tag"><span>{{ a.lang }} {{ a.label }}</span><span v-if="a.n" class="hb-tag-sub">{{ num(a.n) }}×</span><span v-if="a.role !== 'full'" class="hb-tag-sub">{{ a.role === 'sdh' ? 'SDH' : t('fl_' + a.role) }}</span></span></div>
      <div class="flex gap-2 flex-wrap"><button v-if="texts && texts.tracks.some(x => x.status === 'read')" type="button" class="hb-btn hb-btn-s" :class="d.text === 'check' ? 'hb-btn-pri' : 'hb-btn-sec'" @click="words" data-film-words><tf-ico n="eye" c="w-3.5 h-3.5"></tf-ico>{{ t('rd_open') }}</button><button type="button" class="hb-btn hb-btn-sec hb-btn-s" :disabled="S.check.running" @click="again(false, false, true)" :data-tip-text="t('rd_read_h')" data-film-read><tf-ico n="doc" c="w-3.5 h-3.5"></tf-ico>{{ t(texts ? 'rd_again' : 'rd_read') }}</button></div></template>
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
  <div class="hb-modal-foot flex items-center justify-end gap-2"><tf-sq v-if="!d.error" icon="refresh" :label="t('check_again_one')" @click="again(false)"></tf-sq>
    <button v-if="can && d.dts === 'check'" type="button" class="hb-btn hb-btn-sec" @click="leave()" data-film-leave>{{ t('act_leave') }}</button>
    <button v-if="can" type="button" class="hb-btn" :class="S.arm === 'film' ? 'hb-btn-warn hb-pulse' : 'hb-btn-pri'" :disabled="busy || !send_.length || !writable" @click="send" data-film-send><tf-ico n="queue-add"></tf-ico>{{ S.arm === 'film' ? t(inPlace ? 'q_overwrite' : 'q_core') : t(needsYes ? 'act_confirm_core' : 'act_queue') }}</button>
    <button v-else type="button" class="hb-btn hb-btn-sec" @click="close">{{ t('close') }}</button></div>
</div></div>`,
  };
})();
