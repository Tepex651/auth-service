import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'

import { getMe, refreshSession, type ApiError, type UserProfile } from '@/api/auth'
import ConfirmEmailView from '@/views/auth/ConfirmEmailView.vue'
import ConfirmResetPasswordView from '@/views/auth/ConfirmResetPasswordView.vue'
import LoginView from '@/views/auth/LoginView.vue'
import MeView from '@/views/MeView.vue'
import RegisterView from '@/views/auth/RegisterView.vue'
import ResetPasswordView from '@/views/auth/ResetPasswordView.vue'

declare module 'vue-router' {
    interface RouteMeta {
        requiresAuth?: boolean
        requiresAdmin?: boolean
        profile?: UserProfile
        refreshChallenge?: string
        sessionError?: string
    }
}

const routes: RouteRecordRaw[] = [
    { path: '/login', name: 'login', component: LoginView },
    {
        path: '/me',
        name: 'me',
        component: MeView,
        meta: { requiresAuth: true },
        props: route => ({ profile: route.meta.profile, sessionError: route.meta.sessionError }),
    },
    {
        path: '/admin/identity-providers',
        name: 'identity-providers',
        component: () => import('@/views/admin/IdentityProvidersView.vue'),
        meta: { requiresAuth: true, requiresAdmin: true },
        props: route => ({ sessionError: route.meta.sessionError }),
    },
    { path: '/register', component: RegisterView },
    { path: '/confirm-email', component: ConfirmEmailView },
    { path: '/reset-password', component: ResetPasswordView },
    { path: '/reset-password/confirm', component: ConfirmResetPasswordView },
    {
        path: '/',
        redirect: '/login',
    },
]

const router = createRouter({
    history: createWebHistory(),
    routes,
})

async function checkSession(signal: AbortSignal) {
    try {
        return { profile: await getMe(signal) }
    } catch (cause) {
        const error = cause as Partial<ApiError>
        if (error.code !== 'invalid_session' || signal.aborted) throw error
    }

    const result = await refreshSession()
    signal.throwIfAborted()
    if (result.challenge_token) {
        return { refreshChallenge: result.challenge_token }
    }
    return { profile: await getMe(signal) }
}

let sessionCheck: AbortController | undefined

router.beforeEach(async to => {
    sessionCheck?.abort()
    if (!to.meta.requiresAuth) return

    const controller = new AbortController()
    sessionCheck = controller
    const { signal } = controller
    const signIn = { name: 'login', replace: true }
    try {
        const session = await checkSession(signal)
        if (signal.aborted) return false
        if (session.refreshChallenge) {
            // The sign-in view reads this from redirectedFrom, outside the URL and history state.
            to.meta.refreshChallenge = session.refreshChallenge
            return signIn
        }
        to.meta.profile = session.profile
        if (to.meta.requiresAdmin && !session.profile?.is_admin) return { name: 'me', replace: true }
    } catch (cause) {
        if (signal.aborted) return false
        const error = cause as Partial<ApiError>
        if (error.status === 401 || error.code === 'account_disabled'
            || (error.status === 403 && (!error.code || error.code === 'forbidden'))) {
            return signIn
        }
        to.meta.sessionError = error.message ?? 'Unable to check your session.'
    } finally {
        if (sessionCheck === controller) sessionCheck = undefined
    }
})

export default router
