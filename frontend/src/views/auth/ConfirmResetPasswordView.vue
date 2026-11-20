<script setup>
    import { ref } from 'vue'
    import { useRoute, useRouter } from 'vue-router'
    import { confirmResetPassword } from '@/api/auth.js'
    import AuthLayout from '@/components/AuthLayout.vue'

    const route = useRoute()
    
    const token = computed(() =>
        typeof route.query.token === 'string'
            ? route.query.token
            : null
    )

    const newPassword = ref('')
    const confirmPassword = ref('')
    
    const isLoading = ref(false)
    const errorMessage = ref('')

    async function handleResetPassword() {
        isLoading.value = true

        try {
            const result = await confirmResetPassword(
                token.value,
                newPassword.value,
                confirmPassword.value
            )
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
        required
        />
    </div>

    <p v-if="errorMessage" class="form-error" role="alert">
      {{ errorMessage }}
    </p>
    <button type="submit" :disabled="isLoading || !token">Reset password</button>
        <p v-if="isLoading">Loading</p>
    </form>

    <footer class="auth-footer">
        <RouterLink to="/login">Login</RouterLink>
    </footer>
  </AuthLayout>
</template>
