<template>
   <input
      :value="modelValue"
      type="text"
      autocomplete="one-time-code"
      autocapitalize="off"
      :spellcheck="false"
      :maxlength="maxLength"
      :placeholder="placeholder"
      @input="$emit('update:modelValue', $event.target.value)"
   />
</template>

<script setup>
defineProps({
   modelValue: { type: String, default: "" },
   maxLength: { type: Number, default: 32 },
   placeholder: { type: String, required: true }
})
defineEmits(["update:modelValue"])
</script>
