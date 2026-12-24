<template>
   <div class="card floating">
      <div class="card-title"><h2>{{ $t("prompts.twoFactorRequired") }}</h2></div>
      <div class="card-content">
         <p>{{ $t("prompts.twoFactorActionRequired") }}</p>
         <TwoFactorCodeInput v-model="code" class="input input--block" :placeholder="$t('login.twoFactorCode')" />
      </div>
      <div class="card-action">
         <button class="button button--flat button--grey" type="button" @click="cancel">{{ $t("buttons.cancel") }}</button>
         <button class="button button--flat" type="button" :disabled="busy || !code.trim()" @click="submit">{{ $t("login.verifyTwoFactor") }}</button>
      </div>
   </div>
</template>

<script>
import { mapActions, mapState } from "pinia"
import { useMainStore } from "@/stores/mainStore.js"
import TwoFactorCodeInput from "@/components/TwoFactorCodeInput.vue"
import throttle from "lodash.throttle"

export default {
   name: "TwoFactorCodePrompt",
   components: { TwoFactorCodeInput },
   data: () => ({ code: "", busy: false }),
   computed: { ...mapState(useMainStore, ["currentPrompt"]) },
   methods: {
      ...mapActions(useMainStore, ["closeHover"]),
      submit: throttle(async function() {
         if (this.busy || !this.code.trim()) return
         this.busy = true
         try {
            await this.currentPrompt.confirm(this.code.trim())
            this.code = ""
         } catch (error) {
            if (error.response?.status !== 429) {
               this.$toast.error(this.$t("login.invalidTwoFactorCode"))
            }
         } finally {
            this.busy = false
         }
      }, 1000, { trailing: false }),
      cancel() {
         this.$toast.error(this.$t("prompts.twoFactorRequired"))
         this.currentPrompt?.cancel?.()
         this.code = ""
         this.closeHover()
      }
   }
}
</script>
