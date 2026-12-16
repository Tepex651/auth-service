<script setup lang="ts">
    import { ref, useId, watch } from 'vue'

    defineProps<{ disabled?: boolean; hasCurrentCertificate?: boolean }>()
    const file = defineModel<File | null>({ required: true })
    const id = useId()
    const input = ref<HTMLInputElement | null>(null)
    const error = ref('')

    function selectFile(event: Event) {
        const target = event.currentTarget as HTMLInputElement
        const selected = target.files?.[0] ?? null
        error.value = selected && (selected.size === 0 || selected.size > 32 * 1024)
            ? 'Choose a PEM file up to 32 KB.'
            : ''
        target.setCustomValidity(error.value)
        file.value = error.value ? null : selected
    }

    function clearFile() {
        if (input.value) {
            input.value.value = ''
            input.value.setCustomValidity('')
        }
        error.value = ''
        file.value = null
    }

    watch(file, value => {
        if (value === null && !error.value) clearFile()
    })
</script>

<template>
  <div class="form-field">
    <label :for="id">CA certificate (optional)</label>
    <input
      :id="id"
      ref="input"
      type="file"
      accept=".pem,.crt,.cer"
      :disabled="disabled"
      :aria-describedby="`${id}-help`"
      @change="selectFile"
    />
    <small v-if="hasCurrentCertificate" :id="`${id}-help`">The current certificate is kept unless you upload a replacement.</small>
    <small v-else :id="`${id}-help`">Upload a PEM file for a private CA. An empty CA setting uses the system trust store.</small>
    <p v-if="error" class="certificate-error" role="alert">{{ error }}</p>
    <button v-if="file || error" type="button" class="clear-file" :disabled="disabled" @click="clearFile">
      Clear selected file
    </button>
  </div>
</template>

<style scoped>
.form-field input,
.form-field label {
  color: inherit;
}

.form-field input {
  background: var(--color-background);
  border-color: var(--color-border-hover);
}

.certificate-error {
  color: light-dark(#b91c1c, #fca5a5);
}

.clear-file {
  align-self: flex-start;
  padding: 0;
  font: inherit;
  color: inherit;
  background: none;
  border: 0;
  text-decoration: underline;
  cursor: pointer;
}
</style>
