<script setup lang="ts">
    import { computed, reactive, ref, watch } from 'vue'

    import { LDAPProfile, ldapProfileLabels, ProviderProtocol, type CreateIdentityProvider, type LDAPLoginAttribute } from '@/api/identityProviders'
    import LDAPCACertificateInput from '@/components/LDAPCACertificateInput.vue'

    defineProps<{ busy: boolean; error: string }>()
    const emit = defineEmits<{ create: [provider: CreateIdentityProvider, caFile?: File]; cancel: [] }>()

    const name = ref('')
    const id = ref('')
    const enabled = ref(true)
    const providerType = ref<LDAPProfile | ProviderProtocol.OIDC | ProviderProtocol.SAML>(LDAPProfile.OPENLDAP)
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
    const ldap = reactive({
        host: '', port: 636, base_dn: '', bind_dn: '', login_attribute: 'mail' as LDAPLoginAttribute, timeout: 3,
    })
    const oidc = reactive({ issuer: '', client_id: '' })
    const saml = reactive({ entity_id: '', sso_url: '', signing_certificate: '' })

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

    function submit() {
        const metadata = { name: name.value, id: id.value, enabled: enabled.value }
        switch (protocol.value) {
            case ProviderProtocol.LDAP:
                emit('create', {
                    ...metadata, protocol: protocol.value, config: { ...ldap, profile: ldapProfile.value }, secret: secret.value,
                }, caFile.value ?? undefined)
                break
            case ProviderProtocol.OIDC:
                emit('create', { ...metadata, protocol: protocol.value, config: { ...oidc }, secret: secret.value })
                break
            case ProviderProtocol.SAML:
                emit('create', {
                    ...metadata, protocol: protocol.value, config: { ...saml }, secret: secret.value || undefined,
                })
                break
        }
    }
</script>

<template>
  <form class="auth-form provider-form" aria-labelledby="provider-panel-title" @submit.prevent="submit">
    <fieldset :disabled="busy">
      <label class="form-field">
        Name
        <input v-model.trim="name" maxlength="100" required />
      </label>
      <div class="form-field">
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
      <label class="form-field">
        Provider type
        <select v-model="providerType">
          <option v-for="(label, profile) in ldapProfileLabels" :key="profile" :value="profile">{{ label }}</option>
          <option :value="ProviderProtocol.OIDC">OIDC</option>
          <option :value="ProviderProtocol.SAML">SAML</option>
        </select>
      </label>

      <template v-if="protocol === ProviderProtocol.LDAP">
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
        <LDAPCACertificateInput v-model="caFile" />
      </template>

      <template v-else-if="protocol === ProviderProtocol.OIDC">
        <label class="form-field">
          Issuer URL
          <input v-model.trim="oidc.issuer" type="url" maxlength="512" required />
        </label>
        <label class="form-field">
          Client ID
          <input v-model.trim="oidc.client_id" maxlength="255" required />
        </label>
      </template>

      <template v-else>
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

      <label class="form-field">
        {{ secretLabels[protocol] }}
        <input
          :key="protocol"
          v-model="secret"
          type="password"
          autocomplete="new-password"
          maxlength="4096"
          :required="protocol !== ProviderProtocol.SAML"
        />
      </label>
      <label class="enabled-field">
        <input v-model="enabled" type="checkbox" />
        Enabled
      </label>
    </fieldset>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <button type="submit" :disabled="busy">{{ busy ? 'Creating…' : 'Create provider' }}</button>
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
