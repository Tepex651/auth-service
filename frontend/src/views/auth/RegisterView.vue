<script setup>
    import { ref } from 'vue'
    import AuthLayout from '@/components/AuthLayout.vue'
    import { register } from '@/api/auth.js'
    import { RouterLink, useRouter } from 'vue-router'

    const router = useRouter()

    const email = ref('')
    const password = ref('')
    const username = ref('')

    const isLoading = ref(false)
    const errorMessage = ref('')

    async function handleRegister() {
        isLoading.value = true
        
        try {
            const result = await register(
                email.value,
                password.value,
                username.value
            )

            router.push('/login')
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
      <h1>Sign Up</h1>
      <p>Create your account</p>
    </header>

    <form class="auth-form" @submit.prevent="handleRegister">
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
        <label for="username">Username</label>
        <input
          id="username"
          v-model="username"
          type="text"
          autocomplete="username"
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

      <button type="submit" :disabled="isLoading">Sign Up</button>
      <p v-if="isLoading">Loading</p>
    </form>

    <footer class="auth-footer">
      <RouterLink to="/reset-password">Forgot password?</RouterLink>
      <RouterLink to="/login">Already have an account? Sign in</RouterLink>
    </footer>
  </AuthLayout>
</template>
