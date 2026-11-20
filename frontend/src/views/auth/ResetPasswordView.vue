<script setup>
    import { ref } from 'vue'
    import { initResetPassword } from '@/api/auth.js'
    import AuthLayout from '@/components/AuthLayout.vue'

    const email = ref('')

    const isLoading = ref(false)
    const isSubmitted = ref(false)
    const errorMessage = ref('')

    async function handleResetPassword() {
        isLoading.value = true

        try {
            await initResetPassword(email.value)
            isSubmitted.value = true
        } catch (error) {
            errorMessage.value = error.message
        } finally {
            isLoading.value = false
        }
    }

</script>

<template>
  <AuthLayout>
    <template v-if="!isSubmitted">
    <header class="auth-header">
      <h1>Reset password</h1>
      <p>Enter your new password below.</p>
    </header>

    <form class="auth-form" @submit.prevent="handleResetPassword">
    <div class="form-field">
        <label for="email">Email</label>
        <input
        id="email"
        v-model="email"
        type="email"
        autocomplete="test@email.com"
        required
        />
    </div>

    <p v-if="errorMessage" class="form-error" role="alert">
      {{ errorMessage }}
    </p>
    <button type="submit" :disabled="isLoading">Reset password</button>
        <p v-if="isLoading">Loading</p>
    </form>

    <footer class="auth-footer">
        <RouterLink to="/login">Back to login</RouterLink>
    </footer>
    </template>

    <template v-else>
    <header class="auth-header">
      <h1>Check your email</h1>
      <p>
        If an account exists with this email,
        you will receive instructions to reset your password.
      </p>
    </header>

    <footer class="auth-footer">
        <RouterLink to="/login">Back to login</RouterLink>
    </footer>
    </template>

  </AuthLayout>

</template>
