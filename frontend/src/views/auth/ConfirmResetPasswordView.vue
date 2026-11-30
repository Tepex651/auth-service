<script setup>
    import { computed, ref } from 'vue'
    import { useRoute } from 'vue-router'
    import { confirmResetPassword } from '@/api/auth.js'
    import AuthLayout from '@/components/AuthLayout.vue'

    const RESET_TOKEN_PATTERN = /^[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43}$/
    const INVALID_LINK_ERRORS = new Set([
        'challenge_not_found',
        'challenge_already_consumed',
        'challenge_not_found_or_consumed',
        'challenge_expired',
        'invalid_challenge_token',
        'unsupported_challenge_type',
    ])

    const route = useRoute()
    const token = computed(() => {
        const value = route.query.token
        return typeof value === 'string' && RESET_TOKEN_PATTERN.test(value) ? value : null
    })

    const newPassword = ref('')
    const confirmPassword = ref('')
    const isLoading = ref(false)
    const rejectedToken = ref(null)
    const errorMessage = ref('')
    const successMessage = ref('')
    const invalidLink = computed(() => !token.value || rejectedToken.value === token.value)

    async function handleResetPassword() {
        const submittedToken = token.value
        if (!submittedToken || invalidLink.value || isLoading.value) return

        errorMessage.value = ''
        if (newPassword.value !== confirmPassword.value) {
            errorMessage.value = 'Passwords do not match.'
            return
        }

        isLoading.value = true

        try {
            const result = await confirmResetPassword(
                submittedToken,
                newPassword.value,
                confirmPassword.value,
            )
            newPassword.value = ''
            confirmPassword.value = ''
            successMessage.value = result.message
        } catch (error) {
            if (INVALID_LINK_ERRORS.has(error.code)) {
                rejectedToken.value = submittedToken
                newPassword.value = ''
                confirmPassword.value = ''
            } else {
                errorMessage.value = error.message
            }
        } finally {
            isLoading.value = false
        }
    }
</script>

<template>
  <AuthLayout>
    <template v-if="successMessage">
      <header class="auth-header">
        <h1>Password updated</h1>
        <p role="status">{{ successMessage }}</p>
      </header>
      <footer class="auth-footer">
        <RouterLink to="/login">Sign in</RouterLink>
      </footer>
    </template>

    <template v-else-if="invalidLink">
      <header class="auth-header">
        <h1>Reset password</h1>
        <p role="alert">This password reset link is missing, invalid, or expired.</p>
      </header>
      <footer class="auth-footer">
        <RouterLink to="/reset-password">Request a new link</RouterLink>
        <RouterLink to="/login">Back to sign in</RouterLink>
      </footer>
    </template>

    <template v-else>
      <header class="auth-header">
        <h1>Reset password</h1>
        <p>Enter your new password below.</p>
      </header>

      <form class="auth-form" @submit.prevent="handleResetPassword">
        <div class="form-field">
          <label for="new_password">New password</label>
          <input
            id="new_password"
            v-model="newPassword"
            type="password"
            autocomplete="new-password"
            :disabled="isLoading"
            required
          />
        </div>

        <div class="form-field">
          <label for="confirm_password">Confirm password</label>
          <input
            id="confirm_password"
            v-model="confirmPassword"
            type="password"
            autocomplete="new-password"
            :disabled="isLoading"
            required
          />
        </div>

        <p v-if="errorMessage" class="form-error" role="alert">{{ errorMessage }}</p>
        <button type="submit" :disabled="isLoading">
          {{ isLoading ? 'Resetting password…' : 'Reset password' }}
        </button>
      </form>

      <footer class="auth-footer">
        <RouterLink to="/login">Back to sign in</RouterLink>
      </footer>
    </template>
  </AuthLayout>
</template>
