// How two films fit: the graph of the measured places, the samples for eyes and ears, the settings by hand.
(() => {
  const { t, api, toast } = TF;
  const clock = s => {
    s = Math.max(0, s || 0);
    const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = (s % 60).toFixed(3).padStart(6, '0');
    return (h ? h + ':' + String(m).padStart(2, '0') : String(m)) + ':' + x;
  };
  const seconds = text => { const p = String(text).trim().replace(',', '.').split(':').map(Number); return p.some(x => !Number.isFinite(x)) ? null : p.reduce((a, x) => a * 60 + x, 0); };
  TF.clock = clock;

  // One check = one picture: time of the film across, how far the place is from the found offset up and down. Green and filled = it fits, orange
  // and crossed = it does not; the band is the tolerance. The same numbers are in the table below.
  TF.parts['tf-fit'] = {
    props: { c: Object, duration: Number },
    data: () => ({ w: 640, table: false, tip: null }),
    computed: {
      h: () => 132,
      rel() { const m = this.c.median || 0; return this.c.points.map(p => ({ ...p, d: p.ms - m })); },
      span() { const m = Math.max(this.c.tol * 1.6, ...this.rel.map(p => Math.abs(p.d)), 60); return Math.min(m * 1.12, 1500); },
      box() { return { l: 46, r: 8, t: 8, b: 20 }; },
      ticks() { const s = this.span, step = [20, 50, 100, 200, 500, 1000].find(x => s / x <= 2.6) || 1000; const out = []; for (let v = -Math.floor(s / step) * step; v <= s; v += step) out.push(v); return out; },
      times() { const m = this.duration / 60, step = [1, 2, 5, 10, 20, 30, 60].find(x => m / x <= 8) || 60, out = []; for (let v = 0; v <= m; v += step) out.push(v); return out; },
      place() { return this.rel.map(p => ({ ...p, x: this.x(p.p), y: this.y(p.d) })); },
    },
    mounted() { this.ro = new ResizeObserver(e => { this.w = Math.max(280, Math.round(e[0].contentRect.width)); }); this.ro.observe(this.$refs.box); },
    beforeUnmount() { this.ro.disconnect(); },
    methods: {
      x(p) { const b = this.box; return b.l + p / 100 * (this.w - b.l - b.r); },
      y(d) { const b = this.box, mid = b.t + (this.h - b.t - b.b) / 2; return Math.max(b.t, Math.min(this.h - b.b, mid - d / this.span * (this.h - b.t - b.b) / 2)); },
      near(ev) {
        const r = this.$refs.box.getBoundingClientRect(), x = ev.clientX - r.left, y = ev.clientY - r.top;
        const best = this.place.map(p => ({ p, d: Math.hypot(p.x - x, p.y - y) })).sort((a, b) => a.d - b.d)[0];
        this.tip = best && best.d < 28 ? best.p : null;
      },
      at(p) { return clock(p / 100 * this.duration).split('.')[0]; },
      ms(v) { return (v > 0 ? '+' : v < 0 ? '−' : '') + Math.abs(Math.round(v)) + ' ms'; },
    },
    template: `
<figure class="space-y-2" data-fit><figcaption class="flex items-center gap-2 flex-wrap"><tf-ico :n="c.ok ? 'check' : 'alert'" :class="c.ok ? 'text-ok-text' : 'text-warn-text'"></tf-ico><b class="text-xs text-ink">{{ c.text }}</b><span class="text-xs text-mute">{{ t('fit_places', c.fits, c.measured) }}<template v-if="c.median !== null"> · {{ t('fit_median', ms(c.median)) }}</template></span><span v-if="!c.ok" class="text-xs text-warn-text">{{ c.why }}</span></figcaption>
  <div ref="box" class="hb-well relative" @mousemove="near" @mouseleave="tip = null" @click="near">
    <svg :viewBox="'0 0 ' + w + ' ' + h" :width="w" :height="h" class="block w-full" role="img" :aria-label="t('fit_aria', c.text, c.fits, c.measured)">
      <rect :x="box.l" :y="y(c.tol)" :width="w - box.l - box.r" :height="Math.max(1, y(-c.tol) - y(c.tol))" class="fill-ok-tint" fill-opacity=".45"></rect>
      <g v-for="v in ticks" :key="'t' + v"><line :x1="box.l" :x2="w - box.r" :y1="y(v)" :y2="y(v)" :class="v ? 'stroke-line' : 'stroke-line3'"></line><text :x="box.l - 6" :y="y(v) + 3" text-anchor="end" class="fill-mute font-mono" font-size="9">{{ v > 0 ? '+' + v : v < 0 ? '−' + -v : 0 }}</text></g><text x="4" y="10" class="fill-faint font-mono" font-size="9">ms</text>
      <text v-for="m in times" :key="'m' + m" :x="x(m * 60 / duration * 100)" :y="h - 6" :text-anchor="m === times[times.length - 1] ? 'end' : 'middle'" class="fill-mute font-mono" font-size="9">{{ m === times[times.length - 1] ? m + ' min' : m }}</text>
      <line v-for="(j, i) in c.jumps" :key="'j' + i" :x1="x(j.p)" :x2="x(j.p)" :y1="box.t" :y2="h - box.b" class="stroke-warn-line" stroke-dasharray="3 3"></line>
      <template v-for="(p, i) in place" :key="'p' + i"><circle v-if="p.in" :cx="p.x" :cy="p.y" r="4" class="fill-ok-hi stroke-well" stroke-width="1.5"></circle><path v-else :d="'M' + (p.x - 4) + ' ' + (p.y - 4) + 'l8 8m0 -8l-8 8'" class="stroke-warn-line" stroke-width="2" stroke-linecap="round" fill="none"></path></template>
      <circle v-if="tip" :cx="tip.x" :cy="tip.y" r="8" class="stroke-strong" fill="none" stroke-width="1.5"></circle></svg>
    <div v-if="tip" class="absolute z-10 pointer-events-none hb-menu !p-2 text-[11px] font-mono whitespace-nowrap" :style="{ left: Math.min(w - 150, Math.max(0, tip.x - 60)) + 'px', top: (tip.y > 70 ? tip.y - 52 : tip.y + 12) + 'px' }"><div class="text-ink">{{ at(tip.p) }} · {{ ms(tip.ms) }}</div><div :class="tip.in ? 'text-ok-text' : 'text-warn-text'">{{ t(tip.in ? 'fit_in' : 'fit_out') }}</div></div></div>
  <button type="button" class="hb-link text-[11px]" @click="table = !table" :aria-expanded="table">{{ t(table ? 'fit_table_hide' : 'fit_table') }}</button>
  <div v-if="table" class="hb-well max-h-48 overflow-y-auto"><table class="w-full text-[11px] font-mono"><thead><tr class="text-mute text-left"><th class="px-2 py-1">{{ t('fit_time') }}</th><th class="px-2 py-1">{{ t('fit_offset') }}</th><th class="px-2 py-1"></th></tr></thead><tbody><tr v-for="(p, i) in rel" :key="i" class="border-t border-line"><td class="px-2 py-0.5 text-soft">{{ at(p.p) }}</td><td class="px-2 py-0.5 text-ink">{{ ms(p.ms) }}</td><td class="px-2 py-0.5" :class="p.in ? 'text-ok-text' : 'text-warn-text'">{{ t(p.in ? 'fit_in' : 'fit_out') }}</td></tr></tbody></table></div>
</figure>`,
  };

  // a few seconds of the result: the picture of the good film and the sound of both
  TF.parts['tf-listen'] = {
    props: { id: Number, duration: Number, places: { default: () => [] }, tempo: { default: null }, delay: { default: null }, parts: { default: null }, tracks: { default: () => [] },
      caps: { default: null }, start: { default: 'both' }, solo: Boolean },          // caps: [[from, to, text]] shown over the picture
    emits: ['now'],
    data() { return { at: 0, len: 8, mode: this.solo ? 'good' : this.start, track: '', busy: false, on: false, src: '', shown: '', err: '', said: '' }; },
    computed: { quick() { return [10, 30, 50, 70, 90].map(p => ({ t: Math.round(this.duration * p / 100), l: p + ' %' })); } },
    mounted() { this.at = Math.round(this.duration * 0.3); this.audio = new Audio(); this.audio.onended = () => this.stop(); },
    beforeUnmount() { this.stop(); if (this.src) URL.revokeObjectURL(this.src); },
    methods: {
      clock: s => clock(s).split('.')[0],
      go(s) { this.at = Math.max(0, Math.min(this.duration - 1, s)); this.play(); },
      stop() { this.on = false; if (this.audio) this.audio.pause(); cancelAnimationFrame(this.raf); },
      async play() {
        this.stop(); this.busy = true; this.err = '';
        const q = new URLSearchParams({ t: this.at, seconds: this.len }), s = new URLSearchParams({ t: this.at, seconds: this.len, mode: this.mode });
        if (this.tempo !== null) s.set('tempo', this.tempo);
        if (this.delay !== null) s.set('delay_ms', this.delay);
        if (this.track !== '') s.set('dub', this.track);
        if (this.parts) s.set('map', this.parts);
        const [snd, pic] = await Promise.all([fetch(`/api/dubs/${this.id}/sound?${s}`, { credentials: 'same-origin' }).catch(() => null), api(`/api/dubs/${this.id}/pictures?side=good&${q}`)]);
        this.busy = false;
        if (!snd || !snd.ok) { const d = snd ? await snd.json().catch(() => ({})) : {}; this.err = t('err_' + (d.detail || 'no_sample')); return; }
        if (this.src) URL.revokeObjectURL(this.src);
        this.src = URL.createObjectURL(await snd.blob());
        const frames = pic.ok ? pic.data.frames : [], fps = pic.ok ? pic.data.fps : 10;
        this.shown = frames[0] || '';
        this.audio.src = this.src;
        try { await this.audio.play(); } catch (e) { this.err = t('err_no_play'); return; }
        this.on = true;
        const began = this.at;
        const step = () => {
          if (!this.on) return;
          const s = this.audio.currentTime, n = Math.min(frames.length - 1, Math.floor(s * fps));
          if (n >= 0) this.shown = frames[n];
          if (this.caps) { const c = this.caps.find(c => began + s >= c[0] && began + s < c[1]); this.said = c ? c[2] : ''; this.$emit('now', began + s); }
          this.raf = requestAnimationFrame(step);
        };
        step();
      },
    },
    template: `
<div class="grid md:grid-cols-[minmax(0,20rem)_minmax(0,1fr)] gap-4 items-start" data-listen><div class="hb-well aspect-video overflow-hidden flex items-center justify-center relative"><div v-if="said" class="absolute inset-x-2 bottom-2 text-center pointer-events-none"><span class="inline-block bg-deep/80 text-strong text-sm font-bold rounded px-2 py-1 whitespace-pre-line leading-snug">{{ said }}</span></div><img v-if="shown" :src="'data:image/jpeg;base64,' + shown" class="w-full h-full object-contain" :alt="t('listen_picture')"><tf-ico v-else n="film" c="w-10 h-10" :w="1.2" class="text-faint"></tf-ico></div>
  <div class="space-y-3 min-w-0"><div class="flex items-center gap-2 flex-wrap"><button type="button" class="hb-btn" :class="on ? 'hb-btn-sec' : 'hb-btn-pri'" :disabled="busy" @click="on ? stop() : play()" data-play><tf-ico :n="on ? 'pause' : 'play'"></tf-ico>{{ t(busy ? 'listen_wait' : on ? 'listen_stop' : 'listen_play') }}</button><div v-if="!solo" class="hb-seg"><button v-for="m in ['both', 'dub', 'good']" :key="m" type="button" :class="mode === m ? 'is-on' : ''" @click="mode = m">{{ t('listen_' + m) }}</button></div><select v-model.number="len" class="hb-field" :aria-label="t('listen_len')"><option v-for="n in [5, 8, 15, 20]" :key="n" :value="n">{{ n }} s</option></select>
      <select v-if="tracks.length > 1" v-model="track" class="hb-field max-w-[14rem]" :aria-label="t('listen_track')"><option value="">{{ t('listen_track') }}</option><option v-for="a in tracks" :key="a.idx" :value="a.idx">[{{ a.idx }}] {{ a.lang }} {{ a.label }}</option></select></div>
    <div class="flex items-center gap-3"><input type="range" min="0" :max="Math.max(1, Math.floor(duration) - 1)" step="1" v-model.number="at" class="flex-1 accent-accent-hi" :aria-label="t('listen_at')"><span class="font-mono text-xs text-ink w-16 text-right">{{ clock(at) }}</span></div>
    <div class="flex gap-1.5 flex-wrap"><button v-for="x in quick" :key="x.l" type="button" class="hb-btn hb-btn-sec hb-btn-s" :disabled="busy" @click="go(x.t)">{{ x.l }}</button><button v-for="(x, i) in places" :key="'p' + i" type="button" class="hb-btn hb-btn-s hb-btn-sec !border-warn !text-warn-text" :disabled="busy" @click="go(x.t)" :data-tip-text="x.why">{{ clock(x.t) }}</button></div>
    <p class="hb-help">{{ t(caps ? 'caps_listen_h' : mode === 'both' ? 'listen_both_h' : 'listen_one_h') }}</p><div v-if="err" class="text-xs text-warn-text">{{ err }}</div></div></div>`,
  };

  // by hand: the same moment in both films gives the delay, two moments far apart also the tempo
  TF.parts['tf-manual'] = {
    props: { d: Object },
    emits: ['save', 'change'],
    data() { const s = this.d.sync || {}; return { tempo: s.tempo || 1, delay: s.delay_ms || 0, tg: 0, tb: 0, img: { good: '', dub: '' }, busy: { good: false, dub: false }, points: [], own: false }; },
    computed: {
      names() { return Object.entries(this.d.tempos); },
      known() { const k = this.names.find(([, v]) => Math.abs(v - this.tempo) < 2e-6); return k ? k[0] : 'own'; },
      fps() { return { good: this.d.films[0].fps || 24, dub: this.d.films[1].fps || 25 }; },
    },
    watch: { tempo() { this.tell(); }, delay() { this.tell(); } },
    mounted() { this.tg = Math.round(this.d.films[0].duration * 0.1); this.tb = this.where(this.tg); this.show('good'); this.show('dub'); this.tell(); },
    methods: {
      clock,
      tell() { if (this.tempo > 0.5 && this.tempo < 2) this.$emit('change', { tempo: Number(this.tempo), delay_ms: Number(this.delay) || 0 }); },
      where(tg) { return Math.max(0, (tg - (Number(this.delay) || 0) / 1000) * (this.tempo > 0.5 && this.tempo < 2 ? Number(this.tempo) : 1)); },
      move(side, by) { this[side === 'good' ? 'tg' : 'tb'] = Math.max(0, (side === 'good' ? this.tg : this.tb) + by); this.show(side); },
      type(side, ev) { const v = seconds(ev.target.value); if (v !== null) { this[side === 'good' ? 'tg' : 'tb'] = v; this.show(side); } },
      show(side) {
        clearTimeout(this['w' + side]);
        this['w' + side] = setTimeout(() => {
          this.busy[side] = true;
          const at = side === 'good' ? this.tg : this.tb, i = new Image();
          i.onload = () => { this.img[side] = i.src; this.busy[side] = false; };
          i.onerror = () => { this.busy[side] = false; };
          i.src = `/api/dubs/${this.d.id}/frame?` + new URLSearchParams({ side, t: at.toFixed(3), width: 640 });
        }, 120);
      },
      follow() { this.tb = this.where(this.tg); this.show('dub'); },
      same() {
        if (!(this.tempo > 0.5 && this.tempo < 2)) this.tempo = 1;             // the field was emptied
        this.delay = Math.round((this.tg - this.tb / this.tempo) * 1000); toast(t('man_set', this.delay));
      },
      point() {
        this.points = [...this.points.filter(p => Math.abs(p.tg - this.tg) > 60), { tg: this.tg, tb: this.tb }].slice(-2).sort((a, b) => a.tg - b.tg);
        if (this.points.length < 2) { this.same(); return toast(t('man_point1')); }
        const [a, b] = this.points;
        let v = (b.tb - a.tb) / (b.tg - a.tg);
        const std = this.names.map(([, x]) => x).find(x => Math.abs(x - v) < 0.0006);      // one frame at both ends is not a tempo of its own
        v = std || v;
        if (!(v > 0.8 && v < 1.25)) { this.points = []; return toast(t('man_bad_points'), 'warn'); }
        this.tempo = v;
        this.delay = Math.round(((a.tg - a.tb / v) + (b.tg - b.tb / v)) / 2 * 1000);
        toast(t('man_point2', this.delay));
      },
      pick(k) { if (k !== 'own') this.tempo = this.d.tempos[k]; },
    },
    template: `
<div class="space-y-4" data-manual><p class="hb-help">{{ t('man_text') }}</p>
  <div class="grid sm:grid-cols-2 gap-3"><div v-for="side in ['good', 'dub']" :key="side" class="hb-well p-2.5 space-y-2"><div class="flex items-center justify-between gap-2"><b class="text-xs text-ink">{{ t(side === 'good' ? 'dub_good_s' : 'dub_bad_s') }}</b><input class="hb-field !h-7 w-32 font-mono text-xs text-right" :value="clock(side === 'good' ? tg : tb)" @change="type(side, $event)" :aria-label="t('man_time')"></div>
      <div class="aspect-video bg-deep rounded overflow-hidden flex items-center justify-center" :class="busy[side] ? 'opacity-60' : ''"><img v-if="img[side]" :src="img[side]" class="w-full h-full object-contain" :alt="t('listen_picture')"></div>
      <div class="flex justify-center gap-1 flex-wrap"><button v-for="s in [[-60, '−1 min'], [-1, '−1 s'], [-1 / fps[side], '‹'], [1 / fps[side], '›'], [1, '+1 s'], [60, '+1 min']]" :key="s[1]" type="button" class="hb-btn hb-btn-sec hb-btn-s font-mono" @click="move(side, s[0])" :aria-label="s[1] === '‹' ? t('man_prev') : s[1] === '›' ? t('man_next') : s[1]">{{ s[1] }}</button></div></div></div>
  <div class="flex gap-2 flex-wrap"><button type="button" class="hb-btn hb-btn-pri" @click="point" data-man-point><tf-ico n="check"></tf-ico>{{ t('man_same') }}</button><button type="button" class="hb-btn hb-btn-sec" @click="follow">{{ t('man_follow') }}</button><span class="text-xs text-mute self-center">{{ t('man_points', points.length) }}</span></div>
  <div class="hb-row"><label class="text-sm font-bold text-ink" for="man-delay">{{ t('man_delay') }}</label><div class="flex items-center gap-1 flex-wrap"><button v-for="n in [-1000, -100, -10]" :key="n" type="button" class="hb-btn hb-btn-sec hb-btn-s font-mono" @click="delay = Number(delay) + n">{{ n }}</button><input id="man-delay" v-model.number="delay" type="number" step="1" class="hb-field w-28 font-mono text-right" data-man-delay><span class="text-xs text-mute">ms</span><button v-for="n in [10, 100, 1000]" :key="n" type="button" class="hb-btn hb-btn-sec hb-btn-s font-mono" @click="delay = Number(delay) + n">+{{ n }}</button></div></div>
  <div class="hb-row"><label class="text-sm font-bold text-ink" for="man-tempo">{{ t('man_tempo') }}</label><div class="flex items-center gap-2 flex-wrap"><select id="man-tempo" class="hb-field" :value="known" @change="pick($event.target.value)"><option v-for="[k] in names" :key="k" :value="k">{{ t('tempo_' + k) }}</option><option value="own">{{ t('tempo_own') }}</option></select><input v-model.number="tempo" type="number" step="0.000001" min="0.8" max="1.25" class="hb-field w-32 font-mono text-right" :aria-label="t('man_tempo')"></div></div>
  <div class="flex justify-end gap-2 flex-wrap"><button type="button" class="hb-btn hb-btn-sec" @click="$emit('save', { tempo, delay_ms: Number(delay) || 0 }, true)" data-man-verify><tf-ico n="search"></tf-ico>{{ t('man_save_verify') }}</button><button type="button" class="hb-btn hb-btn-pri" @click="$emit('save', { tempo, delay_ms: Number(delay) || 0 })" data-man-save><tf-ico n="save"></tf-ico>{{ t('man_save') }}</button></div></div>`,
  };
})();
