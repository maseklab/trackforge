// A dub of another cut: what is heard in every part of the film, the places where something changes, and how to change them by hand.
(() => {
  const { t, tn } = TF;
  const SMALL = 0.35;                              // s: less is a small step, not a scene
  const clock = s => TF.clock(s).split('.')[0];
  TF.parts['tf-map'] = {
    props: { m: Object, duration: Number, fill: String, locked: Boolean, name: { default: '' } },
    emits: ['listen', 'save', 'edit'],
    data: () => ({ w: 640, edit: false, rows: null, tip: null, all: false }),
    computed: {
      // the parts as they are now: measured, or changed and not saved yet
      parts() { return this.rows || this.m.parts; },
      pieces() {
        if (!this.rows) return this.m.pieces;
        const out = [], p = this.rows, add = (a, b, kind) => { if (b - a > 0.004) out.push({ a, b, kind }); };
        add(0, p[0].a, p[0].a > SMALL ? this.fill : 'silence');
        p.forEach((x, i) => { add(x.a, x.b, 'dub'); if (p[i + 1]) add(x.b, p[i + 1].a, p[i + 1].a - x.b <= SMALL ? 'repeat' : this.fill); });
        add(p[p.length - 1].b, this.duration, this.duration - p[p.length - 1].b > 1 ? this.fill : 'silence');
        return out;
      },
      joins() {
        return this.parts.slice(1).map((q, i) => {
          const p = this.parts[i], old = this.m.joins[i] || {}, same = !this.rows || Math.abs(old.a - p.b) < 0.0005;
          return { i, at: p.b, to: q.a, missing: Math.max(0, q.a - p.b), extra: Math.max(0, (q.a - q.delay) - (p.b - p.delay)), step: q.delay - p.delay, by: same ? old.by : 'user', range: same ? old.range : 0, ask: same && old.ask, ok: q.ok };
        });
      },
      shown() { return this.all || this.edit ? this.joins : this.joins.slice(0, 12); },
      changed() { return !!this.rows && JSON.stringify(this.rows) !== JSON.stringify(this.plain()); },
      check() { return { ok: this.m.points.every(p => Math.abs(p.ms) <= 30), text: t('map_points'), fits: this.m.points.filter(p => Math.abs(p.ms) <= 30).length, measured: this.m.points.length, median: null, tol: 30, why: '',
        points: this.m.points.map(p => ({ p: p.p, ms: p.ms, in: Math.abs(p.ms) <= 30 })), jumps: this.m.joins.map(j => ({ p: j.a / this.duration * 100, ms: j.step * 1000 })) }; },
      times() { const m = this.duration / 60, step = [1, 2, 5, 10, 20, 30, 60].find(x => m / x <= 8) || 60, out = []; for (let v = 0; v <= m; v += step) out.push(v); return out; },
      kinds() { const k = new Set(this.pieces.map(p => p.kind)); return ['dub', 'original', 'silence'].filter(x => k.has(x)); },
    },
    watch: { m() { this.rows = null; this.edit = false; } },
    mounted() { this.ro = new ResizeObserver(e => { this.w = Math.max(280, Math.round(e[0].contentRect.width)); }); this.ro.observe(this.$refs.box); },
    beforeUnmount() { this.ro.disconnect(); },
    methods: {
      clock,
      plain() { return this.m.parts.map(p => ({ a: p.a, b: p.b, delay: p.delay })); },
      x(s) { return s / this.duration * this.w; },
      sec(v) { return (Math.abs(v) < 10 ? v.toFixed(Math.abs(v) < 1 ? 2 : 1) : Math.round(v)) .toString().replace('.', this.S.settings.lang === 'cs' ? ',' : '.') + ' s'; },
      what(j) {
        const out = [];
        if (j.missing > SMALL) out.push(t('map_missing', this.sec(j.missing)) + ' ' + t(this.fill === 'silence' ? 'map_then_silence' : 'map_then_original'));
        if (j.extra > SMALL) out.push(t('map_extra', this.sec(j.extra)));
        if (!out.length) out.push(t('map_step', (j.step > 0 ? '+' : '−') + Math.abs(Math.round(j.step * 1000))));
        return out.join(', ');
      },
      by(j) { return j.by === 'picture' ? t('map_by_picture') : j.by === 'user' ? t('map_by_user') : t('map_by_sound', this.sec(Math.max(0.02, j.range / 2))); },
      begin() { this.edit = !this.edit; if (this.edit && !this.rows) this.rows = this.plain(); if (!this.edit) { this.rows = null; this.$emit('edit', null); } },
      tell() { this.rows = [...this.rows]; this.$emit('edit', this.changed ? this.rows.map(p => [p.a, p.b, p.delay].map(v => v.toFixed(4)).join(',')).join(';') : null); },
      // the place where one part ends and the next one begins
      shift(i, by) { const p = this.rows[i], q = this.rows[i + 1]; if (p.b + by <= p.a + 0.1 || q.a + by >= q.b - 0.1) return; p.b += by; q.a += by; this.tell(); },
      // the part behind it: earlier or later
      late(i, by) { const p = this.rows[i], q = this.rows[i + 1]; q.delay += by; if (q.a - p.b > SMALL) q.a = Math.max(p.b, q.a + by); this.tell(); },
      near(ev) { const r = this.$refs.box.getBoundingClientRect(), s = (ev.clientX - r.left) / this.w * this.duration; const p = this.pieces.find(x => s >= x.a && s < x.b); this.tip = p ? { ...p, x: ev.clientX - r.left } : null; },
      long(j) { return `${clock(j.at)}`; },
    },
    template: `
<div class="space-y-3" data-map><div v-if="name" class="flex items-start gap-2 text-xs"><tf-ico :n="m.ok ? 'check' : 'alert'" :class="m.ok ? 'text-ok-text' : 'text-warn-text'"></tf-ico><span class="text-soft"><b class="text-ink">{{ name }}</b> {{ m.text }}<span v-if="m.why" class="text-warn-text"> – {{ m.why }}</span></span></div>
  <template v-if="m.parts.length">
  <div ref="box" class="hb-well relative overflow-hidden" @mousemove="near" @mouseleave="tip = null">
    <svg :viewBox="'0 0 ' + w + ' 62'" :width="w" height="62" class="block w-full" role="img" :aria-label="m.text" data-map-ribbon>
      <defs><pattern :id="'hatch' + m.track" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="6" height="6" class="fill-card"></rect><line x1="0" y1="0" x2="0" y2="6" class="stroke-mute" stroke-width="2"></line></pattern></defs>
      <template v-for="(p, i) in pieces" :key="i"><rect v-if="p.kind === 'dub' || p.kind === 'repeat'" :x="x(p.a) + 0.5" y="8" :width="Math.max(1, x(p.b) - x(p.a) - 1)" height="28" rx="2" class="fill-accent"></rect>
        <rect v-else-if="p.kind === 'original'" :x="x(p.a) + 0.5" y="8" :width="Math.max(2, x(p.b) - x(p.a) - 1)" height="28" rx="2" :fill="'url(#hatch' + m.track + ')'" class="stroke-mute" stroke-width="1"></rect>
        <rect v-else :x="x(p.a) + 0.5" y="8" :width="Math.max(1, x(p.b) - x(p.a) - 1)" height="28" rx="2" fill="none" class="stroke-line3" stroke-dasharray="3 3"></rect></template>
      <g v-for="j in joins" :key="'j' + j.i"><line :x1="x(j.at)" :x2="x(j.at)" y1="4" y2="40" :class="j.ask ? 'stroke-warn-line' : 'stroke-strong'" :stroke-width="j.ask ? 2 : 1"></line></g>
      <text v-for="v in times" :key="'m' + v" :x="Math.min(w - 4, Math.max(2, x(v * 60)))" y="55" :text-anchor="v === times[times.length - 1] ? 'end' : v ? 'middle' : 'start'" class="fill-mute font-mono" font-size="9">{{ v === times[times.length - 1] ? v + ' min' : v }}</text></svg>
    <div v-if="tip" class="absolute z-10 pointer-events-none hb-menu !p-2 text-[11px] whitespace-nowrap" :style="{ left: Math.min(w - 190, Math.max(0, tip.x - 80)) + 'px', top: '2px' }"><span class="font-mono text-ink">{{ clock(tip.a) }}–{{ clock(tip.b) }}</span> <span class="text-soft">{{ t('map_kind_' + (tip.kind === 'repeat' ? 'dub' : tip.kind)) }}</span></div></div>
  <div class="flex gap-x-4 gap-y-1 flex-wrap text-[11px] text-mute"><span v-for="k in kinds" :key="k" class="inline-flex items-center gap-1.5"><svg width="14" height="10" aria-hidden="true"><rect v-if="k === 'dub'" width="14" height="10" rx="2" class="fill-accent"></rect><rect v-else-if="k === 'original'" x=".5" y=".5" width="13" height="9" rx="2" :fill="'url(#hatch' + m.track + ')'" class="stroke-mute"></rect><rect v-else x=".5" y=".5" width="13" height="9" rx="2" fill="none" class="stroke-line3" stroke-dasharray="3 3"></rect></svg>{{ t('map_kind_' + k) }}</span><span class="hb-tag ml-auto">ALFA</span></div>

  <div v-if="joins.length" class="hb-well divide-y divide-line" data-map-joins><div v-for="j in shown" :key="j.i" class="p-2.5 flex items-center gap-x-3 gap-y-2 flex-wrap" :class="j.ask ? 'bg-warn-tint/30' : ''" :data-join="j.i">
      <span class="font-mono text-xs text-ink w-14 shrink-0">{{ clock(j.at) }}</span><div class="flex-1 min-w-[13rem]"><div class="text-xs text-soft">{{ what(j) }}</div><div class="text-[11px]" :class="j.ask || j.ok === false ? 'text-warn-text' : 'text-mute'">{{ j.ask ? t('map_ask') : j.ok === false ? t('map_part_bad') : by(j) }}</div></div>
      <div class="flex gap-1.5"><tf-sq icon="play" :label="t('listen_play')" @click="$emit('listen', Math.max(0, j.at - 4))" data-map-play></tf-sq><tf-sq v-if="j.missing > 8" icon="play" :label="t('map_play_end')" @click="$emit('listen', Math.max(0, j.to - 4))"></tf-sq></div>
      <template v-if="edit"><div class="flex items-center gap-1"><span class="text-[11px] text-mute mr-1">{{ t('map_place') }}</span><button v-for="v in [-1, -0.1, 0.1, 1]" :key="v" type="button" class="hb-btn hb-btn-sec hb-btn-s font-mono" @click="shift(j.i, v)" :aria-label="t('map_place') + ' ' + v + ' s'" :data-shift="v">{{ (v > 0 ? '+' : '−') + sec(Math.abs(v)).replace(/,?0* s/, ' s').replace(/\\.0* s/, ' s') }}</button></div>
        <div class="flex items-center gap-1"><span class="text-[11px] text-mute mr-1">{{ t('map_behind') }}</span><button v-for="v in [-100, -10, 10, 100]" :key="v" type="button" class="hb-btn hb-btn-sec hb-btn-s font-mono" @click="late(j.i, v / 1000)" :data-late="v">{{ (v > 0 ? '+' : '−') + Math.abs(v) }}</button><span class="text-[11px] text-mute">ms</span></div></template></div>
    <button v-if="joins.length > shown.length" type="button" class="hb-link text-xs p-2.5" @click="all = true">{{ tn('map_more', joins.length - shown.length) }}</button></div>
  <div class="flex items-center gap-2 flex-wrap"><button v-if="joins.length" type="button" class="hb-btn hb-btn-sec" :disabled="locked" @click="begin" data-map-edit><tf-ico :n="edit ? 'x' : 'sliders'"></tf-ico>{{ t(edit ? 'map_edit_end' : 'map_edit') }}</button><template v-if="edit && changed"><button type="button" class="hb-btn hb-btn-pri" @click="$emit('save', rows, true)" data-map-save><tf-ico n="save"></tf-ico>{{ t('man_save_verify') }}</button><span class="text-xs text-mute">{{ t('map_edit_h') }}</span></template></div>
  <details class="text-xs"><summary class="hb-link !no-underline inline-block py-1">{{ t('map_points_show', m.points.length) }}</summary><tf-fit class="mt-2" :c="check" :duration="duration"></tf-fit></details></template>
</div>`,
  };
})();
