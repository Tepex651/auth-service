<script setup lang="ts">
    defineProps({
        title: { type: String, default: '' },
        message: { type: String, required: true },
        error: Boolean,
    })
</script>

<template>
  <div class="auth-feedback" :class="{ 'auth-feedback--error': error }">
    <h1 v-if="title">{{ title }}</h1>
    <p :role="error ? 'alert' : 'status'">{{ message }}</p>
    <footer v-if="$slots.actions" class="auth-footer">
      <slot name="actions" />
    </footer>
  </div>
</template>

<style scoped>
.auth-feedback {
  display: grid;
  gap: 0.5rem;
  max-width: 380px;
  margin-block: 0.75rem;
  padding: 1rem;
  border: 1px solid var(--color-border);
  border-radius: 12px;
}

.auth-feedback--error {
  border-color: #b91c1c;
}

.auth-feedback h1 {
  font-size: 1.5rem;
}

.auth-footer {
  display: flex;
  flex-wrap: wrap;
  gap: 0.25rem 0.75rem;
  justify-content: center;
}
</style>
