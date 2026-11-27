<script setup>
    import { onMounted, onUnmounted, ref } from 'vue'
    import { useRouter } from 'vue-router'
    import { getMe } from '@/api/auth.js'
    import AuthLayout from '@/components/AuthLayout.vue'

    const router = useRouter()
    const profile = ref(null)
    const errorMessage = ref('')
    const request = new AbortController()

    onMounted(async () => {
        try {
            profile.value = await getMe(request.signal)
        } catch (error) {
            if (request.signal.aborted) return

            if (error.status === 401) {
                await router.replace('/login')
                return
            }

            errorMessage.value = error.message
        }
    })

    onUnmounted(() => request.abort())
</script>

<template>
  <AuthLayout>
    <header class="auth-header">
      <h1>Your profile</h1>
    </header>

    <dl v-if="profile">
      <dt>Username</dt>
      <dd>{{ profile.username }}</dd>
      <dt>Email</dt>
      <dd>{{ profile.email }}</dd>
    </dl>
    <p v-else-if="errorMessage" class="form-error" role="alert">{{ errorMessage }}</p>
    <p v-else role="status">Loading profile…</p>
  </AuthLayout>
</template>
