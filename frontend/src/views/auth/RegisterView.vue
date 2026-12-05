<script setup lang="ts">
    import { ref } from 'vue'
    import AuthFeedback from '@/components/AuthFeedback.vue'
    import AuthLayout from '@/components/AuthLayout.vue'
    import { register } from '@/api/auth'

    const email = ref('')
    const password = ref('')
    const username = ref('')

    const isLoading = ref(false)
    const errorMessage = ref('')
    const verificationEmail = ref('')

    async function handleRegister() {
        if (isLoading.value) return
        isLoading.value = true
        errorMessage.value = ''

        try {
            const result = await register(
                email.value,
                password.value,
                username.value,
            )
            verificationEmail.value = result.email
            password.value = ''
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
      v-if="verificationEmail"
      title="Check your email"
      :message="`We sent a verification link to ${verificationEmail}. Open it to confirm your email address.`"
    >
      <template #actions>
        <RouterLink to="/login">Back to sign in</RouterLink>
      </template>
    </AuthFeedback>

    <template v-else>
      <header class="auth-header">
        <h1>Sign Up</h1>
        <p>Create your account</p>
      </header>

      <form class="auth-form" @submit.prevent="handleRegister">
        <div class="form-field">
          <label for="email">Email</label>
          <input id="email" v-model="email" type="email" autocomplete="email" required />
        </div>
        <div class="form-field">
          <label for="username">Username</label>
          <input id="username" v-model="username" type="text" autocomplete="username" required />
        </div>
        <div class="form-field">
          <label for="password">Password</label>
          <input id="password" v-model="password" type="password" autocomplete="new-password" required />
        </div>

        <AuthFeedback v-if="errorMessage" :message="errorMessage" error />
        <button type="submit" :disabled="isLoading">{{ isLoading ? 'Signing up…' : 'Sign Up' }}</button>
      </form>

      <footer class="auth-footer">
        <RouterLink to="/reset-password">Forgot password?</RouterLink>
        <RouterLink to="/login">Already have an account? Sign in</RouterLink>
      </footer>
    </template>
  </AuthLayout>
</template>
