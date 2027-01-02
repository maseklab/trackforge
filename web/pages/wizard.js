// First run: language, sign-in (recommended and switched on, but it can be switched off or the whole wizard skipped – as in HB
// Cluster), connected folders and the first check.
(() => {
  const { t, api, toast } = TF;
  TF.parts['tf-wizard'] = {
    data: () => ({ step: 1, want: true, f: { new1: '', new2: '', remember: true }, busy: false }),
    computed: { on() { return !!(this.S.security || {}).enabled; } },
    methods: {
      async to(n) {
        if (this.step === 1 && n !== 1 && !this.on && this.want) {
          if (!this.f.new1) { toast(t('onb_sec_need_pw_or_off'), 'warn'); this.$refs.pw && this.$refs.pw.focus(); return; }
          if (!await this.turnOn()) return;
        }
        this.step = n;
      },
      async turnOn() { this.busy = true; const ok = await TF.signinOn(this.f); this.busy = false; return ok; },
      async finish(check) { this.S.wizard = false; await TF.save({ onboarding_done: true }, true); if (check) { const r = await api('/api/library/check', {}); if (r.ok) TF.go('library'); TF.poll(); } else TF.go('dubs'); },
    },
    template: `
<div class="hb-modal-ov !z-[58]" role="dialog" aria-modal="true"><div class="hb-card hb-modal hb-modal-m space-y-5 !border-accent" data-wizard>
  <div class="hb-modal-head flex items-start gap-3"><tf-logo c="w-10 h-10"></tf-logo><div class="flex-1"><div class="text-lg font-black text-strong">{{ t('onb_title') }}</div><div class="text-xs text-mute">{{ t('onb_sub') }}</div></div><tf-sq icon="x" :label="t('onb_skip')" @click="finish(false)" data-wizard-skip></tf-sq></div>
  <div class="grid grid-cols-3 gap-2"><button v-for="n in 3" :key="n" type="button" @click="to(n)" class="hb-choice flex items-center gap-2" :class="step === n ? 'is-on' : ''"><span class="hb-badge" :class="step === n ? 'hb-badge-accent' : ''">{{ n < step ? '✓' : n }}</span><span class="text-xs font-bold">{{ t('onb_step' + n) }}</span></button></div>
  <template v-if="step === 1"><div class="hb-well p-4 hb-row"><div class="text-sm font-bold text-ink">{{ t('set_lang') }}</div><div class="hb-seg"><button v-for="l in [['en', 'English'], ['cs', 'Čeština']]" :key="l[0]" type="button" :class="S.lang === l[0] ? 'is-on' : ''" @click="TFsave({ lang: l[0] })">{{ l[1] }}</button></div></div>
    <div class="hb-well p-4 space-y-3" :class="on ? '!border-ok' : want ? '!border-accent' : ''"><div class="flex items-start gap-3"><tf-ico n="shield" c="w-5 h-5" :class="on ? 'text-ok-text' : 'text-accent-text'"></tf-ico><div class="flex-1"><div class="text-sm font-bold text-ink flex items-center gap-2 flex-wrap">{{ t(on ? 'onb_sec_done' : 'onb_sec_hdr') }}<span v-if="!on" class="hb-chip hb-chip-accent">{{ t('onb_sec_rec') }}</span></div><p class="hb-help mt-1">{{ t(on ? 'onb_sec_done_desc' : want ? 'onb_sec_desc' : 'onb_sec_off_note') }}</p></div>
        <button v-if="!on" type="button" role="switch" :aria-checked="want" :aria-label="t('onb_sec_hdr')" class="hb-sw" :class="want ? 'is-on' : ''" @click="want = !want" data-wizard-signin><i></i></button></div>
      <form v-if="!on && want" class="space-y-3" autocomplete="on" @submit.prevent="turnOn"><input type="text" name="username" autocomplete="username" value="admin" class="hidden" tabindex="-1" aria-hidden="true"><div class="grid sm:grid-cols-2 gap-3"><label class="text-xs text-soft font-semibold space-y-1"><span>{{ t('sec_pw_new_lbl') }}</span><input ref="pw" type="password" autocomplete="new-password" v-model="f.new1" class="hb-field w-full" data-wizard-pw></label><label class="text-xs text-soft font-semibold space-y-1"><span>{{ t('sec_pw_repeat_lbl') }}</span><input type="password" autocomplete="new-password" v-model="f.new2" class="hb-field w-full" data-wizard-pw2></label></div>
        <div class="flex items-center justify-between gap-3 flex-wrap"><span class="hb-help flex-1 min-w-[12rem]">{{ t('onb_sec_skip_hint') }}</span><button type="submit" class="hb-btn hb-btn-pri" :disabled="busy || !f.new1"><tf-ico n="shield"></tf-ico>{{ t('sec_enable_btn') }}</button></div></form></div>
    <div class="hb-well p-4 space-y-3"><div class="text-sm font-bold text-ink">{{ t('set_theme') }}</div><tf-themes short></tf-themes></div></template>
  <template v-else-if="step === 2"><div class="hb-well p-4 space-y-3"><div class="flex items-center gap-2"><tf-ico n="audio" c="w-5 h-5" class="text-accent-text"></tf-ico><div class="text-sm font-bold text-ink">{{ t('onb_langs') }}</div></div><p class="hb-help">{{ t('set_langs_h') }}</p><tf-lang-list :value="S.settings.langs" :empty="t('set_langs_none')" @set="TFsave({ langs: $event })" data-wizard-langs></tf-lang-list></div>
    <div class="hb-well p-4 space-y-3"><div class="hb-row"><label class="text-sm font-bold text-ink" for="onb-fb">{{ t('set_fallback') }}</label><select id="onb-fb" class="hb-field" :value="S.settings.fallback" @change="TFsave({ fallback: $event.target.value })"><option value="">{{ t('fb_none') }}</option><option value="ac3_640">AC-3 640 kb/s</option><option value="eac3_480">E-AC-3 480 kb/s</option><option value="ac3_448">AC-3 448 kb/s</option></select></div><p class="hb-help">{{ t('set_fallback_h') }}</p></div><p class="hb-help">{{ t('onb_later') }}</p></template>
  <template v-else><p class="text-sm text-soft">{{ t(S.desktop ? 'onb_folders_desk' : 'onb_folders_text') }}</p><tf-folders short></tf-folders>
    <p class="hb-help">{{ t('onb_check_text') }}</p></template>
  <div class="hb-modal-foot flex justify-between gap-2"><button type="button" class="hb-btn hb-btn-ghost" @click="finish(false)">{{ t('onb_skip') }}</button><button v-if="step < 3" type="button" class="hb-btn hb-btn-pri" @click="to(step + 1)" data-wizard-next>{{ t('next') }}<tf-ico n="chevron-right"></tf-ico></button><div v-else class="flex gap-2 flex-wrap justify-end"><button type="button" class="hb-btn hb-btn-sec" :disabled="!S.storage.folders.length || !S.tools.ready" @click="finish(true)" data-wizard-check><tf-ico n="refresh"></tf-ico>{{ t('check_btn') }}</button><button type="button" class="hb-btn hb-btn-pri" @click="finish(false)" data-wizard-done><tf-ico n="check"></tf-ico>{{ t('onb_start') }}</button></div></div>
</div></div>`,
    created() { this.TFsave = v => TF.save(v, true); },
  };
})();
