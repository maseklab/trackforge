// Live log. "Now" follows the server, the other periods read the files (30 days).
(() => {
  const { t, api, toast } = TF;
  const keep = Vue.reactive({ src: '', period: 0, errors: false, q: '', searching: false, follow: true });
  const SRC = ['app', 'check', 'job', 'security'];
  TF.pages.logs = {
    data: () => ({ k: keep, rows: [], last: 0, copied: false }),
    computed: {
      view() { const w = this.k.q.toLowerCase(); return this.rows.filter(r => (!this.k.src || r.src === this.k.src) && (!this.k.errors || r.level !== 'info') && (!w || r.msg.toLowerCase().includes(w))); },
      days() {
        const out = []; let day = '';
        for (const r of this.view.slice(-5000)) {
          const d = new Date(r.ts * 1000).toLocaleDateString(this.S.lang === 'cs' ? 'cs-CZ' : 'en-GB', { weekday: 'long', day: 'numeric', month: 'numeric', year: 'numeric' });
          if (d !== day) { out.push({ day: d, rows: [] }); day = d; }
          out[out.length - 1].rows.push(r);
        }
        return out;
      },
    },
    watch: { 'k.period'() { this.rows = []; this.last = 0; this.load(); }, 'S.logLast'() { if (!this.k.period) this.load(); }, view() { this.bottom(); } },
    mounted() { this.load(); },
    methods: {
      async load() {
        const p = this.k.period, r = await api(p ? `/api/logs/history?days=${p}` : `/api/logs?after=${this.last}`);
        if (!r.ok || p !== this.k.period) return;
        if (p) this.rows = r.data.rows;
        else { if (r.data.last < this.last) this.rows = []; const have = this.last; this.rows = this.rows.concat(r.data.rows.filter(x => x.n > have)).slice(-3000); this.last = r.data.last; }
      },
      bottom() { if (this.k.follow) this.$nextTick(() => { const b = this.$refs.box; if (b) b.scrollTop = b.scrollHeight; }); },
      time(ts) { return new Date(ts * 1000).toLocaleTimeString('cs-CZ', { hour: '2-digit', minute: '2-digit', second: '2-digit' }); },
      async copy() {
        const text = this.view.map(r => `${new Date(r.ts * 1000).toLocaleString()} ${r.msg}`).join('\n');
        try { await navigator.clipboard.writeText(text); } catch (e) {
          const a = document.createElement('textarea'); a.value = text; document.body.appendChild(a); a.select(); document.execCommand('copy'); a.remove();
        }
        this.copied = true; setTimeout(() => { this.copied = false; }, 1500);
      },
      download() { location.href = `/api/logs/download?days=${this.k.period || 1}`; },
      async clear() { if (!TF.confirmed('log')) return; const r = await api('/api/logs', undefined, 'DELETE'); if (r.ok) { this.rows = []; this.last = 0; toast(t('toast_log_cleared')); this.load(); } },
    },
    created() { this.SRC = SRC; },
    template: `
<div class="space-y-3.5"><div class="hb-card hb-tab-head space-y-3"><div class="flex items-center gap-1.5 flex-wrap"><span class="hb-eyebrow mr-1 w-full sm:w-auto">{{ t('log_sources') }}</span>
    <div class="hb-states"><button type="button" class="hb-pill" :class="!k.src ? 'is-on' : ''" @click="k.src = ''">{{ t('all') }}</button><button v-for="s in SRC" :key="s" type="button" class="hb-pill hb-pill-accent" :class="k.src === s ? 'is-on' : ''" @click="k.src = s">{{ t('src_' + s) }}</button></div>
    <div class="flex items-center gap-2 ml-auto pt-1 sm:pt-0"><tf-sq icon="search" :label="t('search')" :class="k.searching ? 'is-on' : ''" @click="k.searching = !k.searching; k.searching || (k.q = '')"></tf-sq><tf-sq icon="alert" :label="t('log_errors')" :class="k.errors ? 'is-on' : ''" @click="k.errors = !k.errors"></tf-sq><tf-sq icon="chevron-double-down" :label="t('log_follow')" :class="k.follow ? 'is-on' : ''" @click="k.follow = !k.follow; bottom()"></tf-sq><span class="hb-tb-sep"></span>
      <tf-sq :icon="copied ? 'check' : 'copy'" :label="t('copy')" @click="copy"></tf-sq><tf-sq icon="download" :label="t('download')" @click="download"></tf-sq><tf-sq icon="trash" :label="t('log_clear')" armed="log" :question="t('q_delete')" class="hb-sq-danger" @click="clear"></tf-sq></div></div>
    <div class="flex items-center gap-2 flex-wrap"><span class="hb-eyebrow">{{ t('log_period') }}</span><div class="hb-seg"><button v-for="p in [0, 1, 7, 30]" :key="p" type="button" :class="k.period === p ? 'is-on' : ''" @click="k.period = p">{{ t('per_' + p) }}</button></div><span class="text-xs text-mute">{{ t('log_lines', num(view.length)) }}</span><input v-if="k.searching" v-model.trim="k.q" type="search" class="hb-field flex-1 min-w-[10rem]" :placeholder="t('search_log')" autofocus></div></div>
  <div ref="box" class="hb-card !bg-deep font-mono text-xs overflow-auto max-h-[calc(100vh-19rem)] min-h-[14rem]" data-log><div v-if="!view.length" class="p-6 text-mute text-center">{{ t('log_empty') }}</div>
    <template v-for="d in days" :key="d.day"><div class="hb-log-day">{{ d.day }}</div><div v-for="(r, i) in d.rows" :key="r.n || i" class="hb-log-row" :class="{ warn: 'text-warn-text', error: 'text-bad-text' }[r.level] || 'text-ink'"><span class="text-mute">{{ time(r.ts) }}</span><span class="hb-chip hb-chip-accent !h-4 !text-[9px]">{{ t('src_s_' + r.src) }}</span><span class="hb-log-msg">{{ r.msg }}</span></div></template></div>
</div>`,
  };
})();
