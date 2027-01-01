// Separate subtitles of a film: how they fit, all their captions next to the player, and putting them in place by hand.
(() => {
  const { t, tn, api, toast } = TF;
  const ROW = 46;                                  // height of a row of the list (px)
  const LATE = 0.2;                                // s between hearing a sentence and pressing the button
  const clock = s => TF.clock(s).slice(0, -2);     // 12:34.5
  const norm = s => s.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');

  // one line under the name of the file: does it fit, and what is worth knowing
  TF.parts['tf-caps-line'] = {
    props: { e: Object, open: Boolean, locked: Boolean },
    emits: ['open', 'again'],
    template: `
<div v-if="e.fit && e.fit.status" class="space-y-1" data-caps-line><div class="text-[11px] flex items-start gap-1.5" :class="e.fit.tone === 'warn' ? 'text-warn-text' : e.fit.tone === 'ok' ? 'text-ok-text' : 'text-mute'"><tf-ico :n="e.fit.tone === 'ok' ? 'check' : e.fit.tone === 'warn' ? 'alert' : 'clock'" c="w-3.5 h-3.5" class="shrink-0 mt-px"></tf-ico><span data-caps-text>{{ e.fit.text }}</span></div>
  <ul v-if="e.fit.notes.length" class="text-[11px] text-mute space-y-0.5 pl-5"><li v-for="n in e.fit.notes" :key="n">{{ n }}</li></ul>
  <div v-if="e.fit.status !== 'waiting'" class="flex gap-1.5 flex-wrap items-center"><button v-if="e.fit.status !== 'unreadable'" type="button" class="hb-btn hb-btn-s" :class="open ? 'hb-btn-pri' : 'hb-btn-sec'" @click="$emit('open')" data-caps-open><tf-ico n="list"></tf-ico>{{ t(open ? 'caps_close' : 'caps_open') }}</button>
    <button type="button" class="hb-btn hb-btn-s hb-btn-sec" :disabled="locked" @click="$emit('again', 'auto')" data-caps-again><tf-ico n="refresh"></tf-ico>{{ t('caps_again') }}</button><button v-if="e.fit.status !== 'unreadable'" type="button" class="hb-btn hb-btn-s hb-btn-sec" :disabled="locked" @click="$emit('again', 'speech')" :data-tip-text="t('caps_speech_h')">{{ t('caps_speech') }}</button><span class="hb-tag">ALFA</span></div></div>`,
  };

  TF.parts['tf-caps'] = {
    props: { id: Number, e: Object, duration: Number, locked: Boolean, dub: Boolean, solo: Boolean, rev: { default: '' } },
    emits: ['save', 'close'],
    data: () => ({ d: null, find: '', top: 0, now: null, hand: false, pins: [], err: '' }),
    computed: {
      rows() {
        const q = norm(this.find.trim()), all = this.d ? this.d.rows : [];
        return q ? all.filter(r => norm(r[3]).includes(q)) : all;
      },
      from() { return Math.max(0, Math.floor(this.top / ROW) - 4); },
      shown() { return this.rows.slice(this.from, this.from + 20); },
      starts() { return Object.fromEntries(this.d && this.d.fit.parts.length > 1 ? this.d.fit.parts.map(p => [p.first, p.delay]) : []); },
      // the captions as the player shows them: the offset set by hand for the whole file is in it
      film() { const by = (this.e.delay_ms || 0) / 1000; return this.d ? this.d.rows.filter(r => r[1] !== null && r[4] !== 'ad').map(r => [r[1] + by, r[2] + by, r[3], r[0]]) : []; },
      current() { return this.now === null ? -1 : (this.film.find(r => this.now >= r[0] && this.now < r[1]) || [0, 0, '', -1])[3]; },
    },
    watch: { rev() { this.load(); }, find() { this.top = 0; if (this.$refs.list) this.$refs.list.scrollTop = 0; } },
    mounted() { this.load(); },
    methods: {
      clock,
      async load() {
        const r = await api(`/api/dubs/${this.id}/captions?` + new URLSearchParams({ key: this.e.key }));
        if (!r.ok) { this.err = t('err_' + (r.data.detail || 'unknown')); return; }
        this.err = ''; this.d = r.data;
        if (!this.hand) this.pins = (r.data.fit.pins || []).map(([n, at]) => ({ n, at }));
      },
      play(r) { if (r[1] !== null) this.$refs.play.go(Math.max(0, r[1] + (this.e.delay_ms || 0) / 1000 - 1.5)); },
      seen(at) {
        this.now = at;
        if (this.hand || this.find) return;            // while somebody looks for a sentence the list does not move
        const i = this.rows.findIndex(r => r[0] === this.current), l = this.$refs.list;
        if (i >= 0 && l && (i * ROW < l.scrollTop || (i + 2) * ROW > l.scrollTop + l.clientHeight)) l.scrollTop = Math.max(0, i * ROW - l.clientHeight / 3);
      },
      pin(r) {
        if (this.now === null) return toast(t('caps_play_first'), 'warn');
        this.pins = [...this.pins.filter(p => p.n !== r[0]), { n: r[0], at: Math.max(0, this.now - LATE) }].sort((a, b) => a.n - b.n);
      },
      pinned(n) { return this.pins.find(p => p.n === n); },
      save() { this.$emit('save', this.pins.map(p => [p.n, p.at])); this.hand = false; },
      reset() { this.pins = []; this.hand = false; this.$emit('save', []); },
      shift(s) { return t('caps_from_here', (s > 0 ? '+' : '−') + Math.abs(s).toFixed(1).replace('.', this.S.settings.lang === 'cs' ? ',' : '.') + ' s'); },
      tn,
    },
    template: `
<section class="hb-card p-4 space-y-4" data-caps><div class="flex items-center gap-2 flex-wrap"><h2 class="hb-grp-h"><tf-ico n="list"></tf-ico>{{ t('caps_title') }}</h2><span class="text-xs text-mute font-mono break-all">{{ e.file }}</span><span class="hb-tag">ALFA</span><tf-sq icon="x" :label="t('caps_close')" class="ml-auto" @click="$emit('close')"></tf-sq></div>
  <div v-if="err" class="text-sm text-warn-text">{{ err }}</div>
  <template v-if="d"><tf-listen ref="play" :id="id" :duration="duration" :caps="film" :start="dub ? 'dub' : 'good'" :solo="solo" @now="seen"></tf-listen>
  <div class="flex items-center gap-2 flex-wrap"><input v-model="find" class="hb-field flex-1 min-w-[12rem]" :placeholder="t('caps_find')" :disabled="d.pictures" :aria-label="t('caps_find')" data-caps-find><button type="button" class="hb-btn" :class="hand ? 'hb-btn-pri' : 'hb-btn-sec'" :disabled="locked" @click="hand = !hand" data-caps-hand><tf-ico n="sliders"></tf-ico>{{ t('caps_hand') }}</button></div>
  <div v-if="hand" class="hb-well p-3.5 space-y-3" data-caps-pins><p class="hb-help">{{ t('caps_hand_h') }}</p><div v-if="pins.length" class="flex gap-1.5 flex-wrap"><span v-for="p in pins" :key="p.n" class="hb-chip hb-chip-accent font-mono">{{ p.n + 1 }} → {{ clock(p.at) }}<button type="button" :aria-label="t('caps_unpin')" @click="pins = pins.filter(x => x !== p)"><tf-ico n="x" c="w-3 h-3"></tf-ico></button></span></div>
    <div class="flex gap-2 flex-wrap justify-end"><button v-if="e.fit.status === 'by_hand'" type="button" class="hb-btn hb-btn-sec" @click="reset" data-caps-auto>{{ t('caps_auto') }}</button><button type="button" class="hb-btn hb-btn-pri" :disabled="!pins.length" @click="save" data-caps-save><tf-ico n="save"></tf-ico>{{ t('caps_save') }}</button></div></div>
  <div v-if="d.pictures" class="hb-help">{{ t('caps_pictures') }}</div>
  <div ref="list" class="hb-well overflow-y-auto relative" style="height: 23rem" @scroll="top = $event.target.scrollTop" tabindex="0" :aria-label="t('caps_title')" data-caps-list><div :style="{ height: rows.length * 46 + 'px' }"></div>
    <div class="absolute left-0 right-0" :style="{ top: from * 46 + 'px' }"><div v-for="r in shown" :key="r[0]" class="flex items-center gap-2 px-2.5 border-b border-line" style="height: 46px" :class="r[0] === current ? 'bg-accent-tint/40' : ''" :data-caption="r[0]">
        <button type="button" class="hb-btn hb-btn-sec hb-btn-s !px-1.5 shrink-0" :disabled="r[1] === null" @click="play(r)" :aria-label="t('caps_play')"><tf-ico n="play" c="w-3.5 h-3.5"></tf-ico></button>
        <span class="font-mono text-[11px] w-16 shrink-0 text-right" :class="r[1] === null ? 'text-faint' : 'text-soft'">{{ r[1] === null ? '–' : clock(r[1] + (e.delay_ms || 0) / 1000) }}</span>
        <span class="flex-1 min-w-0 text-xs leading-tight line-clamp-2 whitespace-pre-line" :class="r[4] ? 'text-faint line-through' : 'text-ink'">{{ r[3] || (d.pictures ? t('caps_picture', r[0] + 1) : '') }}</span>
        <span v-if="starts[r[0]] !== undefined" class="hb-chip shrink-0 hidden sm:inline-flex">{{ shift(starts[r[0]]) }}</span><span v-if="r[4]" class="hb-chip shrink-0">{{ t('caps_' + r[4]) }}</span>
        <button v-if="hand" type="button" class="hb-btn hb-btn-s shrink-0" :class="pinned(r[0]) ? 'hb-btn-pri' : 'hb-btn-sec'" @click="pin(r)" :data-tip-text="t('caps_now_h')" data-caps-now>{{ t('caps_now') }}</button></div></div>
    <div v-if="!rows.length" class="absolute inset-0 flex items-center justify-center text-sm text-mute">{{ t('caps_nothing') }}</div></div></template></section>`,
  };
})();
