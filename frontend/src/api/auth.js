const API_URL = import.meta.env.VITE_API_URL

/*
async function request(path, options = {}) {
    const response = await fetch(`${API_URL}${path}`, options)
    const data = await response.json().catch(() => null)

    if (!response.ok) {
        const detail = data?.detail

        let message = 'Something went wrong'

        if (typeof detail === 'string') {
            message = detail
        } else if (Array.isArray(detail)) {
            message = detail.map(error => error.msg).join(', ')
        }

        throw new Error(message)
    }

    return data
}
*/
async function request(path, options = {}) {
    const response = await fetch(path, options)
    const data = await response.json().catch(() => null)

    if (!response.ok) {
        const detail = data?.detail

        let message = typeof data?.message === 'string' ? data.message : 'Something went wrong'

        if (typeof detail === 'string') {
            message = detail
        } else if (Array.isArray(detail)) {
            message = detail.map(error => error.msg).join(', ')
        }

        throw Object.assign(new Error(message), { status: response.status })
    }

    return data
}

export async function login(email, password) {
    return request('/api/v1/auth/login', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json'
        },
        body: JSON.stringify({'email': email, 'password': password}),
        credentials: 'include',
    })
}

export async function verifyMfa(challengeToken, code) {
    return request('/api/v1/auth/mfa/verify', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json'
        },
        body: JSON.stringify({ challenge_token: challengeToken, code }),
        credentials: 'include',
    })
}

export async function getMe(signal) {
    return request('/api/v1/users/me', { credentials: 'include', signal })
}

export async function register(email, password, username) {
    return request('/api/v1/auth/register', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json'
        },
        body: JSON.stringify({
            'email': email,
            'password': password,
            'username': username
        }),
        credentials: 'include',
    })
}

export async function initResetPassword(email) {
    return request('/api/v1/auth/reset-password', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json'
        },
        body: JSON.stringify({'email': email}),
        credentials: 'include',
    })
}

export async function confirmResetPassword(token, newPassword, confirmPassword) {
    return request('/api/v1/auth/reset-password/confirm', {
        method: 'POST',
        body: new URLSearchParams({
            token,
            new_password: newPassword,
            confirm_password: confirmPassword,
        }),
        credentials: 'include',
    })
}
