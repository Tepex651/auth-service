import type { LDAPLoginAttribute, ProviderProtocol } from './identityProviders'

const AUTH = '/api/v1/auth'
const ME = '/api/v1/users/me'
const CHALLENGE_TOKEN_PATTERN = /^[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43}$/

export interface UserProfile {
    id: string
    username: string
    email: string
    created_at: string
    last_login_at: string | null
    is_admin: boolean
}

interface MessageResponse {
    message: string
}

type LoginResponse = (MessageResponse & { challenge_token?: never }) | { challenge_token: string }

export interface ListResponse<T> {
    data: T[]
    count: number
}

export interface LoginProvider {
    id: string
    name: string
    protocol: ProviderProtocol
    login_attribute: LDAPLoginAttribute | null
}

interface ErrorDetail {
    message: string
}

interface ErrorPayload {
    details?: unknown
    message?: unknown
    error?: unknown
}

let csrfRequest: Promise<string> | undefined
let refreshRequest: Promise<LoginResponse> | undefined

export class ApiError extends Error {
    declare status: number
    declare code: string | undefined
    declare details: ErrorDetail[]

    constructor(status: number, data: ErrorPayload | null) {
        const details = Array.isArray(data?.details)
            ? data.details.filter((detail: { message?: unknown } | null | undefined): detail is ErrorDetail =>
                typeof detail?.message === 'string')
            : []
        const message = typeof data?.message === 'string' ? data.message : 'Something went wrong'
        super(details.length ? details.map(detail => detail.message).join(', ') : message)
        this.name = 'ApiError'
        this.status = status
        this.code = typeof data?.error === 'string' ? data.error : undefined
        this.details = details
    }
}

export async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
    const response = await fetch(path, { ...options, credentials: 'include' })
    const data: unknown = await response.json().catch(() => null)

    if (!response.ok) {
        throw new ApiError(response.status, data as ErrorPayload | null)
    }

    return data as T
}

function getCsrfToken() {
    csrfRequest ??= request<{ csrf_token: string }>(`${AUTH}/csrf`).then(result => result.csrf_token).catch(error => {
        csrfRequest = undefined
        throw error
    })
    return csrfRequest
}

export async function mutate<T>(
    path: string,
    method: 'POST' | 'PUT' | 'PATCH' | 'DELETE',
    options: RequestInit = {},
): Promise<T> {
    function send(token: string) {
        const headers = new Headers(options.headers)
        headers.set('X-CSRF-Token', token)
        return request<T>(path, {
            ...options,
            method,
            headers,
        })
    }

    const submitted = getCsrfToken()
    try {
        return await send(await submitted)
    } catch (cause) {
        const error = cause as Pick<ApiError, 'code'>
        if (error.code !== 'invalid_csrf_token') throw error
        if (csrfRequest === submitted) csrfRequest = undefined
        return send(await getCsrfToken())
    }
}

function post<T>(path: string, options: RequestInit = {}): Promise<T> {
    return mutate<T>(path, 'POST', options)
}

function postJson<T>(path: string, data: Record<string, string>): Promise<T> {
    return post<T>(path, {
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
    })
}

function withSessionLock<T>(callback: () => Promise<T>): Promise<T> {
    const locks = globalThis.navigator?.locks
    return locks ? locks.request('auth-service:session', callback) : callback()
}

export function getLoginProviders(signal?: AbortSignal) {
    return request<ListResponse<LoginProvider>>(`${AUTH}/login-providers`, { signal })
}

export function login(identifier: string, password: string, providerId?: string) {
    const body: Record<string, string> = { login: identifier, password }
    if (providerId) body.provider_id = providerId
    return postJson<LoginResponse>(`${AUTH}/login`, body)
}

export function verifyMfa(challengeToken: string, code: string) {
    return withSessionLock(() => postJson<MessageResponse | null>(`${AUTH}/mfa/verify`, {
        challenge_token: challengeToken,
        code,
    }))
}

export function getMe(signal?: AbortSignal) {
    return request<UserProfile>(ME, { signal })
}

export function changePassword(currentPassword: string, newPassword: string) {
    return withSessionLock(() => postJson<MessageResponse>(`${ME}/password`, {
        old_password: currentPassword,
        new_password: newPassword,
    }))
}

export function refreshSession() {
    refreshRequest ??= withSessionLock(() => post<LoginResponse>(`${AUTH}/refresh`)).finally(() => {
        refreshRequest = undefined
    })
    return refreshRequest
}

export function logout() {
    return withSessionLock(() => post<null>(`${AUTH}/logout`))
}

export function register(email: string, password: string, username: string) {
    return postJson<MessageResponse & { email: string }>(`${AUTH}/register`, { email, password, username })
}

export function isChallengeToken(value: unknown) {
    return typeof value === 'string' && CHALLENGE_TOKEN_PATTERN.test(value)
}

export function confirmEmail(token: string, signal?: AbortSignal) {
    return request<null>(`${AUTH}/confirm-email?${new URLSearchParams({ token })}`, { signal })
}

export function initResetPassword(email: string) {
    return postJson<MessageResponse>(`${AUTH}/reset-password`, { email })
}

export function confirmResetPassword(token: string, newPassword: string, confirmPassword: string) {
    return postJson<MessageResponse>(`${AUTH}/reset-password/confirm`, {
        token,
        new_password: newPassword,
        confirm_password: confirmPassword,
    })
}
