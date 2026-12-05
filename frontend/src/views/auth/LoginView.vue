<script setup lang="ts">
    import { nextTick, onMounted, ref } from 'vue'
    import { useRoute, useRouter } from 'vue-router'
    import { login, verifyMfa, type ApiError } from '@/api/auth'
    import AuthLayout from '@/components/AuthLayout.vue'
    import AuthFeedback from '@/components/AuthFeedback.vue'

    const router = useRouter()
    const route = useRoute()
    const email = ref('')
    const password = ref('')
    const challengeToken = ref(route.redirectedFrom?.meta.refreshChallenge ?? null)
    const code = ref('')
    const codeInput = ref<HTMLInputElement | null>(null)

    const isLoading = ref(false)
    const errorMessage = ref('')

    onMounted(() => codeInput.value?.focus())

    async function handleSubmit() {
        if (isLoading.value) return

        isLoading.value = true
        errorMessage.value = ''

        try {
            if (challengeToken.value) {
                await verifyMfa(challengeToken.value, code.value)
            } else {
                const result = await login(email.value, password.value)
                password.value = ''

                if (result?.challenge_token) {
                    challengeToken.value = result.challenge_token
                    await nextTick()
                    codeInput.value?.focus()
                    return
                }
            }

            challengeToken.value = null
            code.value = ''
            const destination = route.redirectedFrom
            await router.replace(destination?.meta.requiresAuth
                ? { path: destination.path, query: destination.query, hash: destination.hash }
                : '/me')
        } catch (cause) {
            const error = cause as Error & Partial<ApiError>
            if (challengeToken.value && (error.status === 401 || error.code === 'account_disabled')) {
                backToSignIn()
            }
            errorMessage.value = error.message
        } finally {
            isLoading.value = false
        }
    }

    function backToSignIn() {
        challengeToken.value = null
        code.value = ''
        errorMessage.value = ''
    }
</script>

<template>
  <AuthLayout>
    <header class="auth-header">
      <template v-if="challengeToken">
        <h1>Verify your sign-in</h1>
        <p>Enter the six-digit code from your authenticator app.</p>
      </template>
      <template v-else>
        <h1>Sign In</h1>
        <p>Sign in to your account</p>
      </template>
    </header>

    <AuthFeedback
      v-if="!challengeToken && route.query.email_confirmation === 'success'"
      message="Email verified. You can now sign in."
    />
    <AuthFeedback
      v-else-if="!challengeToken && route.query.email_confirmation === 'invalid'"
      message="This email verification link is invalid, expired, or already used."
      error
    />

    <form class="auth-form" @submit.prevent="handleSubmit">
      <div v-if="challengeToken" class="form-field">
        <label for="mfa-code">Authenticator code</label>
        <input
          id="mfa-code"
          ref="codeInput"
          v-model.trim="code"
          type="text"
          inputmode="numeric"
          autocomplete="one-time-code"
          pattern="[0-9]{6}"
          maxlength="6"
          required
        />
      </div>
      <template v-else>
        <div class="form-field">
          <label for="email">Email</label>
          <input
            id="email"
            v-model="email"
            type="email"
            autocomplete="email"
            required
          />
        </div>

        <div class="form-field">
          <label for="password">Password</label>
          <input
            id="password"
            v-model="password"
            type="password"
            autocomplete="current-password"
            required
          />
        </div>
      </template>

      <AuthFeedback v-if="errorMessage" :message="errorMessage" error />

      <button type="submit" :disabled="isLoading">
        {{ challengeToken ? 'Verify code' : 'Login' }}
      </button>
      <button v-if="challengeToken" type="button" :disabled="isLoading" @click="backToSignIn">
        Back to sign in
      </button>
      <p v-if="isLoading" role="status">Loading</p>
    </form>

    <footer v-if="!challengeToken" class="auth-footer">
      <RouterLink to="/reset-password">Forgot password?</RouterLink>
      <RouterLink to="/register">Create account</RouterLink>
    </footer>
  </AuthLayout>
</template>
