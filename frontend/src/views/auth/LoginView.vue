<script setup>
    import { ref } from 'vue'
    import { login } from '@/api/auth.js'
    import AuthLayout from '@/components/AuthLayout.vue'
    
    const email = ref('')
    const password = ref('')

    const isLoading = ref(false)
    const isSent = ref(false)
    const errorMessage = ref('')

    async function handleLogin() {
        isLoading.value = true

        try {
            const result = await login(email.value, password.value)
            isSent.value = true
        } catch (error) {
            errorMessage.value = error.message
        } finally {
            isLoading.value = false
        }
    }

</script>

<template>
  <AuthLayout>
    <header class="auth-header">
      <h1>Sign In</h1>
      <p>Sign in to your account</p>
    </header>

    <form class="auth-form" @submit.prevent="handleLogin">
      <div class="form-field">
        <label for="email">Email</label>
        <input
          id="email"
          v-model="email"
          type="email"
          autocomplete="user@email.com"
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

      <p v-if="errorMessage" class="form-error" role="alert">
        {{ errorMessage }}
      </p>

      <button type="submit" :disabled="isLoading">Login</button>
      <p v-if="isLoading">Loading</p>
    </form>

    <footer class="auth-footer">
      <RouterLink to="/reset-password">Forgot password?</RouterLink>
      <RouterLink to="/register">Create account</RouterLink>
    </footer>
  </AuthLayout>
</template>
