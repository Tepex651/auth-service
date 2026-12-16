<script setup lang="ts">
    import { nextTick, onMounted, onUnmounted, ref } from 'vue'
    import { useRoute, useRouter } from 'vue-router'

    import { ApiError } from '@/api/auth'
    import {
        createIdentityProvider,
        deleteIdentityProvider,
        getIdentityProvider,
        LDAPProfile,
        ldapProfileLabels,
        listIdentityProviders,
        patchLDAPConfig,
        ProviderProtocol,
        replaceIdentityProviderConfig,
        updateIdentityProvider,
        type CreateIdentityProvider,
        type IdentityProvider,
        type LDAPConfigPatch,
        type UpdateIdentityProvider,
    } from '@/api/identityProviders'
    import AuthLayout from '@/components/AuthLayout.vue'
    import IdentityProviderForm from '@/components/IdentityProviderForm.vue'

    const props = defineProps<{ sessionError?: string }>()
    const route = useRoute()
    const router = useRouter()

    const pageSize = 20
    const providers = ref<IdentityProvider[]>([])
    const total = ref(0)
    const offset = ref(0)
    const listLoading = ref(true)
    const listError = ref('')
    const notice = ref('')

    const panel = ref<'details' | 'create' | 'settings' | 'config' | null>(null)
    const panelTitle = ref<HTMLHeadingElement | null>(null)
    const newProviderButton = ref<HTMLButtonElement | null>(null)
    const deleteButton = ref<HTMLButtonElement | null>(null)
    const cancelDeleteButton = ref<HTMLButtonElement | null>(null)
    const selectedId = ref('')
    const selected = ref<IdentityProvider | null>(null)
    const hasLinkedAccounts = ref(false)
    const detailLoading = ref(false)
    const panelError = ref('')
    const saving = ref(false)
    const confirmDelete = ref(false)

    let listRequest: AbortController | undefined
    let detailRequest: AbortController | undefined
    let sessionRecovery: Promise<boolean> | undefined
    let panelTrigger: HTMLElement | null = null
    let mounted = false

    const configLabels: Record<string, string> = {
        host: 'Host', port: 'Port', base_dn: 'Base DN', bind_dn: 'Bind DN',
        login_attribute: 'Login attribute', timeout: 'Timeout (seconds)', issuer: 'Issuer URL',
        client_id: 'Client ID', entity_id: 'Entity ID', sso_url: 'SSO URL',
        signing_certificate: 'Signing certificate',
    }

    function providerTypeLabel(provider: IdentityProvider) {
        return provider.protocol === ProviderProtocol.LDAP
            ? ldapProfileLabels[provider.config.profile ?? LDAPProfile.OPENLDAP]
            : provider.protocol.toUpperCase()
    }

    async function withSession<T>(operation: () => Promise<T>, signal?: AbortSignal): Promise<T> {
        try {
            return await operation()
        } catch (error) {
            if (!(error instanceof ApiError) || error.code !== 'invalid_session' || !mounted || signal?.aborted) {
                throw error
            }
            sessionRecovery ??= router.replace({ path: route.path, query: route.query, force: true })
                .then(failure => !failure && route.name === 'identity-providers' && route.meta.profile?.is_admin === true)
                .finally(() => { sessionRecovery = undefined })
            const recovered = await sessionRecovery
            if (!recovered || !mounted || signal?.aborted) throw error
            return operation()
        }
    }

    async function loadProviders(start = offset.value) {
        listRequest?.abort()
        listRequest = new AbortController()
        const { signal } = listRequest
        listLoading.value = true
        listError.value = ''
        try {
            let page = await withSession(() => listIdentityProviders(start, pageSize, signal), signal)
            if (signal.aborted) return
            const lastOffset = Math.max(0, Math.ceil(page.count / pageSize) - 1) * pageSize
            if (start > lastOffset) {
                start = lastOffset
                page = await withSession(() => listIdentityProviders(start, pageSize, signal), signal)
            }
            if (signal.aborted) return
            providers.value = page.data
            total.value = page.count
            offset.value = start
        } catch (error) {
            if (!signal.aborted) listError.value = (error as Error).message
        } finally {
            if (!signal.aborted) listLoading.value = false
        }
    }

    function showPanel(mode: NonNullable<typeof panel.value>) {
        if (!panel.value || !panelTitle.value?.closest('section')?.contains(document.activeElement)) {
            panelTrigger = document.activeElement instanceof HTMLElement ? document.activeElement : null
        }
        detailRequest?.abort()
        panelError.value = ''
        confirmDelete.value = false
        detailLoading.value = false
        panel.value = mode
        void nextTick(() => panelTitle.value?.focus())
    }

    function showCreate() {
        notice.value = ''
        selectedId.value = ''
        selected.value = null
        hasLinkedAccounts.value = false
        showPanel('create')
    }

    async function showDetails(id: string, mode: 'details' | 'config' = 'details') {
        showPanel(mode)
        selectedId.value = id
        selected.value = null
        detailLoading.value = true
        detailRequest = new AbortController()
        const { signal } = detailRequest
        try {
            const provider = await withSession(() => getIdentityProvider(id, signal), signal)
            if (signal.aborted) return
            selected.value = provider
            hasLinkedAccounts.value = provider.has_linked_accounts
            if (mode === 'config' && hasLinkedAccounts.value && provider.protocol !== ProviderProtocol.LDAP) {
                showPanel('details')
            }
        } catch (error) {
            if (!signal.aborted) panelError.value = (error as Error).message
        } finally {
            if (!signal.aborted) detailLoading.value = false
        }
    }

    function closePanel() {
        detailRequest?.abort()
        panel.value = null
        selectedId.value = ''
        selected.value = null
        void nextTick(() => {
            const target = panelTrigger?.isConnected && !panelTrigger.matches(':disabled')
                ? panelTrigger : newProviderButton.value
            target?.focus()
        })
    }

    async function createProvider(payload: CreateIdentityProvider, certificate?: File) {
        if (saving.value) return
        saving.value = true
        panelError.value = ''
        try {
            if (payload.protocol === ProviderProtocol.LDAP && certificate) {
                payload.config.ca_certificate_pem = await certificate.text()
            }
            const provider = await withSession(() => createIdentityProvider(payload))
            if (!mounted) return
            selectedId.value = provider.id
            selected.value = provider
            notice.value = `${provider.name} was created.`
            showPanel('details')
            void loadProviders()
        } catch (error) {
            if (mounted) panelError.value = (error as Error).message
        } finally {
            saving.value = false
        }
    }

    async function saveProvider(update: (id: string) => Promise<IdentityProvider>) {
        const provider = selected.value
        if (!provider || saving.value) return
        saving.value = true
        panelError.value = ''
        notice.value = ''
        try {
            const updated = await withSession(() => update(provider.id))
            if (!mounted) return
            selected.value = updated
            notice.value = `${updated.name} was updated.`
            showPanel('details')
            void loadProviders()
        } catch (error) {
            if (!mounted) return
            panelError.value = error instanceof ApiError && error.code === 'identity_provider_in_use'
                ? 'This provider now has linked accounts. Reopen the configuration to see the fields you can edit.'
                : (error as Error).message
        } finally {
            saving.value = false
        }
    }

    function saveSettings(changes: UpdateIdentityProvider) {
        return saveProvider(id => updateIdentityProvider(id, changes))
    }

    function saveConfig(config: IdentityProvider['config'], certificate?: File) {
        return saveProvider(async id => replaceIdentityProviderConfig(
            id, certificate ? { ...config, ca_certificate_pem: await certificate.text() } : config,
        ))
    }

    function saveLDAPChanges(changes: LDAPConfigPatch, certificate?: File) {
        return saveProvider(async id => patchLDAPConfig(
            id, certificate ? { ...changes, ca_certificate_pem: await certificate.text() } : changes,
        ))
    }

    function setDeleteConfirmation(open: boolean) {
        confirmDelete.value = open
        panelError.value = ''
        void nextTick(() => (open ? cancelDeleteButton.value : deleteButton.value)?.focus())
    }

    async function removeProvider() {
        const provider = selected.value
        if (!provider || saving.value) return
        saving.value = true
        panelError.value = ''
        notice.value = ''
        try {
            await withSession(() => deleteIdentityProvider(provider.id))
            if (!mounted) return
            notice.value = `${provider.name} was deleted.`
            providers.value = providers.value.filter(item => item.id !== provider.id)
            closePanel()
            void loadProviders()
        } catch (error) {
            if (!mounted) return
            panelError.value = error instanceof ApiError && error.code === 'identity_provider_in_use'
                ? 'This provider has linked accounts and cannot be deleted.'
                : (error as Error).message
        } finally {
            saving.value = false
        }
    }

    onMounted(() => {
        mounted = true
        if (!props.sessionError) void loadProviders()
    })

    onUnmounted(() => {
        mounted = false
        listRequest?.abort()
        detailRequest?.abort()
    })
</script>

<template>
  <AuthLayout class="providers-page">
    <header class="providers-header">
      <div>
        <RouterLink class="profile-link" :to="{ name: 'me' }">Your profile</RouterLink>
        <h1>Identity providers</h1>
      </div>
      <button
        v-if="!sessionError"
        ref="newProviderButton"
        class="provider-button primary"
        type="button"
        :disabled="saving || panel === 'create'"
        @click="showCreate"
      >
        New provider
      </button>
    </header>

    <p v-if="sessionError" class="error" role="alert">{{ sessionError }}</p>
    <template v-else>
      <p v-if="notice" class="notice" role="status">{{ notice }}</p>

      <div class="provider-workspace" :class="{ 'has-panel': panel }">
        <section class="provider-card provider-list" aria-label="Provider list" :aria-busy="listLoading">
          <div v-if="listError" class="state">
            <p class="error" role="alert">{{ listError }}</p>
            <button class="provider-button" type="button" @click="loadProviders()">Retry</button>
          </div>
          <p v-else-if="listLoading && providers.length === 0" class="state" role="status">Loading providers…</p>
          <p v-else-if="providers.length === 0" class="state">No identity providers yet.</p>
          <template v-else>
            <table>
              <thead>
                <tr>
                  <th scope="col">Name</th>
                  <th scope="col">Provider type</th>
                  <th scope="col">Status</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="provider in providers" :key="provider.id" :class="{ selected: selectedId === provider.id }">
                  <td>
                    <button
                      class="provider-name"
                      type="button"
                      :disabled="saving"
                      :aria-current="selectedId === provider.id ? 'true' : undefined"
                      @click="showDetails(provider.id)"
                    >{{ provider.name }}</button>
                    <span class="provider-id">{{ provider.id }}</span>
                  </td>
                  <td>{{ providerTypeLabel(provider) }}</td>
                  <td><span class="provider-status" :class="{ enabled: provider.enabled }">
                    {{ provider.enabled ? 'Enabled' : 'Disabled' }}
                  </span></td>
                </tr>
              </tbody>
            </table>
            <nav v-if="total > pageSize" class="pagination" aria-label="Provider pages">
              <span>{{ offset + 1 }}–{{ offset + providers.length }} of {{ total }}</span>
              <button
                class="provider-button"
                type="button"
                :disabled="listLoading || offset === 0"
                @click="loadProviders(offset - pageSize)"
              >Previous</button>
              <button
                class="provider-button"
                type="button"
                :disabled="listLoading || offset + providers.length >= total"
                @click="loadProviders(offset + pageSize)"
              >Next</button>
            </nav>
          </template>
        </section>

        <section v-if="panel" class="provider-card provider-panel" aria-labelledby="provider-panel-title">
          <header class="panel-header">
            <h2 id="provider-panel-title" ref="panelTitle" tabindex="-1">
              <template v-if="panel === 'create'">New provider</template>
              <template v-else-if="panel === 'config'">Edit configuration</template>
              <template v-else-if="panel === 'settings'">Edit provider</template>
              <template v-else>{{ selected?.name ?? 'Provider details' }}</template>
            </h2>
            <button
              v-if="panel === 'details'"
              class="provider-button"
              type="button"
              :disabled="saving"
              @click="closePanel"
            >Close</button>
          </header>
          <IdentityProviderForm
            v-if="panel === 'create'"
            :busy="saving"
            :error="panelError"
            @create="createProvider"
            @cancel="closePanel"
          />
          <IdentityProviderForm
            v-else-if="selected && (panel === 'settings' || panel === 'config')"
            :key="panel"
            :mode="panel"
            :provider="selected"
            :has-linked-accounts="hasLinkedAccounts"
            :busy="saving"
            :error="panelError"
            @update-settings="saveSettings"
            @replace-config="saveConfig"
            @patch-config="saveLDAPChanges"
            @cancel="showPanel('details')"
          />
          <template v-else>
            <p v-if="detailLoading" role="status">Loading provider details…</p>
            <template v-if="selected">
              <dl class="provider-details">
                <dt>Provider ID</dt>
                <dd>{{ selected.id }}</dd>
                <dt>Provider type</dt>
                <dd>{{ providerTypeLabel(selected) }}</dd>
                <dt>Status</dt>
                <dd>{{ selected.enabled ? 'Enabled' : 'Disabled' }}</dd>
                <template v-for="(value, field) in selected.config" :key="field">
                  <template v-if="field !== 'ca_certificate_pem' && field !== 'profile'">
                    <dt>{{ configLabels[field] ?? field }}</dt>
                    <dd>{{ value }}</dd>
                  </template>
                </template>
                <template v-if="selected.protocol === ProviderProtocol.LDAP">
                  <dt>LDAP trust</dt>
                  <dd>{{ selected.config.ca_certificate_pem ? 'Uploaded CA certificate' : 'System trust store' }}</dd>
                </template>
              </dl>
              <div class="panel-actions">
                <button class="provider-button" type="button" :disabled="saving" @click="showPanel('settings')">
                  Edit provider
                </button>
                <button
                  v-if="!hasLinkedAccounts || selected.protocol === ProviderProtocol.LDAP"
                  class="provider-button"
                  type="button"
                  :disabled="saving"
                  @click="showDetails(selected.id, 'config')"
                >
                  Edit configuration
                </button>
                <p v-else>Configuration is locked while this provider has linked accounts.</p>
              </div>
              <div v-if="confirmDelete" class="delete-confirmation" role="group" aria-label="Confirm deletion">
                <p>Delete <strong>{{ selected.name }}</strong>?</p>
                <div class="panel-actions">
                  <button
                    ref="cancelDeleteButton"
                    class="provider-button"
                    type="button"
                    :disabled="saving"
                    @click="setDeleteConfirmation(false)"
                  >Cancel</button>
                  <button class="provider-button danger" type="button" :disabled="saving" @click="removeProvider">
                    {{ saving ? 'Deleting…' : 'Confirm deletion' }}
                  </button>
                </div>
              </div>
              <button
                v-else
                ref="deleteButton"
                class="provider-button danger"
                type="button"
                :disabled="saving"
                @click="setDeleteConfirmation(true)"
              >Delete provider</button>
            </template>
            <p v-if="panelError" class="error" role="alert">{{ panelError }}</p>
          </template>
        </section>
      </div>
    </template>
  </AuthLayout>
</template>

<style scoped>
:global(body:has(.providers-page)) {
  display: block;
}

:global(#app:has(.providers-page)) {
  display: block;
  width: 100%;
  padding: clamp(1rem, 3vw, 2rem);
}

.providers-page {
  max-width: 1100px;
  margin: 0 auto;
  padding-block: clamp(1rem, 4vw, 3rem);
  color-scheme: light dark;
}

.providers-header,
.panel-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
}

.providers-header {
  margin-bottom: 1.5rem;
}

.providers-header h1 {
  color: var(--color-heading);
  font-size: clamp(1.65rem, 4vw, 2.25rem);
  font-weight: 600;
  line-height: 1.25;
}

.profile-link {
  display: inline-block;
  margin-bottom: 0.25rem;
  padding: 0;
  color: var(--color-text);
  font-size: 0.875rem;
  text-decoration: underline;
  text-underline-offset: 0.2em;
}

.provider-workspace {
  display: grid;
  align-items: start;
  gap: 1rem;
}

.provider-card {
  min-width: 0;
  overflow: hidden;
  border: 1px solid var(--color-border);
  border-radius: 12px;
  background: var(--color-background);
}

.provider-panel {
  display: grid;
  gap: 1rem;
  padding: clamp(1rem, 3vw, 1.5rem);
}

.panel-header h2 {
  overflow-wrap: anywhere;
  color: var(--color-heading);
  font-size: 1.25rem;
  font-weight: 600;
}

.provider-list table {
  width: 100%;
  border-collapse: collapse;
}

.provider-list th,
.provider-list td {
  padding: 0.75rem clamp(0.4rem, 2vw, 1rem);
  border-bottom: 1px solid var(--color-border);
  text-align: left;
}

.provider-list th {
  background: var(--color-background-soft);
  font-size: 0.85rem;
  font-weight: 600;
}

.provider-list tbody tr:last-child td {
  border-bottom: 0;
}

.provider-list tr.selected {
  background: var(--color-background-soft);
}

.provider-name {
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--color-heading);
  font: inherit;
  font-weight: 600;
  text-align: left;
  text-decoration: underline;
  text-underline-offset: 0.18em;
  overflow-wrap: anywhere;
  cursor: pointer;
}

.provider-id {
  display: block;
  overflow-wrap: anywhere;
  font-size: 0.8rem;
}

.provider-status {
  display: inline-block;
  padding: 0.1rem 0.5rem;
  border-radius: 6px;
  background: var(--color-background-mute);
  font-size: 0.8rem;
}

.provider-status.enabled {
  color: light-dark(#166534, #bbf7d0);
  background: light-dark(#dcfce7, #153c2a);
}

.state {
  padding: 1rem;
}

.state > .provider-button {
  margin-top: 0.75rem;
}

.provider-details {
  display: grid;
  gap: 0.15rem;
}

.provider-details dt {
  font-size: 0.8rem;
  font-weight: 600;
}

.provider-details dd {
  margin: 0 0 0.55rem;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}

.provider-button,
.provider-panel :deep(.provider-button) {
  width: fit-content;
  padding: 0.5rem 0.75rem;
  border: 1px solid var(--color-border-hover);
  border-radius: 7px;
  background: var(--color-background);
  color: var(--color-heading);
  font: inherit;
  font-weight: 500;
  cursor: pointer;
}

.provider-panel :deep(.provider-form .provider-button) {
  width: 100%;
}

.provider-button.primary {
  border-color: transparent;
  background: light-dark(#171717, #f8f8f8);
  color: light-dark(#fff, #171717);
}

.provider-button.danger,
.error {
  color: light-dark(#b91c1c, #fca5a5);
}

button:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}

.pagination,
.panel-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
}

.pagination {
  justify-content: flex-end;
  padding: 0.75rem 1rem;
  border-top: 1px solid var(--color-border);
}

.pagination span {
  margin-right: auto;
  font-size: 0.85rem;
}

.delete-confirmation {
  display: grid;
  gap: 0.75rem;
  padding: 0.75rem;
  border: 1px solid var(--color-border);
  border-radius: 7px;
}

.delete-confirmation strong {
  font-weight: 600;
  overflow-wrap: anywhere;
}

.notice {
  margin-bottom: 1rem;
  color: light-dark(#166534, #bbf7d0);
}

@media (min-width: 880px) {
  .provider-workspace.has-panel {
    grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr);
  }
}
</style>
