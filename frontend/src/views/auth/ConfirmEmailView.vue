<script setup lang="ts">
    import { onMounted, onUnmounted, ref } from 'vue'
    import { useRoute, useRouter } from 'vue-router'
    import { confirmEmail, isChallengeToken, type ApiError } from '@/api/auth'
    import AuthFeedback from '@/components/AuthFeedback.vue'
    import AuthLayout from '@/components/AuthLayout.vue'

    const route = useRoute()
    const router = useRouter()
    const request = new AbortController()
    const errorMessage = ref('')
    let pending = false

    async function verifyEmail() {
        if (pending) return
        pending = true
        errorMessage.value = ''

        let outcome = 'invalid'
        const token = route.query.token
        try {
            if (typeof token === 'string' && isChallengeToken(token)) {
                await confirmEmail(token, request.signal)
                outcome = 'success'
            }
        } catch (error) {
            if (request.signal.aborted) return
            const { status } = error as Partial<ApiError>
            if (status === undefined || ![400, 404, 422].includes(status)) {
                errorMessage.value = 'Could not confirm your email. Please try again.'
                return
            }
        } finally {
            pending = false
        }

        if (!request.signal.aborted) {
            await router.replace({ name: 'login', query: { email_confirmation: outcome } })
        }
    }

    onMounted(verifyEmail)
    onUnmounted(() => request.abort())
</script>

<template>
  <AuthLayout>
    <AuthFeedback v-if="errorMessage" title="Confirm email" :message="errorMessage" error>
      <template #actions>
        <button type="button" @click="verifyEmail">Try again</button>
        <RouterLink to="/login">Back to sign in</RouterLink>
      </template>
    </AuthFeedback>
    <AuthFeedback v-else title="Confirm email" message="Confirming your email address…" />
  </AuthLayout>
</template>
