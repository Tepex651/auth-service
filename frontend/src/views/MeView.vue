<script setup lang="ts">
    import { onUnmounted, ref, type PropType } from 'vue'
    import { useRoute, useRouter } from 'vue-router'
    import { changePassword, logout, type ApiError, type UserProfile } from '@/api/auth'
    import AuthLayout from '@/components/AuthLayout.vue'

    defineProps({
        profile: { type: Object as PropType<UserProfile | null>, default: null },
        sessionError: { type: String, default: '' },
    })

    const router = useRouter()
    const route = useRoute()
    const errorMessage = ref('')
    const signingOut = ref(false)
    let unmounted = false
    const currentPassword = ref('')
    const newPassword = ref('')
    const confirmPassword = ref('')
    const changingPassword = ref(false)
    const passwordError = ref('')
    const passwordSuccess = ref('')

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
                if ((error as Partial<ApiError>).code !== 'invalid_session') throw error
                if (unmounted) return
                // Re-enter the guard even when the current URL stays the same.
                const failure = await router.replace({ path: route.path, query: route.query, hash: route.hash, force: true })
                if (failure || unmounted || !route.meta.profile) return
                result = await submit()
            }
            currentPassword.value = ''
            newPassword.value = ''
            confirmPassword.value = ''
            passwordSuccess.value = result.message
        } catch (error) {
            passwordError.value = (error as Error).message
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
            errorMessage.value = (error as Error).message
        } finally {
            signingOut.value = false
        }
    }

    onUnmounted(() => { unmounted = true })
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
      <nav v-if="profile.is_admin" class="profile-navigation" aria-label="Administration">
        <RouterLink :to="{ name: 'identity-providers' }">Identity providers</RouterLink>
      </nav>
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
    <p v-if="errorMessage || sessionError" class="form-error" role="alert">{{ errorMessage || sessionError }}</p>
  </AuthLayout>
</template>

<style scoped>
.profile-navigation {
  margin-top: 1rem;
}

.password-form {
  margin-block: 1rem;
  color: #262626;
}

.password-form .form-error {
  color: #b91c1c;
}
</style>
