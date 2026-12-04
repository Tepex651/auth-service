const AUTH = '/api/v1/auth'
const ME = '/api/v1/users/me'
const CHALLENGE_TOKEN_PATTERN = /^[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43}$/

let csrfRequest
let refreshRequest

class ApiError extends Error {
    constructor(status, data) {
        const details = Array.isArray(data?.details)
            ? data.details.filter(detail => typeof detail?.message === 'string')
            : []
        const message = typeof data?.message === 'string' ? data.message : 'Something went wrong'
        super(details.length ? details.map(detail => detail.message).join(', ') : message)
        this.name = 'ApiError'
        this.status = status
        this.code = typeof data?.error === 'string' ? data.error : undefined
        this.details = details
    }
}

async function request(path, options = {}) {
    const response = await fetch(path, { ...options, credentials: 'include' })
    const data = await response.json().catch(() => null)

    if (!response.ok) {
        throw new ApiError(response.status, data)
    }

    return data
}

function getCsrfToken() {
    csrfRequest ??= request(`${AUTH}/csrf`).then(result => result.csrf_token).catch(error => {
        csrfRequest = undefined
        throw error
    })
    return csrfRequest
}

async function post(path, options = {}) {
    function send(token) {
        return request(path, {
            ...options,
            method: 'POST',
            headers: { ...options.headers, 'X-CSRF-Token': token },
        })
    }

    const submitted = getCsrfToken()
    try {
        return await send(await submitted)
    } catch (error) {
        if (error.code !== 'invalid_csrf_token') throw error
        if (csrfRequest === submitted) csrfRequest = undefined
        return send(await getCsrfToken())
    }
}

function postJson(path, data) {
    return post(path, {
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
    })
}

function withSessionLock(callback) {
    const locks = globalThis.navigator?.locks
    return locks ? locks.request('auth-service:session', callback) : callback()
}

export function login(email, password) {
    return postJson(`${AUTH}/login`, { email, password })
}

export function verifyMfa(challengeToken, code) {
    return withSessionLock(() => postJson(`${AUTH}/mfa/verify`, { challenge_token: challengeToken, code }))
}

export function getMe(signal) {
    return request(ME, { signal })
}

export function changePassword(currentPassword, newPassword) {
    return withSessionLock(() => postJson(`${ME}/password`, {
        old_password: currentPassword,
        new_password: newPassword,
    }))
}

export function refreshSession() {
    refreshRequest ??= withSessionLock(() => post(`${AUTH}/refresh`)).finally(() => {
        refreshRequest = undefined
    })
    return refreshRequest
}

export function logout() {
    return withSessionLock(() => post(`${AUTH}/logout`))
}

export function register(email, password, username) {
    return postJson(`${AUTH}/register`, { email, password, username })
}

export function isChallengeToken(value) {
    return typeof value === 'string' && CHALLENGE_TOKEN_PATTERN.test(value)
}

export function confirmEmail(token, signal) {
    return request(`${AUTH}/confirm-email?${new URLSearchParams({ token })}`, { signal })
}

export function initResetPassword(email) {
    return postJson(`${AUTH}/reset-password`, { email })
}

export function confirmResetPassword(token, newPassword, confirmPassword) {
    return postJson(`${AUTH}/reset-password/confirm`, {
        token,
        new_password: newPassword,
        confirm_password: confirmPassword,
    })
}
