<script setup lang="ts">
    import { ref } from 'vue'
    import { initResetPassword } from '@/api/auth'
    import AuthFeedback from '@/components/AuthFeedback.vue'
    import AuthLayout from '@/components/AuthLayout.vue'

    const email = ref('')

    const isLoading = ref(false)
    const isSubmitted = ref(false)
    const errorMessage = ref('')

    async function handleResetPassword() {
        if (isLoading.value) return
        isLoading.value = true
        errorMessage.value = ''

        try {
            await initResetPassword(email.value)
            isSubmitted.value = true
        } catch (error) {
            errorMessage.value = (error as Error).message
        } finally {
            isLoading.value = false
        }
    }

</script>

<template>
  <AuthLayout>
    <AuthFeedback
      v-if="isSubmitted"
      title="Check your email"
      message="If an account exists with this email, you will receive instructions to reset your password."
    >
      <template #actions>
        <RouterLink to="/login">Back to sign in</RouterLink>
      </template>
    </AuthFeedback>

    <template v-else>
      <header class="auth-header">
        <h1>Reset password</h1>
        <p>Enter your email address to request a password reset link.</p>
      </header>

      <form class="auth-form" @submit.prevent="handleResetPassword">
        <div class="form-field">
          <label for="email">Email</label>
          <input id="email" v-model="email" type="email" autocomplete="email" required />
        </div>

        <AuthFeedback v-if="errorMessage" :message="errorMessage" error />
        <button type="submit" :disabled="isLoading">{{ isLoading ? 'Sending…' : 'Send reset link' }}</button>
      </form>

      <footer class="auth-footer">
        <RouterLink to="/login">Back to sign in</RouterLink>
      </footer>
    </template>
  </AuthLayout>
</template>
