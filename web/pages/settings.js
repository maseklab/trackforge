// Settings: ordinary options by topic, the rest behind "Advanced options", explanations behind "?" – as in HB Cluster.
(() => {
  const { t, api, toast } = TF;
  const SECTIONS = [['general', 'sliders'], ['look', 'eye'], ['dubs', 'audio'], ['library', 'film'], ['folders', 'folder'], ['tools', 'wrench'], ['security', 'shield'], ['app', 'desktop'], ['about', 'info']];
  // options that stay hidden until asked for: section, name, is it different from the default?
  const ADV = [['general', 'set_slots', s => s.slots !== 1], ['dubs', 'set_order', s => (s.order || []).length > 0], ['dubs', 'set_default', s => s.default_flag !== 'none'], ['dubs', 'set_measure', s => s.measure_slots !== 2 || s.measure_points !== 10 || s.auto_measure === false || (s.compare || 'auto') !== 'auto'], ['library', 'set_threads', s => s.check_threads !== 2], ['library', 'set_sync', s => s.sync_limit_ms !== 120], ['library', 'set_gap', s => s.gap_min_ms !== 2000],
    ['security', 'sec_card_network', (s, sec) => sec.home_bypass || sec.behind_proxy || sec.public_stats === false]];
  // a theme shown in its own colours (data-theme on the sample)
  TF.parts['tf-themes'] = {
    props: { short: { type: Boolean, default: false } },
    computed: { now() { return this.S.themeOwn || this.S.settings.theme; } },
    methods: {
      pick(x) { if (this.S.themeOwn) TF.themeOwn(x); else { TF.save({ theme: x }, this.short); TF.paint(); } },
      own(on) { TF.themeOwn(on ? this.S.settings.theme : ''); },
    },
    template: `<div class="space-y-3" data-themes><div class="grid gap-2" :class="short ? 'grid-cols-3 sm:grid-cols-5' : 'grid-cols-2 sm:grid-cols-3 lg:grid-cols-5'"><button v-for="x in THEMES" :key="x" type="button" class="hb-choice !p-2" :class="now === x ? 'is-on' : ''" @click="pick(x)" :data-theme-pick="x" :aria-pressed="now === x">
        <div :data-theme="x" class="rounded-lg border border-line2 bg-bg p-2 space-y-1.5" aria-hidden="true"><div class="flex gap-1 items-center"><i class="w-3 h-1.5 rounded-full bg-accent"></i><i class="flex-1 h-1.5 rounded-full bg-deep border border-line"></i></div><div class="rounded bg-card border border-line p-1.5 space-y-1"><i class="block h-1.5 w-3/4 rounded-full bg-strong"></i><i class="block h-1.5 w-1/2 rounded-full bg-mute"></i><div class="flex gap-1 pt-0.5"><i class="w-3 h-3 rounded bg-ok"></i><i class="w-3 h-3 rounded bg-warn-line"></i><i class="w-3 h-3 rounded bg-bad"></i></div></div></div>
        <div class="hb-title mt-2 text-xs">{{ t('theme_' + x) }}</div><div v-if="!short" class="hb-help">{{ t('theme_' + x + '_d') }}</div></button></div>
      <template v-if="!short"><tf-sw :on="!!S.themeOwn" :label="t('theme_own')" @set="own" data-theme-own></tf-sw><p class="hb-help">{{ t('theme_own_h') }}</p></template></div>`,
    created() { this.THEMES = TF.THEMES; },
  };
  TF.pages.settings = {
    data: () => ({ news: null, pick: false }),
    computed: {
      SECTIONS() { return SECTIONS.filter(x => x[0] !== 'app' || this.S.desktop || this.S.container); },
      sec() { return this.S.sub || (this.S.narrow ? '' : 'general'); },
      s() { return this.S.settings; },
      adv() { return this.s.advanced || this.S.advPeek; },
      advHere() { return ADV.filter(a => a[0] === this.sec).map(a => ({ name: t(a[1]), changed: a[2](this.s, this.S.security || {}) })); },
      langs() { return [['en', 'English'], ['cs', 'Čeština']]; },
      kinds() { return TF.KINDS; },
    },
    methods: {
      set(k, v) { TF.save({ [k]: v }); },
      watch(k) { const w = this.s.watch || []; this.set('watch', w.includes(k) ? w.filter(x => x !== k) : [...w, k]); },
      outDir(p) { this.pick = false; this.set('dub_out', p); },
      num(k, ev) { const v = Math.round(Number(ev.target.value)); if (Number.isFinite(v)) TF.save({ [k]: v }); },
      async retry() { const r = await api('/api/tools/retry', {}); if (!r.ok || !r.data.ok) toast(t('toast_failed'), 'warn'); TF.poll(); },
    },
    template: `
<div class="flex flex-col md:flex-row gap-6 items-start">
  <aside v-if="!S.narrow || !sec" class="w-full md:w-72 shrink-0 md:sticky md:top-4 md:max-h-[calc(100vh-2rem)] md:overflow-y-auto space-y-4"><nav class="hb-card p-2 space-y-1" :aria-label="t('tab_settings')"><button v-for="x in SECTIONS" :key="x[0]" type="button" class="hb-set-nav" :class="sec === x[0] ? 'is-on' : ''" @click="go('settings', x[0])" :data-set="x[0]"><tf-ico :n="x[1]" c="w-5 h-5"></tf-ico><span><span class="block text-sm font-bold" :class="sec === x[0] ? '' : 'text-ink'">{{ t('set_' + x[0]) }}</span><span class="block text-[11px] text-mute leading-snug mt-0.5">{{ t(x[0] === 'app' && S.container ? 'upd_title' : 'set_' + x[0] + '_d') }}</span></span></button></nav>
    <div class="px-3 space-y-3"><tf-sw :on="!!s.advanced" :label="t('set_adv')" @set="S.advPeek = false; set('advanced', $event)"></tf-sw><tf-sw :on="!!s.help_open" :label="t('set_help')" @set="set('help_open', $event)"></tf-sw></div></aside>
  <div v-if="sec" class="flex-1 min-w-0 w-full space-y-4" :data-section="sec">
    <button v-if="S.narrow" type="button" class="hb-btn hb-btn-sec" @click="go('settings', '')"><tf-ico n="chevron-right" class="rotate-180"></tf-ico>{{ t('tab_settings') }}</button>
    <h2 class="text-lg font-black text-strong">{{ t('set_' + sec) }}</h2>

    <template v-if="sec === 'general'"><div class="hb-card hb-grp"><div class="hb-row"><div class="text-sm font-bold text-ink">{{ t('set_lang') }}</div><div class="hb-seg"><button v-for="l in langs" :key="l[0]" type="button" :class="s.lang === l[0] ? 'is-on' : ''" @click="set('lang', l[0])">{{ l[1] }}</button></div></div>
        <div class="hb-row"><div class="text-sm font-bold text-ink">{{ t('set_wizard') }}</div><button type="button" class="hb-btn hb-btn-sec" @click="S.wizard = true"><tf-ico n="compass"></tf-ico>{{ t('set_wizard_btn') }}</button></div></div>
      <div class="hb-card hb-grp"><div class="hb-grp-h"><tf-ico n="list"></tf-ico>{{ t('set_queue') }}</div><tf-sw :on="s.double_confirm !== false" :label="t('set_confirm')" k="set_confirm_h" @set="set('double_confirm', $event)"></tf-sw><tf-sw :on="!!s.auto_clean" :label="t('set_clean')" k="set_clean_h" @set="set('auto_clean', $event)"></tf-sw>
        <div v-if="adv" class="hb-adv"><div class="hb-row"><div class="flex items-center text-sm font-bold text-ink">{{ t('set_slots') }}<tf-q k="set_slots_h"></tf-q></div><div class="hb-seg"><button v-for="n in 4" :key="n" type="button" :class="s.slots === n ? 'is-on' : ''" @click="set('slots', n)">{{ n }}</button></div></div><tf-help k="set_slots_h"></tf-help></div></div></template>

    <template v-if="sec === 'look'"><div class="hb-card hb-grp"><div class="hb-grp-h"><tf-ico n="eye"></tf-ico>{{ t('set_theme') }}</div><tf-themes></tf-themes></div></template>

    <template v-if="sec === 'dubs'"><div class="hb-card hb-grp"><div class="hb-grp-h"><tf-ico n="audio"></tf-ico>{{ t('set_add') }}</div><div><div class="flex items-center text-sm font-bold text-ink">{{ t('set_langs') }}<tf-q k="set_langs_h"></tf-q></div><tf-help k="set_langs_h"></tf-help><tf-lang-list class="mt-2" :value="s.langs" :empty="t('set_langs_none')" @set="set('langs', $event)" data-set-langs></tf-lang-list></div>
        <tf-sw :on="s.keep_audio !== false" :label="t('set_keep_audio')" @set="set('keep_audio', $event)"></tf-sw><tf-sw :on="s.keep_subs !== false" :label="t('set_keep_subs')" @set="set('keep_subs', $event)"></tf-sw><tf-sw :on="s.keep_chapters !== false" :label="t('set_keep_chapters')" @set="set('keep_chapters', $event)"></tf-sw>
        <div v-if="adv" class="hb-adv"><div class="flex items-center text-sm font-bold text-ink">{{ t('set_order') }}<tf-q k="set_order_h"></tf-q></div><tf-help k="set_order_h"></tf-help><tf-lang-list class="mt-2" :value="s.order" orig :empty="t('set_order_none')" @set="set('order', $event)"></tf-lang-list></div></div>
      <div class="hb-card hb-grp"><div class="hb-grp-h"><tf-ico n="film"></tf-ico>{{ t('set_finish') }}</div>
        <div class="hb-row"><label class="flex items-center text-sm font-bold text-ink" for="set-fb">{{ t('set_fallback') }}<tf-q k="set_fallback_h"></tf-q></label><select id="set-fb" class="hb-field" :value="s.fallback" @change="set('fallback', $event.target.value)"><option value="">{{ t('fb_none') }}</option><option value="ac3_640">AC-3 640 kb/s</option><option value="eac3_480">E-AC-3 480 kb/s</option><option value="ac3_448">AC-3 448 kb/s</option></select></div><tf-help k="set_fallback_h"></tf-help>
        <div class="hb-row"><div class="flex items-center text-sm font-bold text-ink">{{ t('set_names') }}<tf-q k="set_names_h"></tf-q></div><div class="hb-seg"><button v-for="x in ['keep', 'distinct', 'drop']" :key="x" type="button" :class="s.names === x ? 'is-on' : ''" @click="set('names', x)">{{ t('names_' + x) }}</button></div></div><tf-help k="set_names_h"></tf-help>
        <div v-if="adv" class="hb-adv"><div class="hb-row"><div class="flex items-center text-sm font-bold text-ink">{{ t('set_default') }}<tf-q k="set_default_h"></tf-q></div><div class="hb-seg"><button v-for="x in ['none', 'source', 'first']" :key="x" type="button" :class="s.default_flag === x ? 'is-on' : ''" @click="set('default_flag', x)">{{ t('default_' + x) }}</button></div></div><tf-help k="set_default_h"></tf-help></div>
        <tf-sw :on="!!s.ass_to_srt" :label="t('set_ass')" k="set_ass_h" @set="set('ass_to_srt', $event)"></tf-sw><tf-sw :on="!!s.drop_empty" :label="t('set_empty')" @set="set('drop_empty', $event)"></tf-sw><tf-sw :on="!!s.dedup_subs" :label="t('set_dedup')" @set="set('dedup_subs', $event)"></tf-sw><tf-sw :on="!!s.drop_ads" :label="t('set_ads')" k="set_ads_h" @set="set('drop_ads', $event)"></tf-sw><tf-sw :on="!!s.sub_text" :label="t('set_sub_text')" k="set_sub_text_h" @set="set('sub_text', $event)" data-set-subtext></tf-sw><tf-sw :on="!!s.take_forced" :label="t('set_forced')" k="set_forced_h" @set="set('take_forced', $event)"></tf-sw><tf-sw :on="!!s.clean" :label="t('set_junk')" k="set_junk_h" @set="set('clean', $event)"></tf-sw></div>
      <div class="hb-card hb-grp"><div class="hb-grp-h"><tf-ico n="stack"></tf-ico>{{ t('set_cut') }}<span class="hb-tag">ALFA</span></div>
        <div class="hb-row"><div class="flex items-center text-sm font-bold text-ink">{{ t('map_fill') }}<tf-q k="set_fill_h"></tf-q></div><div class="hb-seg"><button v-for="x in ['original', 'silence']" :key="x" type="button" :class="s.fill === x ? 'is-on' : ''" @click="set('fill', x)">{{ t('fill_' + x) }}</button></div></div><tf-help k="set_fill_h"></tf-help>
        <tf-sw v-if="s.fill !== 'silence'" :on="s.fill_captions !== false" :label="t('set_fill_captions')" k="set_fill_captions_h" @set="set('fill_captions', $event)"></tf-sw></div>
      <div class="hb-card hb-grp"><div class="hb-grp-h"><tf-ico n="save"></tf-ico>{{ t('set_out') }}</div><div class="hb-row"><div class="min-w-0"><div class="text-sm font-bold text-ink">{{ t(s.dub_out ? 'set_out_dir' : 'set_out_next') }}</div><div class="hb-help break-all">{{ s.dub_out || t('set_out_next_h') }}</div></div><div class="flex gap-2"><button v-if="s.dub_out" type="button" class="hb-btn hb-btn-sec" @click="set('dub_out', '')">{{ t('set_out_reset') }}</button><button type="button" class="hb-btn hb-btn-sec" @click="pick = true"><tf-ico n="folder"></tf-ico>{{ t('out_dir_pick') }}</button></div></div></div>
      <div v-if="adv" class="hb-card hb-grp"><div class="hb-adv space-y-3"><div class="hb-title">{{ t('set_measure') }}</div><div class="hb-row"><label class="flex items-center text-sm font-bold text-ink" for="set-compare">{{ t('set_compare') }}<tf-q k="set_compare_h"></tf-q></label><select id="set-compare" class="hb-field" :value="s.compare" @change="set('compare', $event.target.value)"><option v-for="x in ['auto', 'whole', 'quick']" :key="x" :value="x">{{ t('compare_' + x) }}</option></select></div><tf-help k="set_compare_h"></tf-help><tf-sw :on="s.auto_measure !== false" :label="t('set_auto')" @set="set('auto_measure', $event)"></tf-sw><div class="hb-row"><div class="flex items-center text-sm font-bold text-ink">{{ t('set_mslots') }}<tf-q k="set_mslots_h"></tf-q></div><div class="hb-seg"><button v-for="n in 4" :key="n" type="button" :class="s.measure_slots === n ? 'is-on' : ''" @click="set('measure_slots', n)">{{ n }}</button></div></div><tf-help k="set_mslots_h"></tf-help>
        <div class="hb-row"><div class="flex items-center text-sm font-bold text-ink">{{ t('set_mpoints') }}<tf-q k="set_mpoints_h"></tf-q></div><div class="hb-seg"><button v-for="n in [5, 10, 15, 25]" :key="n" type="button" :class="s.measure_points === n ? 'is-on' : ''" @click="set('measure_points', n)">{{ n }}</button></div></div><tf-help k="set_mpoints_h"></tf-help></div></div>
      <tf-pick-win v-if="pick" kind="out" side="out" :title="t('out_dir_pick')" :hint="t('out_dir_h')" :yes="t('pick_this_dir')" @done="outDir" @close="pick = false"></tf-pick-win></template>

    <template v-if="sec === 'library'"><div class="hb-card hb-grp"><div class="hb-grp-h"><tf-ico n="save"></tf-ico>{{ t('result_lbl') }}</div><div class="grid sm:grid-cols-2 gap-2"><button type="button" class="hb-choice" :class="!s.in_place ? 'is-on' : ''" @click="set('in_place', false)"><div class="hb-title">{{ t('res_new') }}</div><div class="hb-help mt-0.5">{{ t('res_new_text') }}</div></button><button type="button" class="hb-choice" :class="s.in_place ? 'is-on' : ''" @click="set('in_place', true)"><div class="hb-title">{{ t('res_over') }}</div><div class="hb-help mt-0.5">{{ t('res_over_text') }}</div></button></div><p class="hb-help">{{ t('set_result_note') }}</p></div>
      <div class="hb-card hb-grp"><div class="hb-grp-h"><tf-ico n="search"></tf-ico>{{ t('set_finds') }}</div><p class="hb-help">{{ t('set_finds_h') }}</p><tf-sw v-for="x in kinds" :key="x" :on="(s.watch || []).includes(x)" :label="t('kind_' + x)" :k="'fix_' + x + '_text'" @set="watch(x)" :data-watch="x"></tf-sw></div>
      <div class="hb-card hb-grp"><div class="hb-grp-h"><tf-ico n="doc"></tf-ico>{{ t('kind_text') }}<span class="hb-tag">ALFA</span></div><div><div class="flex items-center text-sm font-bold text-ink">{{ t('set_text_langs') }}<tf-q k="set_text_langs_h"></tf-q></div><tf-help k="set_text_langs_h"></tf-help><tf-lang-list class="mt-2" :value="s.text_langs" :empty="t('set_text_langs_none')" @set="set('text_langs', $event)" data-set-textlangs></tf-lang-list></div></div>
      <div v-if="adv" class="hb-card hb-grp"><div class="hb-adv"><div class="hb-row"><label class="flex items-center text-sm font-bold text-ink" for="gapms">{{ t('set_gap') }}<tf-q k="set_gap_h"></tf-q></label><div class="flex items-center gap-2 text-xs text-mute"><input id="gapms" type="number" min="500" max="60000" step="100" class="hb-field w-28 font-mono" :value="s.gap_min_ms" @change="num('gap_min_ms', $event)">ms</div></div><tf-help k="set_gap_h"></tf-help></div>
        <div class="hb-adv"><div class="hb-row"><label class="flex items-center text-sm font-bold text-ink" for="syncms">{{ t('set_sync') }}<tf-q k="set_sync_h"></tf-q></label><div class="flex items-center gap-2 text-xs text-mute"><input id="syncms" type="number" min="60" max="1000" step="10" class="hb-field w-28 font-mono" :value="s.sync_limit_ms" @change="num('sync_limit_ms', $event)">ms</div></div><tf-help k="set_sync_h"></tf-help></div>
        <div class="hb-adv"><div class="hb-row"><div class="flex items-center text-sm font-bold text-ink">{{ t('set_threads') }}<tf-q k="set_threads_h"></tf-q></div><div class="hb-seg"><button v-for="n in [1, 2, 4, 8]" :key="n" type="button" :class="s.check_threads === n ? 'is-on' : ''" @click="set('check_threads', n)">{{ n }}</button></div></div><tf-help k="set_threads_h"></tf-help></div></div></template>

    <template v-if="sec === 'folders'"><div class="hb-card hb-grp"><p class="hb-help !text-sm">{{ t(S.desktop ? 'folders_text_desk' : 'folders_text') }}</p><div v-if="S.storage.stalled" class="hb-well !border-warn p-3 text-xs text-warn-text flex gap-2"><tf-ico n="alert"></tf-ico>{{ t('storage_stalled', S.storage.stalled) }}</div>
        <tf-folders></tf-folders></div></template>

    <template v-if="sec === 'tools'"><div class="hb-card hb-grp"><div class="flex items-center gap-2 flex-wrap"><div class="hb-grp-h"><tf-ico n="wrench"></tf-ico>{{ t('set_toolset') }}</div><span class="hb-chip" :class="S.tools.ready ? 'hb-chip-ok' : 'hb-chip-warn'">{{ S.tools.ready ? (S.tools.set || t('tools_own')) : t(S.tools.phase ? 'tools_getting' : 'tools_missing') }}</span></div><p class="hb-help">{{ t('tools_text') }}</p>
        <div v-if="S.tools.phase === 'install'" class="space-y-1.5"><div class="hb-bar"><i class="is-check" :style="{ width: S.tools.progress * 100 + '%' }"></i></div><div class="text-xs text-mute">{{ S.tools.step }}</div></div><div v-if="S.tools.error" class="text-xs text-bad-text">{{ S.tools.error }} <button type="button" class="hb-link" @click="retry">{{ t('again') }}</button></div>
        <dl class="hb-well divide-y divide-line"><div v-for="(v, n) in S.tools.versions" :key="n" class="flex justify-between px-3 py-2 text-xs font-mono"><dt class="text-ink">{{ n }}</dt><dd class="text-mute">{{ v || '–' }}</dd></div></dl></div></template>

    <tf-security v-if="sec === 'security'"></tf-security>

    <template v-if="sec === 'app'"><tf-desk v-if="S.desktop"></tf-desk><tf-update v-else-if="S.container"></tf-update></template>
    <template v-if="sec === 'about'"><div class="hb-card hb-grp"><div class="flex items-center gap-4"><tf-logo c="w-16 h-16"></tf-logo><div><div class="text-xl font-black text-strong">TrackForge</div><div class="font-mono text-xs text-mute">v{{ S.version }}</div></div></div><p class="text-sm text-soft leading-relaxed max-w-3xl">{{ t('about_text') }}</p>
        <div class="flex flex-wrap gap-2"><a class="hb-btn hb-btn-sec" href="https://github.com/maseklab/trackforge" target="_blank" rel="noopener noreferrer">GitHub</a><a class="hb-btn hb-btn-sec" href="https://github.com/maseklab/trackforge/blob/main/CHANGELOG.md" target="_blank" rel="noopener noreferrer"><tf-ico n="doc"></tf-ico>{{ t('changelog') }}</a></div><p class="hb-help">{{ t('about_tools') }}</p></div></template>

    <div v-if="advHere.length" class="hb-advbar"><tf-ico n="sliders" class="text-mute"></tf-ico><div class="flex-1 min-w-[12rem] text-xs text-soft">{{ adv ? t('adv_shown') : tn('adv_more', advHere.length) }}<div v-if="!adv && advHere.some(a => a.changed)" class="text-warn-text mt-1">{{ t('adv_changed') }} {{ advHere.filter(a => a.changed).map(a => a.name).join(', ') }}</div></div><button type="button" class="hb-btn hb-btn-sec hb-btn-s" @click="adv ? (S.advPeek = false, set('advanced', false)) : (S.advPeek = true)">{{ t(adv ? 'adv_hide' : 'adv_show') }}</button></div>
  </div>
</div>`,
  };
})();
