<template>
   <form class="card floating" @submit.prevent="submit">
      <div class="card-title"><h2>Edit Share Expiry</h2></div>
      <div class="card-content">
         <p>{{ $t("prompts.shareDuration") }}</p>
         <div class="input-group input">
            <input v-focus v-model.number="value" min="0.000001" max="2147483647" step="any" required type="number" :aria-label="$t('prompts.shareDuration')" />
            <select v-model="unit" class="right" :aria-label="$t('time.unit')">
               <option value="minutes">{{ $t("time.minutes") }}</option>
               <option value="hours">{{ $t("time.hours") }}</option>
               <option value="days">{{ $t("time.days") }}</option>
            </select>
         </div>
      </div>
      <div class="card-action">
         <button type="button" class="button button--flat button--grey" @click="closeHover()">{{ $t("buttons.cancel") }}</button>
         <button type="submit" class="button button--flat" :disabled="saving || !validDuration">{{ $t("buttons.save") }}</button>
      </div>
   </form>
</template>

<script>
import { mapActions, mapState } from "pinia"
import { useMainStore } from "@/stores/mainStore.js"
import { updateShareExpiry } from "@/api/share.js"

export default {
   props: { share: { type: Object, required: true } },
   data() {
      const minutes = Math.max(1, Math.round((new Date(this.share.expire).getTime() - Date.now()) / 60000))
      const unit = minutes >= 1440 ? "days" : minutes >= 60 ? "hours" : "minutes"
      const divisor = unit === "days" ? 1440 : unit === "hours" ? 60 : 1
      return { value: Number((minutes / divisor).toFixed(2)), unit, saving: false }
   },
   computed: {
      ...mapState(useMainStore, ["currentPrompt"]),
      durationMinutes() {
         const multiplier = this.unit === "days" ? 1440 : this.unit === "hours" ? 60 : 1
         return Math.round(this.value * multiplier)
      },
      validDuration() {
         return Number.isFinite(this.value) && this.value > 0 && this.durationMinutes >= 1
      }
   },
   methods: {
      ...mapActions(useMainStore, ["closeHover"]),
      async submit() {
         if (this.saving || !this.validDuration) return
         this.saving = true
         try {
            const result = await updateShareExpiry(this.share.token, { value: this.durationMinutes, unit: "minutes" })
            if (this.currentPrompt.confirm) this.currentPrompt.confirm(result.expire)
            this.closeHover()
         } finally {
            this.saving = false
         }
      }
   }
}
</script>

<style scoped>
.input-group {
   display: flex;
   align-items: stretch;
}

.input-group input,
.input-group select {
   border: none;
   background: transparent;
   color: inherit;
}

.input-group input {
   flex: 1;
   min-width: 0;
   width: 0;
}

.input-group select {
   flex: 0 0 auto;
   background: var(--surfaceSecondary);
   color: var(--textPrimary);
}

.input-group option {
   background: var(--surfaceSecondary);
   color: var(--textPrimary);
}
</style>
