// Settings → Security: sign-in, devices, passkeys, network – the same options, texts and behaviour as in HB Cluster. And what belongs to TrackForge so far:
// names the pages answer under without a password, and keys for programs.
(() => {
  const { t, api, toast, S } = TF;
  const list = x => String(x || '').split(/[\s,;]+/).map(y => y.trim()).filter(Boolean);
  const b2a = s => { s = String(s || '').replace(/-/g, '+').replace(/_/g, '/'); while (s.length % 4) s += '='; return Uint8Array.from(atob(s), c => c.charCodeAt(0)).buffer; };
  const a2b = buf => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  const message = d => ({ password_too_short: t('toast_sec_pw_short'), bad_password: t('toast_sec_bad_pw'), too_many_attempts: t('toast_sec_wait', d.retry_after || 60) }[d.detail] || t('toast_failed'));

  // used by the wizard too
  TF.signinOn = async f => {
    if ((f.new1 || '').length < 8) { toast(t('toast_sec_pw_short'), 'warn'); return false; }
    if (f.new1 !== f.new2) { toast(t('toast_sec_pw_mismatch'), 'warn'); return false; }
    const r = await api('/api/v2/security/enable', { password: f.new1, remember: f.remember !== false });
    if (!r.ok) { toast(message(r.data), 'error'); return false; }
    S.security = r.data.security; S.session = true; f.new1 = f.new2 = '';
    toast(t('toast_sec_enabled'));
    return true;
  };
  const uaLabel = ua => {
    const s = String(ua || ''), os = /Android/i.test(s) ? 'Android' : /iPhone/i.test(s) ? 'iPhone' : /iPad/i.test(s) ? 'iPad' : /Windows/i.test(s) ? 'Windows' : /Mac OS X|Macintosh/i.test(s) ? 'macOS' : /CrOS/i.test(s) ? 'ChromeOS' : /Linux/i.test(s) ? 'Linux' : '';
    const br = /Edg\//.test(s) ? 'Edge' : /OPR\//.test(s) ? 'Opera' : /Firefox\//.test(s) ? 'Firefox' : /SamsungBrowser/.test(s) ? 'Samsung Internet' : /Chrome\//.test(s) ? 'Chrome' : /Safari\//.test(s) ? 'Safari' : '';
    return [br, os].filter(Boolean).join(' · ') || t('sec_device_unknown');
  };

  // one line of text to be taken away
  TF.parts['tf-copy'] = {
    props: { text: String },
    data: () => ({ done: false }),
    methods: { async put() { await TF.copy(this.text); this.done = true; setTimeout(() => { this.done = false; }, 1500); } },
    template: `<div class="flex items-start gap-2"><code class="hb-well flex-1 min-w-0 px-3 py-2 text-xs font-mono text-ink break-all select-all">{{ text }}</code><tf-sq :icon="done ? 'check' : 'copy'" :label="t(done ? 'toast_copied' : 'copy')" @click="put"></tf-sq></div>`,
  };

  // names the pages may be opened under while nobody is asked for a password
  TF.parts['tf-names'] = {
    data: () => ({ name: '' }),
    computed: { n() { return (this.S.security || {}).names || { allowed: [], fixed: [], waiting: [] }; } },
    methods: {
      async act(action, name) {
        const r = await api('/api/v2/security/names', { action, name });
        if (!r.ok) return toast(t(r.data.detail === 'bad_name' ? 'err_bad_name' : 'toast_failed'), 'warn');
        this.S.security = r.data.security;
        if (action === 'allow') { this.name = ''; toast(t('toast_saved')); }
      },
    },
    template: `
<div class="space-y-2.5 border-t border-line pt-4" data-sec-names><div><div class="flex items-center"><div class="hb-title">{{ t('sec_names_title') }}</div><tf-q k="sec_names_desc"></tf-q></div><tf-help k="sec_names_desc"></tf-help></div>
  <p v-if="n.any" class="text-xs text-warn-text">{{ t('sec_names_any') }}</p>
  <template v-else><div v-if="n.waiting.length" class="hb-well !border-warn p-3.5 space-y-3"><p class="text-xs text-warn-text">{{ t('sec_names_wait') }}</p>
      <div v-for="w in n.waiting" :key="w.name" class="flex items-center gap-2 flex-wrap" :data-name-wait="w.name"><div class="flex-1 min-w-[12rem]"><div class="text-sm font-bold text-ink font-mono break-all">{{ w.name }}</div><div class="text-[11px] text-mute">{{ t('sec_name_asked', when(w.at), w.ip) }}</div></div>
        <button type="button" class="hb-btn hb-btn-s hb-btn-pri" @click="act('allow', w.name)">{{ t('sec_name_allow') }}</button><button type="button" class="hb-btn hb-btn-s hb-btn-sec" @click="act('dismiss', w.name)">{{ t('sec_name_dismiss') }}</button></div></div>
    <div class="flex flex-wrap items-center gap-2"><span v-if="!n.allowed.length && !n.fixed.length" class="text-xs text-mute">{{ t('sec_names_none') }}</span><span v-for="x in n.fixed" :key="'f' + x" class="hb-chip !h-8 !px-2.5 !text-xs font-mono">{{ x }}</span>
      <span v-for="x in n.allowed" :key="x" class="hb-chip hb-chip-accent !h-8 !px-2.5 !text-xs gap-1.5 font-mono">{{ x }}<button type="button" class="cursor-pointer px-1 py-1" @click="act('drop', x)" :aria-label="t('sec_name_drop', x)"><tf-ico n="x" c="w-3.5 h-3.5"></tf-ico></button></span>
      <form class="flex gap-2" @submit.prevent="name && act('allow', name)"><input type="text" v-model.trim="name" class="hb-field w-52" placeholder="trackforge.example.org" spellcheck="false" autocapitalize="off" :aria-label="t('sec_name_add')"><button type="submit" class="hb-btn hb-btn-sec" :disabled="!name">{{ t('sec_name_add') }}</button></form></div></template></div>`,
  };

  // keys for programs: a key is seen once, when it is made
  TF.parts['tf-keys'] = {
    data: () => ({ keys: [], name: '', level: 'look', fresh: '', how: false, busy: false }),
    computed: {
      guide() { return `https://github.com/maseklab/trackforge/blob/${/-dev/.test(S.version) ? 'dev' : 'main'}/docs/${S.lang === 'cs' ? 'cs/' : ''}agent.md`; },       // of this version
      bearer() { return 'Authorization: Bearer ' + (this.fresh || t('sec_key_here')); },
      ways() {
        const at = location.origin;
        return [['code', [`claude mcp add --transport http trackforge ${at}/mcp --header "${this.bearer}"`]], ['mcp', [`${at}/mcp`, this.bearer]], ['http', [`curl -H "${this.bearer}" ${at}/api/ext/v1/status`]]];
      },
    },
    mounted() { this.load(); },
    methods: {
      async load() { const r = await api('/api/v2/security/keys'); if (r.ok) this.keys = r.data.keys; },
      async add() {
        this.busy = true;
        const r = await api('/api/v2/security/keys', { name: this.name, level: this.level });
        this.busy = false;
        if (!r.ok) return TF.fail(r);
        Object.assign(this, { keys: r.data.keys, fresh: r.data.secret, name: '', level: 'look' });
      },
      async drop(x) {
        if (!TF.confirmed('key' + x.id)) return;
        const r = await api('/api/v2/security/keys/' + encodeURIComponent(x.id), undefined, 'DELETE');
        if (r.ok) { this.keys = r.data.keys; if (this.fresh.startsWith(x.begins)) this.fresh = ''; toast(t('toast_key_gone')); } else this.load();
      },
    },
    template: `
<div class="hb-card hb-grp" data-sec-keys><div><div class="hb-grp-h"><tf-ico n="key"></tf-ico>{{ t('sec_keys_title') }}<span class="hb-tag">ALFA</span><tf-q k="sec_keys_desc"></tf-q></div><tf-help k="sec_keys_desc"></tf-help></div>
  <p v-if="!(S.security || {}).enabled" class="hb-help">{{ t('sec_keys_open') }}</p>
  <div class="hb-well divide-y divide-line"><div v-for="x in keys" :key="x.id" class="px-3 py-2.5 flex items-center justify-between gap-3 flex-wrap" :data-key="x.name"><div class="min-w-0"><div class="text-xs font-bold text-ink flex gap-2 flex-wrap items-center">{{ x.name }}<span class="hb-chip" :class="x.level === 'replace' ? 'hb-chip-warn' : 'hb-chip-accent'">{{ t('sec_key_' + x.level) }}</span></div><div class="text-[11px] text-mute"><span class="font-mono">{{ x.begins }}…</span> · {{ x.used ? t('sec_key_used', when(x.used), x.ip) : t('sec_key_unused') }}</div></div>
      <button type="button" class="hb-btn hb-btn-s hb-btn-danger" :class="S.arm === 'key' + x.id ? 'is-armed hb-pulse' : ''" @click="drop(x)">{{ t(S.arm === 'key' + x.id ? 'sec_key_confirm' : 'sec_key_drop') }}</button></div><div v-if="!keys.length" class="p-3 text-xs text-mute">{{ t('sec_keys_none') }}</div></div>
  <div v-if="fresh" class="hb-well !border-ok p-3.5 space-y-2.5" data-key-new><p class="text-xs font-bold text-ok-text">{{ t('sec_key_once') }}</p><tf-copy :text="fresh"></tf-copy></div>
  <form class="flex flex-wrap items-end gap-2" @submit.prevent="add"><label class="text-xs text-mute font-semibold space-y-1 w-full sm:w-52"><span>{{ t('sec_key_name_lbl') }}</span><input type="text" v-model.trim="name" maxlength="40" class="hb-field w-full" placeholder="Claude"></label>
    <label class="text-xs text-mute font-semibold space-y-1 w-full sm:w-auto"><span>{{ t('sec_key_level_lbl') }}</span><select v-model="level" class="hb-field w-full"><option v-for="x in ['look', 'work', 'replace']" :key="x" :value="x">{{ t('sec_key_' + x) }}</option></select></label>
    <button type="submit" class="hb-btn hb-btn-pri" :disabled="busy"><tf-ico n="key"></tf-ico>{{ t('sec_key_new') }}</button></form>
  <div v-if="keys.length" class="border-t border-line pt-4 space-y-3.5"><button type="button" class="hb-title flex items-center gap-2 cursor-pointer" :aria-expanded="how || !!fresh" @click="how = !(how || fresh)" data-key-how>{{ t('sec_key_how') }}<tf-ico :n="how || fresh ? 'chevron-up' : 'chevron-down'"></tf-ico></button>
    <template v-if="how || fresh"><div class="space-y-1.5"><div class="text-xs font-bold text-soft">{{ t('sec_key_ext') }}</div><p class="hb-help">{{ t('sec_key_ext_d') }}</p><a href="/api/v2/security/keys/extension" download class="hb-btn hb-btn-sec w-fit"><tf-ico n="download"></tf-ico>{{ t('sec_key_ext_btn') }}</a></div>
      <div v-for="w in ways" :key="w[0]" class="space-y-1.5"><div class="text-xs font-bold text-soft">{{ t('sec_key_' + w[0]) }}</div><tf-copy v-for="x in w[1]" :key="x" :text="x"></tf-copy></div>
      <a :href="guide" target="_blank" rel="noopener" class="text-xs text-accent-text hover:underline">{{ t('sec_key_docs') }}</a></template></div>
</div>`,
  };

  TF.parts['tf-security'] = {
    data: () => ({ f: { new1: '', new2: '', cur: '', off: '', remember: true, others: true }, busy: false, devices: [], pk: { usable: false, lib: true, rp_id: '', items: [] }, net: {}, base: '', openNet: false }),
    computed: {
      i() { return this.S.security || {}; },
      dirty() { return JSON.stringify(this.norm(this.net)) !== this.base; },
      showNet() { return this.S.settings.advanced || this.S.advPeek || this.dirty; },
    },
    mounted() { this.reset(); if (this.i.enabled) this.load(); },
    methods: {
      uaLabel,
      norm(n) { return [!!n.home_bypass, list(n.networks), !!n.behind_proxy, list(n.proxies), !!n.trust_cf_header, !!n.public_stats]; },
      reset() {
        const i = this.i;
        this.net = { home_bypass: i.home_bypass, networks: (i.home_networks || []).join('\n'), behind_proxy: i.behind_proxy, proxies: (i.trusted_proxies || []).join('\n'), trust_cf_header: i.trust_cf_header, public_stats: i.public_stats !== false };
        this.base = JSON.stringify(this.norm(this.net));
      },
      async load() {
        const [d, p] = await Promise.all([api('/api/v2/security/devices'), api('/api/v2/security/passkeys')]);
        if (d.ok) this.devices = d.data.devices;
        if (p.ok) this.pk = p.data;
      },
      async on() { this.busy = true; if (await TF.signinOn(this.f)) this.load(); this.busy = false; },
      async off() {
        if (!this.f.off) return toast(t('toast_sec_bad_pw'), 'warn');
        if (!TF.confirmed('sec_off')) return;
        this.busy = true;
        const r = await api('/api/v2/security/disable', { password: this.f.off });
        this.busy = false;
        if (!r.ok) return toast(message(r.data), 'error');
        this.S.security = r.data.security; this.S.session = false; this.f.off = ''; this.devices = [];
        toast(t('toast_sec_disabled'));
      },
      async change() {
        if ((this.f.new1 || '').length < 8) return toast(t('toast_sec_pw_short'), 'warn');
        if (this.f.new1 !== this.f.new2) return toast(t('toast_sec_pw_mismatch'), 'warn');
        this.busy = true;
        const r = await api('/api/v2/security/password', { current: this.f.cur, new: this.f.new1, logout_others: this.f.others });
        this.busy = false;
        if (!r.ok) return toast(message(r.data), 'error');
        this.f.cur = this.f.new1 = this.f.new2 = ''; toast(t('toast_sec_pw_changed')); this.load();
      },
      async drop(id) { if (TF.confirmed('dev' + id)) { await api('/api/v2/security/devices/' + encodeURIComponent(id), undefined, 'DELETE'); toast(t('toast_sec_device_removed')); this.load(); } },
      async dropOthers() { if (TF.confirmed('others')) { await api('/api/v2/security/devices/logout_others', {}); toast(t('toast_sec_device_removed')); this.load(); } },
      async logout() { await api('/api/auth/logout', {}); location.href = '/login'; },
      async addKey() {
        if (!window.PublicKeyCredential || !window.isSecureContext) return toast(t('sec_pk_need_https'), 'warn');
        this.busy = true;
        try {
          const r = await api('/api/v2/security/passkeys/register/options', {}), pk = r.data.options;
          if (!r.ok || !pk) throw new Error('options');
          pk.challenge = b2a(pk.challenge); pk.user.id = b2a(pk.user.id); (pk.excludeCredentials || []).forEach(c => { c.id = b2a(c.id); });
          const c = await navigator.credentials.create({ publicKey: pk });
          const v = await api('/api/v2/security/passkeys/register/verify', { challenge_id: r.data.challenge_id, name: uaLabel(navigator.userAgent), credential: { id: c.id, rawId: a2b(c.rawId), type: c.type, clientExtensionResults: {},
            response: { clientDataJSON: a2b(c.response.clientDataJSON), attestationObject: a2b(c.response.attestationObject), transports: c.response.getTransports ? c.response.getTransports() : [] } } });
          if (!v.ok) throw new Error('verify');
          toast(t('toast_sec_pk_added')); this.load();
        } catch (e) { toast(t(e && e.name === 'InvalidStateError' ? 'toast_sec_pk_exists' : 'toast_sec_pk_failed'), 'warn'); } finally { this.busy = false; }
      },
      async dropKey(p) { if (TF.confirmed('pk' + p.id)) { await api('/api/v2/security/passkeys/' + encodeURIComponent(p.id), undefined, 'DELETE'); toast(t('toast_sec_pk_removed')); this.load(); } },
      proxyOn(on) { this.net.behind_proxy = on; if (on && !list(this.net.proxies).length && this.i.proxy_hint) this.net.proxies = this.i.peer_ip; },
      useProxy() { this.net.behind_proxy = true; const l = list(this.net.proxies); if (!l.includes(this.i.peer_ip)) l.push(this.i.peer_ip); this.net.proxies = l.join('\n'); },
      async saveNet() {
        const n = this.net, body = this.i.addresses_masked ? { public_stats: !!n.public_stats } : { home_bypass: !!n.home_bypass, home_networks: list(n.networks), behind_proxy: !!n.behind_proxy, trusted_proxies: list(n.proxies), trust_cf_header: !!n.trust_cf_header, public_stats: !!n.public_stats };
        const r = await api('/api/v2/security/network', body);
        if (!r.ok) return toast(message(r.data), 'error');
        this.S.security = r.data.security; this.reset(); toast(t('toast_saved'));
      },
    },
    template: `
<div class="space-y-4">
  <div class="hb-card hb-grp" data-sec-signin><div><div class="hb-grp-h"><tf-ico n="key"></tf-ico>{{ t('sec_card_signin') }}<span class="hb-chip" :class="i.enabled ? 'hb-chip-ok' : ''">{{ t(i.enabled ? 'sec_ov_on' : 'sec_ov_off') }}</span><tf-q k="sec_scope_note"></tf-q></div><tf-help k="sec_scope_note"></tf-help></div>
    <form v-if="!i.enabled" class="space-y-3" autocomplete="on" @submit.prevent="on"><input type="text" name="username" autocomplete="username" value="admin" class="hidden" tabindex="-1" aria-hidden="true">
      <div class="grid sm:grid-cols-2 gap-3"><label class="text-xs text-mute font-semibold space-y-1"><span>{{ t('sec_pw_new_lbl') }}</span><input type="password" name="new-password" autocomplete="new-password" v-model="f.new1" class="hb-field w-full"></label><label class="text-xs text-mute font-semibold space-y-1"><span>{{ t('sec_pw_repeat_lbl') }}</span><input type="password" name="new-password-repeat" autocomplete="new-password" v-model="f.new2" class="hb-field w-full"></label></div>
      <label class="flex items-center gap-2 text-xs text-soft w-fit cursor-pointer"><input type="checkbox" class="hb-check" v-model="f.remember">{{ t('sec_remember_lbl') }}</label><button type="submit" class="hb-btn hb-btn-pri" :disabled="busy"><tf-ico n="shield"></tf-ico>{{ t('sec_enable_btn') }}</button></form>
    <template v-else>
      <div class="space-y-2.5"><div class="flex items-center justify-between gap-2 flex-wrap"><div class="hb-title">{{ t('sec_devices_title') }}</div><div class="flex gap-2"><button v-if="devices.length > 1" type="button" class="hb-btn" :class="S.arm === 'others' ? 'hb-btn-danger is-armed hb-pulse' : 'hb-btn-sec'" @click="dropOthers">{{ t(S.arm === 'others' ? 'sec_confirm_logout_others' : 'sec_logout_others_btn') }}</button><button v-if="S.session" type="button" class="hb-btn hb-btn-sec" @click="logout"><tf-ico n="logout"></tf-ico>{{ t('sec_logout_btn') }}</button></div></div>
        <div class="hb-well divide-y divide-line"><div v-for="d in devices" :key="d.id" class="px-3 py-2.5 flex items-center justify-between gap-3 flex-wrap"><div><div class="text-xs font-bold text-ink flex gap-2 flex-wrap items-center">{{ uaLabel(d.ua) }}<span v-if="d.current" class="hb-chip hb-chip-accent">{{ t('sec_device_current') }}</span><span class="hb-chip">{{ t(d.remember ? 'sec_device_remembered' : 'sec_device_session') }}</span></div><div class="text-[11px] text-mute font-mono">{{ d.ip }} · {{ t('sec_device_last') }} {{ when(d.last_seen) }}</div></div>
          <button v-if="!d.current" type="button" class="hb-btn hb-btn-s hb-btn-danger" :class="S.arm === 'dev' + d.id ? 'is-armed hb-pulse' : ''" @click="drop(d.id)">{{ t(S.arm === 'dev' + d.id ? 'sec_confirm_device' : 'sec_device_remove') }}</button></div><div v-if="!devices.length" class="p-3 text-xs text-mute">{{ t('sec_devices_none') }}</div></div></div>
      <div class="space-y-2.5 border-t border-line pt-4"><div class="flex items-center justify-between gap-2 flex-wrap"><div class="hb-title">{{ t('sec_pk_title') }}</div><button v-if="pk.usable" type="button" class="hb-btn hb-btn-pri" :disabled="busy" @click="addKey">{{ t('sec_pk_add_btn') }}</button></div><p class="hb-help">{{ pk.usable ? t('sec_pk_desc', pk.rp_id) : t(pk.lib ? 'sec_pk_need_https' : 'sec_pk_no_lib') }}</p>
        <div v-if="pk.items.length" class="hb-well divide-y divide-line"><div v-for="p in pk.items" :key="p.id" class="px-3 py-2.5 flex items-center justify-between gap-3"><div><div class="text-xs font-bold text-ink">{{ p.name }}</div><div class="text-[11px] text-mute font-mono">{{ t('sec_pk_created') }} {{ when(p.created) }}</div></div><button type="button" class="hb-btn hb-btn-s hb-btn-danger" :class="S.arm === 'pk' + p.id ? 'is-armed hb-pulse' : ''" @click="dropKey(p)">{{ t(S.arm === 'pk' + p.id ? 'sec_confirm_device' : 'sec_pk_remove') }}</button></div></div></div>
      <form class="space-y-3 border-t border-line pt-4" autocomplete="on" @submit.prevent="change"><div class="hb-title">{{ t('sec_change_title') }}</div><input type="text" name="username" autocomplete="username" value="admin" class="hidden" tabindex="-1" aria-hidden="true">
        <div class="grid sm:grid-cols-3 gap-3"><label class="text-xs text-mute font-semibold space-y-1"><span>{{ t('sec_pw_current_lbl') }}</span><input type="password" autocomplete="current-password" v-model="f.cur" class="hb-field w-full"></label><label class="text-xs text-mute font-semibold space-y-1"><span>{{ t('sec_pw_new_lbl') }}</span><input type="password" autocomplete="new-password" v-model="f.new1" class="hb-field w-full"></label><label class="text-xs text-mute font-semibold space-y-1"><span>{{ t('sec_pw_repeat_lbl') }}</span><input type="password" autocomplete="new-password" v-model="f.new2" class="hb-field w-full"></label></div>
        <label class="flex items-center gap-2 text-xs text-soft w-fit cursor-pointer"><input type="checkbox" class="hb-check" v-model="f.others">{{ t('sec_logout_others_lbl') }}</label><button type="submit" class="hb-btn hb-btn-sec" :disabled="busy"><tf-ico n="key"></tf-ico>{{ t('sec_change_btn') }}</button></form>
      <form class="space-y-2.5 border-t border-line pt-4" @submit.prevent="off"><div class="hb-title !text-bad-text">{{ t('sec_disable_title') }}</div><p class="hb-help">{{ t('sec_disable_desc') }}</p><div class="flex flex-wrap gap-2"><input type="password" autocomplete="current-password" v-model="f.off" class="hb-field w-full sm:w-64" :placeholder="t('sec_pw_current_lbl')" :aria-label="t('sec_pw_current_lbl')"><button type="submit" class="hb-btn hb-btn-danger" :class="S.arm === 'sec_off' ? 'is-armed hb-pulse' : ''" :disabled="busy">{{ t(S.arm === 'sec_off' ? 'sec_confirm_disable' : 'sec_disable_btn') }}</button></div></form>
    </template>
    <p class="hb-help">{{ t('sec_reset_hint') }}</p><tf-names v-if="!i.enabled || i.home_bypass"></tf-names></div>

  <tf-keys></tf-keys>

  <div v-if="showNet" class="hb-card hb-grp hb-adv" data-adv="secnet"><button type="button" class="hb-grp-h w-full cursor-pointer" :aria-expanded="openNet || dirty" @click="openNet = !openNet"><tf-ico n="server"></tf-ico><span class="flex-1 text-left">{{ t('sec_card_network') }}<span v-if="dirty" class="text-warn-text"> · {{ t('sec_net_unsaved') }}</span></span><tf-ico :n="openNet || dirty ? 'chevron-up' : 'chevron-down'"></tf-ico></button>
    <template v-if="openNet || dirty">
      <div v-if="i.addresses_masked" class="hb-well !border-warn p-3.5 space-y-1.5"><div class="text-sm font-bold text-warn-text">{{ t('sec_masked_title') }}</div><p class="text-xs text-soft leading-relaxed">{{ t('sec_masked_desc', i.peer_ip) }}</p><code class="hb-tag">network_mode: host</code></div>
      <tf-sw :on="!!net.home_bypass" :label="t('sec_home_title')" k="sec_home_desc" :disabled="i.addresses_masked" @set="net.home_bypass = $event"></tf-sw>
      <label v-if="net.home_bypass && !i.addresses_masked" class="block sm:ml-14 text-xs text-mute font-semibold space-y-1"><span>{{ t('sec_home_networks_lbl') }}</span><textarea rows="3" v-model="net.networks" spellcheck="false" class="hb-field w-full font-mono"></textarea></label>
      <tf-sw :on="!!net.behind_proxy" :label="t('sec_proxy_lbl')" k="sec_proxy_desc" :disabled="i.addresses_masked" @set="proxyOn"></tf-sw>
      <div v-if="net.behind_proxy && !i.addresses_masked" class="sm:ml-14 space-y-3"><label class="block text-xs text-mute font-semibold space-y-1"><span>{{ t('sec_proxies_lbl') }}</span><textarea rows="2" v-model="net.proxies" spellcheck="false" class="hb-field w-full font-mono" :placeholder="t('sec_proxies_placeholder')"></textarea></label><tf-sw :on="!!net.trust_cf_header" :label="t('sec_cf_lbl')" k="sec_cf_desc" @set="net.trust_cf_header = $event"></tf-sw></div>
      <div v-if="i.proxy_hint && !(net.behind_proxy && (net.proxies || '').includes(i.peer_ip))" class="hb-well !border-warn p-3 text-xs text-warn-text flex items-center gap-3 flex-wrap"><span class="flex-1 min-w-[14rem]">{{ t('sec_proxy_hint', i.peer_ip) }}</span><button type="button" class="hb-btn hb-btn-warn" @click="useProxy">{{ t('sec_proxy_use_btn', i.peer_ip) }}</button></div>
      <tf-sw :on="!!net.public_stats" :label="t('sec_pubstats_lbl')" k="sec_pubstats_desc" @set="net.public_stats = $event"></tf-sw>
      <div class="text-[11px] text-mute font-mono">{{ t('sec_your_ip', i.client_ip || '?') }}<span v-if="i.home_bypass && i.enabled" :class="i.is_home_now ? 'text-ok-text' : 'text-warn-text'"> · {{ t(i.is_home_now ? 'sec_home_now_yes' : 'sec_home_now_no') }}</span></div>
      <div v-if="dirty" class="flex gap-2 justify-end"><button type="button" class="hb-btn hb-btn-sec" @click="reset">{{ t('discard') }}</button><button type="button" class="hb-btn hb-btn-pri" @click="saveNet">{{ t('save') }}</button></div>
    </template></div>
</div>`,
  };
})();
