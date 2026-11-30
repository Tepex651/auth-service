<script setup>
    import { onMounted, onUnmounted, ref } from 'vue'
    import { useRouter } from 'vue-router'
    import { getMe, logout, refreshSession, setRefreshChallenge } from '@/api/auth.js'
    import AuthLayout from '@/components/AuthLayout.vue'

    const router = useRouter()
    const profile = ref(null)
    const errorMessage = ref('')
    const signingOut = ref(false)
    const request = new AbortController()

    async function loadProfile() {
        try {
            profile.value = await getMe(request.signal)
        } catch (error) {
            if (error.status !== 401 || request.signal.aborted) throw error

            const restored = await refreshSession()
            if (request.signal.aborted) return
            if (restored.challenge_token) {
                setRefreshChallenge(restored.challenge_token)
                await router.replace('/login')
                return
            }
            profile.value = await getMe(request.signal)
        }
    }

    onMounted(async () => {
        try {
            await loadProfile()
        } catch (error) {
            if (request.signal.aborted) return

            if (error.status === 401 || error.code === 'account_disabled') {
                await router.replace('/login')
                return
            }

            errorMessage.value = error.message
        }
    })

    async function signOut() {
        signingOut.value = true
        errorMessage.value = ''
        try {
            await logout()
            await router.replace('/login')
        } catch (error) {
            errorMessage.value = error.message
        } finally {
            signingOut.value = false
        }
    }

    onUnmounted(() => request.abort())
</script>

<template>
  <AuthLayout>
    <header class="auth-header">
      <h1>Your profile</h1>
    </header>

    <template v-if="profile">
      <dl>
        <dt>Username</dt>
        <dd>{{ profile.username }}</dd>
        <dt>Email</dt>
        <dd>{{ profile.email }}</dd>
      </dl>
      <button type="button" :disabled="signingOut" @click="signOut">Sign out</button>
    </template>
    <p v-if="errorMessage" class="form-error" role="alert">{{ errorMessage }}</p>
    <p v-else-if="!profile" role="status">Loading profile…</p>
  </AuthLayout>
</template>
