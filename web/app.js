// The frame: header, pages, the bar at the bottom of a phone, windows and messages.
(() => {
  const { t, api } = TF;

  // The one place with the pages: their order, groups and names (tab_<id> in locales.js).
  TF.menu = [
    { id: 'dubs', icon: 'audio', group: 0 }, { id: 'library', icon: 'film', group: 0 }, { id: 'queue', icon: 'list', group: 0 }, { id: 'done', icon: 'clock', group: 0 },
    { id: 'logs', icon: 'doc', group: 1 }, { id: 'settings', icon: 'cog', group: 2 },
  ];

  TF.parts['tf-logo'] = { props: { c: { default: 'w-12 h-12' }, state: { default: '' } }, template: `<svg viewBox="0 0 64 64" fill="none" class="hb-logo shrink-0" :class="[c, state ? 'is-' + state : '']" aria-hidden="true"><defs><linearGradient id="tfg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" class="lg-a"/><stop offset=".5" class="lg-b"/><stop offset="1" class="lg-c"/></linearGradient></defs>
    <path d="M6 16H58M6 48H58" stroke="url(#tfg)" stroke-width="5" stroke-linecap="round"/><path d="M6 32H17M47 32H58" stroke="url(#tfg)" stroke-width="5" stroke-linecap="round"/><rect x="23" y="23" width="18" height="18" rx="5" stroke="url(#tfg)" stroke-width="4"/><rect class="lg-led" x="28" y="28" width="8" height="8" rx="2"/></svg>` };

  const Root = {
    computed: {
      groups() { return [0, 1, 2].map(g => this.items.filter(m => m.group === g)); },
      items() {
        const j = this.S.jobs || {}, wait = (j.WAITING || 0) + (j.PAUSED || 0) + (j.RUNNING || 0) + (j.ERROR || 0) + (j.CANCELLED || 0), st = this.S.library.states || {};
        const d = this.S.dubs || {}, n = { dubs: (d.check || 0) + (d.ready || 0), library: st.check || 0, queue: wait, done: j.COMPLETED || 0 }, c = { dubs: d.check ? 'hb-badge-warn' : 'hb-badge-accent', library: 'hb-badge-warn', queue: 'hb-badge-accent' };
        return TF.menu.map(m => ({ ...m, label: t('tab_' + m.id), n: n[m.id] || 0, cls: c[m.id] || '' }));
      },
      logo() { const j = this.S.jobs || {}; return this.S.offline || j.ERROR ? 'err' : (this.S.storage.stalled || (this.S.library.states || {}).check ? 'warn' : (j.RUNNING ? 'run' : '')); },
      page() { return 'tf-page-' + this.S.tab; },
      status() {
        const j = this.S.jobs || {};
        if (this.S.offline) return { c: 'hb-chip-bad', t: t('offline') };
        if (!this.S.tools.ready) return this.S.loaded ? { c: 'hb-chip-warn', t: t(this.S.tools.phase ? 'tools_getting' : 'tools_missing'), go: 'tools' } : null;
        if (this.S.storage.stalled) return { c: 'hb-chip-warn', t: t('storage_stalled', this.S.storage.stalled), go: 'folders' };
        if (j.RUNNING) return { c: 'hb-chip-ok', t: TF.tn('running_n', j.RUNNING), pulse: true, tab: 'queue' };
        if ((this.S.dubs || {}).measuring) return { c: 'hb-chip-accent', t: TF.tn('measuring_n', this.S.dubs.measuring), pulse: true, tab: 'dubs' };
        if ((this.S.check || {}).running) return { c: 'hb-chip-accent', t: t('checking'), pulse: true, tab: 'library' };
        const u = this.S.container || (this.S.desktop || {}).update || {};
        return u.version && ['', 'ready', 'exchanging'].includes(u.state) ? { c: 'hb-chip-new', t: t({ ready: 'upd_chip', exchanging: 'upd_exchanging' }[u.state] || 'upd_found', u.version), pulse: u.state === 'exchanging', go: 'app' } : null;
      },
      frozenAll() { return this.S.frozen > 0 && this.S.frozen >= (this.S.jobs.RUNNING || 0); },
    },
    methods: {
      async freeze() {
        const r = await api('/api/queue'); if (!r.ok) return;
        await api('/api/jobs/action', { ids: r.data.jobs.filter(j => j.status === 'RUNNING').map(j => j.id), action: this.frozenAll ? 'unfreeze' : 'freeze' }); TF.poll();
      },
      intake() { TF.save({ intake: this.S.settings.intake === false }, true); },
    },
    template: `
<div class="min-h-screen pb-24 md:pb-8">
  <header class="relative z-40 bg-deep border-b border-line"><div class="max-w-[1640px] mx-auto px-3 sm:px-5">
    <div class="flex items-center gap-3 h-16 md:h-[72px]"><button type="button" class="flex items-center gap-3 cursor-pointer" @click="go('dubs')" :aria-label="'TrackForge – ' + t('tab_dubs')"><tf-logo c="w-11 h-11 md:w-12 md:h-12" :state="logo"></tf-logo><span class="hidden sm:block text-xl font-black tracking-tight text-strong">TrackForge</span></button>
      <button v-if="S.version" type="button" class="hb-chip hb-chip-accent font-mono cursor-pointer" @click="go('settings', 'about')">v{{ S.version }}</button>
      <div class="flex-1 flex justify-center min-w-0"><button v-if="status" type="button" class="hb-chip !h-7 !px-3 !rounded-full max-w-full" :class="status.c" @click="status.go ? go('settings', status.go) : status.tab && go(status.tab)" data-status><span class="w-2 h-2 rounded-full bg-current shrink-0" :class="status.pulse ? 'hb-pulse' : ''"></span><span class="truncate">{{ status.t }}</span></button></div>
      <div class="flex items-center gap-2"><button v-if="S.jobs.RUNNING" type="button" class="hb-btn-sq hb-sq-main" :class="frozenAll ? '!bg-warn-line !text-on-bright !border-warn-text hb-pulse' : ''" @click="freeze" :aria-label="t(frozenAll ? 'act_go_on' : 'act_freeze')" :data-tip="t(frozenAll ? 'act_go_on' : 'act_freeze_all')"><tf-ico :n="frozenAll ? 'play' : 'pause'"></tf-ico><span class="hidden sm:inline font-mono">({{ S.jobs.RUNNING }})</span></button>
        <button v-if="S.loaded" type="button" class="hb-btn-sq" :class="S.settings.intake === false ? '!bg-warn-line !text-on-bright !border-warn-text hb-pulse' : '!bg-ok-tint/60 !border-ok !text-ok-text'" @click="intake" :aria-label="t(S.settings.intake === false ? 'intake_on' : 'intake_off')" :data-tip="t(S.settings.intake === false ? 'intake_on' : 'intake_off')" data-intake><tf-ico :n="S.settings.intake === false ? 'intake-off' : 'intake-on'"></tf-ico></button></div></div>
    <nav class="hidden md:flex items-center gap-3 border-t border-line/60 py-1.5" data-nav><div v-for="(g, n) in groups" :key="n" class="flex items-center gap-1 bg-deep border border-line rounded-2xl p-1" :class="['', 'mx-auto', ''][n]"><button v-for="m in g" :key="m.id" type="button" class="border rounded-xl h-9 px-4 flex items-center gap-2 text-xs font-bold uppercase tracking-wide cursor-pointer" :class="S.tab === m.id ? 'bg-accent-hi/15 text-accent-text border-accent-hi/50' : 'text-mute border-transparent hover:text-ink hover:bg-card'" @click="go(m.id)" :data-tab="m.id"><tf-ico :n="m.icon" c="w-5 h-5"></tf-ico><span v-if="n < 2 || S.tab === m.id">{{ m.label }}</span><span v-if="m.n" class="hb-badge" :class="m.cls">{{ num(m.n) }}</span></button></div></nav>
  </div></header>
  <main class="max-w-[1640px] mx-auto px-2.5 sm:px-5 pt-4"><component v-if="S.loaded" :is="page"></component><div v-else class="p-16 text-center text-mute text-sm">{{ t(S.offline ? 'offline_text' : 'loading') }}</div></main>

  <nav class="md:hidden fixed inset-x-0 z-40 bg-deep border-t border-line hb-mnav" :aria-label="t('pages')"><div class="grid grid-cols-[repeat(6,minmax(0,1fr))]"><button v-for="m in items" :key="m.id" type="button" class="relative flex flex-col items-center justify-center gap-0.5 min-h-[56px] cursor-pointer" :class="S.tab === m.id ? 'text-accent-text' : 'text-mute'" @click="go(m.id)" :data-mtab="m.id"><tf-ico :n="m.icon" c="w-6 h-6"></tf-ico><span class="text-[9px] min-[400px]:text-[10px] tracking-tighter min-[400px]:tracking-normal font-bold uppercase leading-none">{{ t('mtab_' + m.id) }}</span><span v-if="m.n" class="hb-badge absolute top-1 left-1/2 ml-2 !text-[9px]" :class="m.cls">{{ num(m.n) }}</span><span v-if="S.tab === m.id" class="absolute top-0 inset-x-4 h-0.5 rounded-full bg-accent-line"></span></button></div></nav>
  <tf-film v-if="S.film" :key="'f' + S.film"></tf-film><tf-job v-if="S.job" :key="'j' + S.job"></tf-job><tf-read v-if="S.words" :key="'w' + S.words"></tf-read><tf-wizard v-if="S.wizard"></tf-wizard>
  <div class="fixed right-4 bottom-20 md:bottom-4 z-[80] flex flex-col gap-2 items-end pointer-events-none max-w-[92vw]" role="status" data-toasts><div v-for="n in S.toasts" :key="n.id" class="hb-toast" :class="'is-' + n.type">{{ n.msg }}</div></div>
</div>`,
  };

  const app = Vue.createApp({});
  app.mixin(TF.mixin);
  app.component('tf-root', Root);
  for (const [name, c] of Object.entries(TF.parts)) app.component(name, c);
  for (const [name, c] of Object.entries(TF.pages)) app.component('tf-page-' + name, c);
  app.config.errorHandler = e => { console.error(e); TF.toast(String(e && e.message || e), 'error'); };

  const from = TF.fromHash() || (history.state && TF.menu.some(m => m.id === history.state.tab) ? history.state : null);
  TF.S.tab = from ? from.tab : 'dubs';
  TF.S.sub = from ? from.sub || '' : '';
  history.replaceState({ tab: TF.S.tab, sub: TF.S.sub }, '', '/');
  document.addEventListener('keydown', e => { if (e.key === 'Escape') { if (TF.S.words) TF.closeWindow('words'); else if (TF.S.job) TF.closeWindow('job'); else if (TF.S.film) TF.closeWindow('film'); } });
  app.mount('#app');
  TF.poll();
})();
