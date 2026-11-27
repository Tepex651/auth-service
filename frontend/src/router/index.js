import { createRouter, createWebHistory } from 'vue-router'

import ConfirmResetPasswordView from '@/views/auth/ConfirmResetPasswordView.vue'
import LoginView from '@/views/auth/LoginView.vue'
import MeView from '@/views/MeView.vue'
import RegisterView from '@/views/auth/RegisterView.vue'
import ResetPasswordView from '@/views/auth/ResetPasswordView.vue'

const routes = [
    { path: '/login', component: LoginView },
    { path: '/me', component: MeView },
    { path: '/register', component: RegisterView },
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

export default router
