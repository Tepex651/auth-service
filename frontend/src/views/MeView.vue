<script setup>
    import { onMounted, onUnmounted, ref } from 'vue'
    import { useRouter } from 'vue-router'
    import { changePassword, getMe, logout, refreshSession, setRefreshChallenge } from '@/api/auth.js'
    import AuthLayout from '@/components/AuthLayout.vue'

    const router = useRouter()
    const profile = ref(null)
    const errorMessage = ref('')
    const signingOut = ref(false)
    const request = new AbortController()
    const currentPassword = ref('')
    const newPassword = ref('')
    const confirmPassword = ref('')
    const changingPassword = ref(false)
    const passwordError = ref('')
    const passwordSuccess = ref('')

    async function restoreSession() {
        const restored = await refreshSession()
        if (request.signal.aborted) return false
        if (restored.challenge_token) {
            setRefreshChallenge(restored.challenge_token)
            await router.replace('/login')
            return false
        }
        return true
    }

    async function loadProfile() {
        try {
            profile.value = await getMe(request.signal)
        } catch (error) {
            if (error.status !== 401 || request.signal.aborted) throw error

            if (await restoreSession()) {
                profile.value = await getMe(request.signal)
            }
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

    async function submitPasswordChange() {
        if (changingPassword.value || signingOut.value) return

        passwordError.value = ''
        passwordSuccess.value = ''
        if (newPassword.value !== confirmPassword.value) {
            passwordError.value = 'New passwords do not match.'
            return
        }

        changingPassword.value = true
        const submit = () => changePassword(currentPassword.value, newPassword.value)
        try {
            let result
            try {
                result = await submit()
            } catch (error) {
                if (error.code !== 'invalid_session' || request.signal.aborted) throw error
                if (!(await restoreSession())) return
                result = await submit()
            }
            currentPassword.value = ''
            newPassword.value = ''
            confirmPassword.value = ''
            passwordSuccess.value = result.message
        } catch (error) {
            if (request.signal.aborted) return
            if (error.code === 'invalid_session' || error.code === 'account_disabled') {
                await router.replace('/login')
                return
            }
            passwordError.value = error.message
        } finally {
            changingPassword.value = false
        }
    }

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
      <form
        class="auth-form password-form"
        aria-labelledby="change-password-title"
        @submit.prevent="submitPasswordChange"
      >
        <h2 id="change-password-title">Change password</h2>
        <div class="form-field">
          <label for="current-password">Current password</label>
          <input
            id="current-password"
            v-model="currentPassword"
            type="password"
            autocomplete="current-password"
            :disabled="changingPassword"
            required
          />
        </div>
        <div class="form-field">
          <label for="new-password">New password</label>
          <input
            id="new-password"
            v-model="newPassword"
            type="password"
            autocomplete="new-password"
            :disabled="changingPassword"
            required
          />
        </div>
        <div class="form-field">
          <label for="confirm-password">Confirm new password</label>
          <input
            id="confirm-password"
            v-model="confirmPassword"
            type="password"
            autocomplete="new-password"
            :disabled="changingPassword"
            required
          />
        </div>
        <p v-if="passwordError" class="form-error" role="alert">{{ passwordError }}</p>
        <p v-if="passwordSuccess" role="status">{{ passwordSuccess }}</p>
        <button type="submit" :disabled="changingPassword || signingOut">
          {{ changingPassword ? 'Changing password…' : 'Change password' }}
        </button>
      </form>
      <button type="button" :disabled="signingOut || changingPassword" @click="signOut">Sign out</button>
    </template>
    <p v-if="errorMessage" class="form-error" role="alert">{{ errorMessage }}</p>
    <p v-else-if="!profile" role="status">Loading profile…</p>
  </AuthLayout>
</template>

<style scoped>
.password-form {
  margin-block: 1rem;
  color: #262626;
}

.password-form .form-error {
  color: #b91c1c;
}
</style>
