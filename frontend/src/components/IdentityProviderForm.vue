<script setup lang="ts">
    import { computed, reactive, ref, watch } from 'vue'

    import {
        LDAPProfile, ldapProfileLabels, ProviderProtocol,
        type CreateIdentityProvider, type IdentityProvider, type LDAPConfigPatch, type LDAPLoginAttribute,
        type UpdateIdentityProvider,
    } from '@/api/identityProviders'
    import LDAPCACertificateInput from '@/components/LDAPCACertificateInput.vue'

    const props = defineProps<{
        busy: boolean
        error: string
        mode?: 'settings' | 'config'
        provider?: IdentityProvider
        hasLinkedAccounts?: boolean
    }>()
    const emit = defineEmits<{
        create: [provider: CreateIdentityProvider, caFile?: File]
        updateSettings: [changes: UpdateIdentityProvider]
        replaceConfig: [config: IdentityProvider['config'], caFile?: File]
        patchConfig: [changes: LDAPConfigPatch, caFile?: File]
        cancel: []
    }>()

    const provider = props.provider
    const name = ref(provider?.name ?? '')
    const id = ref(provider?.id ?? '')
    const enabled = ref(provider?.enabled ?? true)
    const providerType = ref<LDAPProfile | ProviderProtocol.OIDC | ProviderProtocol.SAML>(
        provider?.protocol === ProviderProtocol.LDAP
            ? provider.config.profile ?? LDAPProfile.OPENLDAP
            : provider?.protocol ?? LDAPProfile.OPENLDAP,
    )
    const protocol = computed(() => {
        const value = providerType.value
        return value === ProviderProtocol.OIDC || value === ProviderProtocol.SAML ? value : ProviderProtocol.LDAP
    })
    const ldapProfile = computed(() => providerType.value === LDAPProfile.ACTIVE_DIRECTORY
        ? LDAPProfile.ACTIVE_DIRECTORY : LDAPProfile.OPENLDAP)
    const loginAttributes: Record<LDAPProfile, readonly [LDAPLoginAttribute, LDAPLoginAttribute]> = {
        [LDAPProfile.OPENLDAP]: ['mail', 'uid'],
        [LDAPProfile.ACTIVE_DIRECTORY]: ['userPrincipalName', 'sAMAccountName'],
    }
    const secret = ref('')
    const caFile = ref<File | null>(null)
    const useSystemTrust = ref(false)
    const initialLDAPConfig = {
        host: '', port: 636, base_dn: '', bind_dn: '', login_attribute: 'mail' as LDAPLoginAttribute, timeout: 3,
        ...(provider?.protocol === ProviderProtocol.LDAP ? provider.config : undefined),
    }
    const ldap = reactive({ ...initialLDAPConfig })
    const restrictedConfig = computed(() => props.mode === 'config' && props.hasLinkedAccounts === true)
    const ldapChanges = computed<LDAPConfigPatch>(() => {
        const changes: LDAPConfigPatch = {}
        if (ldap.bind_dn !== initialLDAPConfig.bind_dn) changes.bind_dn = ldap.bind_dn
        if (ldap.login_attribute !== initialLDAPConfig.login_attribute) changes.login_attribute = ldap.login_attribute
        if (ldap.timeout !== initialLDAPConfig.timeout) changes.timeout = ldap.timeout
        if (useSystemTrust.value) changes.ca_certificate_pem = null
        return changes
    })
    const canSave = computed(() => !restrictedConfig.value || caFile.value !== null || Object.keys(ldapChanges.value).length > 0)
    const oidc = reactive({
        issuer: '', client_id: '',
        ...(provider?.protocol === ProviderProtocol.OIDC ? provider.config : undefined),
    })
    const saml = reactive({
        entity_id: '', sso_url: '', signing_certificate: '',
        ...(provider?.protocol === ProviderProtocol.SAML ? provider.config : undefined),
    })

    const secretLabels = {
        [ProviderProtocol.LDAP]: 'Bind password',
        [ProviderProtocol.OIDC]: 'Client secret',
        [ProviderProtocol.SAML]: 'Secret (optional)',
    }
    watch(protocol, () => {
        secret.value = ''
        caFile.value = null
    })
    watch(ldapProfile, profile => { ldap.login_attribute = loginAttributes[profile][0] })
    watch(useSystemTrust, enabled => { if (enabled) caFile.value = null })

    function configuration() {
        switch (protocol.value) {
            case ProviderProtocol.LDAP:
                return {
                    protocol: ProviderProtocol.LDAP,
                    config: {
                        ...ldap, profile: ldapProfile.value,
                        ...(useSystemTrust.value ? { ca_certificate_pem: null } : {}),
                    },
                } as const
            case ProviderProtocol.OIDC:
                return { protocol: ProviderProtocol.OIDC, config: { ...oidc } } as const
            case ProviderProtocol.SAML:
                return { protocol: ProviderProtocol.SAML, config: { ...saml } } as const
        }
    }

    function submit() {
        if (props.mode === 'settings') {
            emit('updateSettings', { name: name.value, enabled: enabled.value, secret: secret.value || undefined })
            return
        }
        if (restrictedConfig.value) {
            if (canSave.value) emit('patchConfig', ldapChanges.value, caFile.value ?? undefined)
            return
        }
        const settings = configuration()
        if (props.mode === 'config') {
            emit('replaceConfig', settings.config, caFile.value ?? undefined)
            return
        }
        const metadata = { name: name.value, id: id.value, enabled: enabled.value }
        if (settings.protocol === ProviderProtocol.SAML) {
            emit('create', { ...metadata, ...settings, secret: secret.value || undefined })
        } else {
            emit('create', { ...metadata, ...settings, secret: secret.value }, caFile.value ?? undefined)
        }
    }
</script>

<template>
  <form class="auth-form provider-form" aria-labelledby="provider-panel-title" @submit.prevent="submit">
    <fieldset :disabled="busy">
      <label v-if="mode !== 'config'" class="form-field">
        Name
        <input v-model.trim="name" maxlength="100" required />
      </label>
      <div v-if="!mode" class="form-field">
        <label for="identity-provider-id">Provider ID</label>
        <input
          id="identity-provider-id"
          v-model.trim="id"
          autocomplete="off"
          autocapitalize="none"
          spellcheck="false"
          pattern="[a-z0-9][a-z0-9_\-]*"
          maxlength="64"
          aria-describedby="provider-id-help"
          required
        />
        <small id="provider-id-help">Start with a lowercase letter or digit. Use lowercase letters, digits, hyphens, or underscores.</small>
      </div>
      <label v-if="!mode || (mode === 'config' && protocol === ProviderProtocol.LDAP && !restrictedConfig)" class="form-field">
        {{ mode === 'config' ? 'LDAP profile' : 'Provider type' }}
        <select v-model="providerType">
          <option v-for="(label, profile) in ldapProfileLabels" :key="profile" :value="profile">{{ label }}</option>
          <option v-if="!mode" :value="ProviderProtocol.OIDC">OIDC</option>
          <option v-if="!mode" :value="ProviderProtocol.SAML">SAML</option>
        </select>
      </label>

      <template v-if="mode !== 'settings' && protocol === ProviderProtocol.LDAP">
        <template v-if="!restrictedConfig">
          <div class="field-pair">
            <label class="form-field">
              Host
              <input v-model.trim="ldap.host" maxlength="253" required />
            </label>
            <label class="form-field">
              Port
              <input v-model.number="ldap.port" type="number" min="1" max="65535" required />
            </label>
          </div>
          <label class="form-field">
            Base DN
            <input v-model.trim="ldap.base_dn" maxlength="512" required />
          </label>
        </template>
        <label class="form-field">
          Bind DN
          <input v-model.trim="ldap.bind_dn" maxlength="512" required />
        </label>
        <div class="field-pair">
          <label class="form-field">
            Login attribute
            <select v-model="ldap.login_attribute">
              <option v-for="attribute in loginAttributes[ldapProfile]" :key="attribute" :value="attribute">
                {{ attribute }}
              </option>
            </select>
          </label>
          <label class="form-field">
            Timeout (seconds)
            <input v-model.number="ldap.timeout" type="number" min="1" max="15" required />
          </label>
        </div>
        <label v-if="mode === 'config' && ldap.ca_certificate_pem" class="enabled-field">
          <input v-model="useSystemTrust" type="checkbox" />
          Use system trust store
        </label>
        <LDAPCACertificateInput
          v-if="!useSystemTrust"
          v-model="caFile"
          :has-current-certificate="Boolean(ldap.ca_certificate_pem)"
        />
      </template>

      <template v-else-if="mode !== 'settings' && protocol === ProviderProtocol.OIDC">
        <label class="form-field">
          Issuer URL
          <input v-model.trim="oidc.issuer" type="url" maxlength="512" required />
        </label>
        <label class="form-field">
          Client ID
          <input v-model.trim="oidc.client_id" maxlength="255" required />
        </label>
      </template>

      <template v-else-if="mode !== 'settings'">
        <label class="form-field">
          Entity ID
          <input v-model.trim="saml.entity_id" maxlength="1024" required />
        </label>
        <label class="form-field">
          SSO URL
          <input v-model.trim="saml.sso_url" type="url" maxlength="2048" required />
        </label>
        <label class="form-field">
          Signing certificate
          <textarea v-model.trim="saml.signing_certificate" rows="4" maxlength="16384" required />
        </label>
      </template>

      <label v-if="mode !== 'config'" class="form-field">
        {{ secretLabels[protocol] }}
        <input
          :key="protocol"
          v-model="secret"
          type="password"
          autocomplete="new-password"
          maxlength="4096"
          :required="!mode && protocol !== ProviderProtocol.SAML"
        />
        <small v-if="mode === 'settings'">Leave blank to keep the current secret.</small>
      </label>
      <label v-if="mode !== 'config'" class="enabled-field">
        <input v-model="enabled" type="checkbox" />
        Enabled
      </label>
    </fieldset>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <button type="submit" :disabled="busy || !canSave">{{ busy ? 'Saving…' : mode ? 'Save changes' : 'Create provider' }}</button>
    <button class="provider-button" type="button" :disabled="busy" @click="emit('cancel')">Cancel</button>
  </form>
</template>

<style scoped>
.provider-form {
  max-width: none;
  padding: 0;
  color: inherit;
  background: transparent;
  border: 0;
}

.provider-form fieldset {
  display: grid;
  gap: 0.9rem;
  min-width: 0;
  padding: 0;
  border: 0;
}

.provider-form .form-field,
.provider-form .form-field label {
  font-size: 0.875rem;
  font-weight: 500;
  color: inherit;
}

.form-field small {
  color: var(--color-text);
  font-weight: normal;
}

.provider-form :is(.form-field input, select, textarea) {
  width: 100%;
  min-width: 0;
  padding: 0.65rem 0.75rem;
  color: var(--color-heading);
  background: var(--color-background);
  border: 1px solid var(--color-border-hover);
  border-radius: 7px;
  font: inherit;
}

.provider-form :is(.form-field input, select, textarea):focus-visible {
  outline: 2px solid currentColor;
  outline-offset: 2px;
}

.form-field textarea {
  resize: vertical;
  font-family: monospace;
}

.field-pair {
  display: grid;
  grid-template-columns: minmax(0, 1.6fr) minmax(0, 1fr);
  gap: 0.75rem;
}

.enabled-field {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  width: fit-content;
  padding-block: 0.25rem;
}

.form-error {
  color: light-dark(#b91c1c, #fca5a5);
}
</style>
