import { mutate, request, type ListResponse } from './auth'

const PROVIDERS = '/api/v1/identity-providers'

export enum ProviderProtocol {
    LDAP = 'ldap',
    OIDC = 'oidc',
    SAML = 'saml',
}

export enum LDAPProfile {
    OPENLDAP = 'openldap',
    ACTIVE_DIRECTORY = 'active_directory',
}

export type LDAPLoginAttribute = 'mail' | 'uid' | 'userPrincipalName' | 'sAMAccountName'

export const ldapProfileLabels: Record<LDAPProfile, string> = {
    [LDAPProfile.OPENLDAP]: 'LDAP — OpenLDAP',
    [LDAPProfile.ACTIVE_DIRECTORY]: 'LDAP — Active Directory',
}

interface LDAPConfig {
    profile: LDAPProfile
    host: string
    port: number
    base_dn: string
    bind_dn: string
    login_attribute: LDAPLoginAttribute
    timeout: number
    ca_certificate_pem?: string | null
}

interface OIDCConfig {
    issuer: string
    client_id: string
}

interface SAMLConfig {
    entity_id: string
    sso_url: string
    signing_certificate: string
}

interface ProviderMetadata {
    id: string
    name: string
    enabled: boolean
}

type LDAPProvider = ProviderMetadata & { protocol: ProviderProtocol.LDAP; config: LDAPConfig }
type OIDCProvider = ProviderMetadata & { protocol: ProviderProtocol.OIDC; config: OIDCConfig }
type SAMLProvider = ProviderMetadata & { protocol: ProviderProtocol.SAML; config: SAMLConfig }

export type IdentityProvider = LDAPProvider | OIDCProvider | SAMLProvider
type IdentityProviderDetail = IdentityProvider & { has_linked_accounts: boolean }
export type LDAPConfigPatch = Partial<Pick<LDAPConfig, 'bind_dn' | 'login_attribute' | 'timeout' | 'ca_certificate_pem'>>
export type CreateIdentityProvider =
    | ((LDAPProvider | OIDCProvider) & { secret: string })
    | (SAMLProvider & { secret?: string })

export interface UpdateIdentityProvider {
    name?: string
    enabled?: boolean
    secret?: string | null
}

export function listIdentityProviders(offset: number, limit: number, signal?: AbortSignal) {
    const query = new URLSearchParams({ offset: String(offset), limit: String(limit) })
    return request<ListResponse<IdentityProvider>>(`${PROVIDERS}?${query}`, { signal })
}

export function getIdentityProvider(id: string, signal?: AbortSignal) {
    return request<IdentityProviderDetail>(`${PROVIDERS}/${encodeURIComponent(id)}`, { signal })
}

export function createIdentityProvider(provider: CreateIdentityProvider) {
    return mutate<IdentityProvider>(PROVIDERS, 'POST', {
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(provider),
    })
}

export function updateIdentityProvider(id: string, changes: UpdateIdentityProvider) {
    return mutate<IdentityProvider>(`${PROVIDERS}/${encodeURIComponent(id)}`, 'PATCH', {
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(changes),
    })
}

export function replaceIdentityProviderConfig(id: string, config: IdentityProvider['config']) {
    return mutate<IdentityProvider>(`${PROVIDERS}/${encodeURIComponent(id)}/config`, 'PUT', {
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(config),
    })
}

export function patchLDAPConfig(id: string, changes: LDAPConfigPatch) {
    return mutate<IdentityProvider>(`${PROVIDERS}/${encodeURIComponent(id)}/config`, 'PATCH', {
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(changes),
    })
}

export function deleteIdentityProvider(id: string) {
    return mutate<null>(`${PROVIDERS}/${encodeURIComponent(id)}`, 'DELETE')
}
