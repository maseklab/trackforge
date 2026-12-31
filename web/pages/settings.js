// Settings: ordinary options by topic, the rest behind "Advanced options", explanations behind "?" – as in HB Cluster.
(() => {
  const { t, api, toast } = TF;
  const SECTIONS = [['general', 'sliders'], ['look', 'eye'], ['library', 'film'], ['folders', 'folder'], ['tools', 'wrench'], ['security', 'shield'], ['about', 'info']];
  // options that stay hidden until asked for: section, name, is it different from the default?
  const ADV = [['general', 'set_slots', s => s.slots !== 1], ['library', 'set_threads', s => s.check_threads !== 2], ['library', 'set_gap', s => s.gap_min_ms !== 2000],
    ['security', 'sec_card_network', (s, sec) => sec.home_bypass || sec.behind_proxy || sec.public_stats === false]];
  TF.pages.settings = {
    data: () => ({ SECTIONS, news: null }),
    computed: {
      sec() { return this.S.sub || (this.S.narrow ? '' : 'general'); },
      s() { return this.S.settings; },
      adv() { return this.s.advanced || this.S.advPeek; },
      advHere() { return ADV.filter(a => a[0] === this.sec).map(a => ({ name: t(a[1]), changed: a[2](this.s, this.S.security || {}) })); },
      langs() { return [['en', 'English'], ['cs', 'Čeština']]; },
    },
    methods: {
      set(k, v) { TF.save({ [k]: v }); },
      num(k, ev) { const v = Math.round(Number(ev.target.value)); if (Number.isFinite(v)) TF.save({ [k]: v }); },
      async retry() { const r = await api('/api/tools/retry', {}); if (!r.ok || !r.data.ok) toast(t('toast_failed'), 'warn'); TF.poll(); },
      used(f) { return f.total ? Math.round((f.total - f.free) / f.total * 100) : 0; },
    },
    template: `
<div class="flex flex-col md:flex-row gap-6 items-start">
  <aside v-if="!S.narrow || !sec" class="w-full md:w-72 shrink-0 md:sticky md:top-4 space-y-4"><nav class="hb-card p-2 space-y-1" :aria-label="t('tab_settings')"><button v-for="x in SECTIONS" :key="x[0]" type="button" class="hb-set-nav" :class="sec === x[0] ? 'is-on' : ''" @click="go('settings', x[0])" :data-set="x[0]"><tf-ico :n="x[1]" c="w-5 h-5"></tf-ico><span><span class="block text-sm font-bold" :class="sec === x[0] ? '' : 'text-ink'">{{ t('set_' + x[0]) }}</span><span class="block text-[11px] text-mute leading-snug mt-0.5">{{ t('set_' + x[0] + '_d') }}</span></span></button></nav>
    <div class="px-3 space-y-3"><tf-sw :on="!!s.advanced" :label="t('set_adv')" @set="S.advPeek = false; set('advanced', $event)"></tf-sw><tf-sw :on="!!s.help_open" :label="t('set_help')" @set="set('help_open', $event)"></tf-sw></div></aside>
  <div v-if="sec" class="flex-1 min-w-0 w-full space-y-4" :data-section="sec">
    <button v-if="S.narrow" type="button" class="hb-btn hb-btn-sec" @click="go('settings', '')"><tf-ico n="chevron-right" class="rotate-180"></tf-ico>{{ t('tab_settings') }}</button>
    <h2 class="text-lg font-black text-strong">{{ t('set_' + sec) }}</h2>

    <template v-if="sec === 'general'"><div class="hb-card hb-grp"><div class="hb-row"><div class="text-sm font-bold text-ink">{{ t('set_lang') }}</div><div class="hb-seg"><button v-for="l in langs" :key="l[0]" type="button" :class="s.lang === l[0] ? 'is-on' : ''" @click="set('lang', l[0])">{{ l[1] }}</button></div></div>
        <div class="hb-row"><div class="text-sm font-bold text-ink">{{ t('set_wizard') }}</div><button type="button" class="hb-btn hb-btn-sec" @click="S.wizard = true"><tf-ico n="compass"></tf-ico>{{ t('set_wizard_btn') }}</button></div></div>
      <div class="hb-card hb-grp"><div class="hb-grp-h"><tf-ico n="list"></tf-ico>{{ t('set_queue') }}</div><tf-sw :on="s.double_confirm !== false" :label="t('set_confirm')" k="set_confirm_h" @set="set('double_confirm', $event)"></tf-sw><tf-sw :on="!!s.auto_clean" :label="t('set_clean')" k="set_clean_h" @set="set('auto_clean', $event)"></tf-sw>
        <div v-if="adv" class="hb-adv"><div class="hb-row"><div class="flex items-center text-sm font-bold text-ink">{{ t('set_slots') }}<tf-q k="set_slots_h"></tf-q></div><div class="hb-seg"><button v-for="n in 4" :key="n" type="button" :class="s.slots === n ? 'is-on' : ''" @click="set('slots', n)">{{ n }}</button></div></div><tf-help k="set_slots_h"></tf-help></div></div></template>

    <template v-if="sec === 'look'"><div class="hb-card hb-grp"><div class="hb-grp-h"><tf-ico n="eye"></tf-ico>{{ t('set_theme') }}</div><div class="grid sm:grid-cols-3 gap-2"><button type="button" class="hb-choice" :class="s.theme === 'dark' ? 'is-on' : ''" @click="set('theme', 'dark')"><div class="hb-title">{{ t('theme_dark') }}</div><div class="flex gap-1.5 mt-2"><i v-for="c in ['bg-deep', 'bg-card', 'bg-accent', 'bg-ok-hi', 'bg-warn-line', 'bg-bad-line']" :key="c" class="w-5 h-5 rounded border border-line2" :class="c"></i></div></button></div><p class="hb-help">{{ t('theme_more') }}</p></div></template>

    <template v-if="sec === 'library'"><div class="hb-card hb-grp"><div class="hb-grp-h"><tf-ico n="save"></tf-ico>{{ t('result_lbl') }}</div><div class="grid sm:grid-cols-2 gap-2"><button type="button" class="hb-choice" :class="!s.in_place ? 'is-on' : ''" @click="set('in_place', false)"><div class="hb-title">{{ t('res_new') }}</div><div class="hb-help mt-0.5">{{ t('res_new_text') }}</div></button><button type="button" class="hb-choice" :class="s.in_place ? 'is-on' : ''" @click="set('in_place', true)"><div class="hb-title">{{ t('res_over') }}</div><div class="hb-help mt-0.5">{{ t('res_over_text') }}</div></button></div><p class="hb-help">{{ t('set_result_note') }}</p></div>
      <div class="hb-card hb-grp"><div class="hb-grp-h"><tf-ico n="search"></tf-ico>{{ t('set_finds') }}</div><div><div class="hb-title">{{ t('fix_gap') }}</div><p class="hb-help mt-1">{{ t('fix_gap_text') }}</p></div><div><div class="hb-title">{{ t('fix_dts') }}</div><p class="hb-help mt-1">{{ t('fix_dts_text') }}</p></div></div>
      <div v-if="adv" class="hb-card hb-grp"><div class="hb-adv"><div class="hb-row"><label class="flex items-center text-sm font-bold text-ink" for="gapms">{{ t('set_gap') }}<tf-q k="set_gap_h"></tf-q></label><div class="flex items-center gap-2 text-xs text-mute"><input id="gapms" type="number" min="500" max="60000" step="100" class="hb-field w-28 font-mono" :value="s.gap_min_ms" @change="num('gap_min_ms', $event)">ms</div></div><tf-help k="set_gap_h"></tf-help></div>
        <div class="hb-adv"><div class="hb-row"><div class="flex items-center text-sm font-bold text-ink">{{ t('set_threads') }}<tf-q k="set_threads_h"></tf-q></div><div class="hb-seg"><button v-for="n in [1, 2, 4, 8]" :key="n" type="button" :class="s.check_threads === n ? 'is-on' : ''" @click="set('check_threads', n)">{{ n }}</button></div></div><tf-help k="set_threads_h"></tf-help></div></div></template>

    <template v-if="sec === 'folders'"><div class="hb-card hb-grp"><p class="hb-help !text-sm">{{ t('folders_text') }}</p><div v-if="S.storage.stalled" class="hb-well !border-warn p-3 text-xs text-warn-text flex gap-2"><tf-ico n="alert"></tf-ico>{{ t('storage_stalled', S.storage.stalled) }}</div>
        <div v-for="f in S.storage.folders" :key="f.path" class="hb-well p-3.5 space-y-2"><div class="flex items-center gap-2 flex-wrap"><tf-ico n="folder" class="text-accent-text"></tf-ico><b class="text-sm text-ink">{{ f.name }}</b><span class="hb-chip" :class="f.writable ? 'hb-chip-ok' : 'hb-chip-warn'">{{ t(f.writable ? 'can_write' : 'read_only') }}</span><span class="ml-auto text-xs text-mute font-mono">{{ t('free_of', size(f.free), size(f.total)) }}</span></div><div class="hb-bar !h-1.5"><i :class="used(f) > 97 ? 'is-held' : 'is-check'" :style="{ width: used(f) + '%' }"></i></div><div class="text-[11px] text-faint font-mono">{{ f.path }}</div></div>
        <div v-if="S.storage.known && !S.storage.folders.length" class="text-sm text-warn-text">{{ t('no_folders_text') }}</div></div></template>

    <template v-if="sec === 'tools'"><div class="hb-card hb-grp"><div class="flex items-center gap-2 flex-wrap"><div class="hb-grp-h"><tf-ico n="wrench"></tf-ico>{{ t('set_toolset') }}</div><span class="hb-chip" :class="S.tools.ready ? 'hb-chip-ok' : 'hb-chip-warn'">{{ S.tools.ready ? (S.tools.set || t('tools_own')) : t(S.tools.phase ? 'tools_getting' : 'tools_missing') }}</span></div><p class="hb-help">{{ t('tools_text') }}</p>
        <div v-if="S.tools.phase === 'install'" class="space-y-1.5"><div class="hb-bar"><i class="is-check" :style="{ width: S.tools.progress * 100 + '%' }"></i></div><div class="text-xs text-mute">{{ S.tools.step }}</div></div><div v-if="S.tools.error" class="text-xs text-bad-text">{{ S.tools.error }} <button type="button" class="hb-link" @click="retry">{{ t('again') }}</button></div>
        <dl class="hb-well divide-y divide-line"><div v-for="(v, n) in S.tools.versions" :key="n" class="flex justify-between px-3 py-2 text-xs font-mono"><dt class="text-ink">{{ n }}</dt><dd class="text-mute">{{ v || '–' }}</dd></div></dl></div></template>

    <tf-security v-if="sec === 'security'"></tf-security>

    <template v-if="sec === 'about'"><div class="hb-card hb-grp"><div class="flex items-center gap-4"><tf-logo c="w-16 h-16"></tf-logo><div><div class="text-xl font-black text-strong">TrackForge</div><div class="font-mono text-xs text-mute">v{{ S.version }}</div></div></div><p class="text-sm text-soft leading-relaxed max-w-3xl">{{ t('about_text') }}</p>
        <div class="flex flex-wrap gap-2"><a class="hb-btn hb-btn-sec" href="https://github.com/maseklab/trackforge" target="_blank" rel="noopener noreferrer">GitHub</a><a class="hb-btn hb-btn-sec" href="https://github.com/maseklab/trackforge/blob/main/CHANGELOG.md" target="_blank" rel="noopener noreferrer"><tf-ico n="doc"></tf-ico>{{ t('changelog') }}</a></div><p class="hb-help">{{ t('about_tools') }}</p></div></template>

    <div v-if="advHere.length" class="hb-advbar"><tf-ico n="sliders" class="text-mute"></tf-ico><div class="flex-1 min-w-[12rem] text-xs text-soft">{{ adv ? t('adv_shown') : tn('adv_more', advHere.length) }}<div v-if="!adv && advHere.some(a => a.changed)" class="text-warn-text mt-1">{{ t('adv_changed') }} {{ advHere.filter(a => a.changed).map(a => a.name).join(', ') }}</div></div><button type="button" class="hb-btn hb-btn-sec hb-btn-s" @click="adv ? (S.advPeek = false, set('advanced', false)) : (S.advPeek = true)">{{ t(adv ? 'adv_hide' : 'adv_show') }}</button></div>
  </div>
</div>`,
  };
})();
