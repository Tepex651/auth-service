<script setup lang="ts">
    import { computed, ref } from 'vue'
    import { useRoute } from 'vue-router'
    import { confirmResetPassword, isChallengeToken, type ApiError } from '@/api/auth'
    import AuthFeedback from '@/components/AuthFeedback.vue'
    import AuthLayout from '@/components/AuthLayout.vue'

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
        return typeof value === 'string' && isChallengeToken(value) ? value : null
    })

    const newPassword = ref('')
    const confirmPassword = ref('')
    const isLoading = ref(false)
    const rejectedToken = ref<string | null>(null)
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
            const { code } = error as Partial<ApiError>
            if (code !== undefined && INVALID_LINK_ERRORS.has(code)) {
                rejectedToken.value = submittedToken
                newPassword.value = ''
                confirmPassword.value = ''
            } else {
                errorMessage.value = (error as Error).message
            }
        } finally {
            isLoading.value = false
        }
    }
</script>

<template>
  <AuthLayout>
    <AuthFeedback v-if="successMessage" title="Password updated" :message="successMessage">
      <template #actions>
        <RouterLink to="/login">Sign in</RouterLink>
      </template>
    </AuthFeedback>

    <AuthFeedback
      v-else-if="invalidLink"
      title="Reset password"
      message="This password reset link is missing, invalid, or expired."
      error
    >
      <template #actions>
        <RouterLink to="/reset-password">Request a new link</RouterLink>
        <RouterLink to="/login">Back to sign in</RouterLink>
      </template>
    </AuthFeedback>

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

        <AuthFeedback v-if="errorMessage" :message="errorMessage" error />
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
