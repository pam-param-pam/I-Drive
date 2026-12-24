<template>
   <div class="card floating">
      <div class="card-title"><h2>{{ $t("prompts.unlockE2eeFile") }}</h2></div>
      <div class="card-content">
         <p class="e2ee-file-name" :title="fileName">{{ fileName }}</p>
         <input v-model="phrase" class="input input--block" type="text" name="e2ee-decryption-phrase" autocomplete="off" autocapitalize="off" :spellcheck="false" :placeholder="$t('prompts.e2eePhrase')" @keyup.enter="submit" />
      </div>
      <div class="card-action">
         <button class="button button--flat button--grey" type="button" @click="cancel">{{ $t("buttons.cancel") }}</button>
         <button class="button button--flat" type="button" :disabled="busy || !phrase.trim()" @click="submit">{{ $t("buttons.openFile") }}</button>
      </div>
   </div>
</template>

<script>
import { mapActions, mapState } from "pinia"
import { useMainStore } from "@/stores/mainStore.js"

export default {
   name: "UnlockE2eeFile",
   props: { fileName: { type: String, required: true } },
   data: () => ({ phrase: "", busy: false }),
   computed: { ...mapState(useMainStore, ["currentPrompt"]) },
   methods: {
      ...mapActions(useMainStore, ["closeHover"]),
      async submit() {
         if (this.busy || !this.phrase.trim()) return
         this.busy = true
         try {
            await this.currentPrompt.confirm(this.phrase)
            this.phrase = ""
            this.closeHover()
         } catch (error) {
            this.$toast.error(error.message || String(error))
         } finally {
            this.busy = false
         }
      },
      cancel() {
         this.phrase = ""
         this.currentPrompt?.cancel?.()
         this.closeHover()
      }
   }
}
</script>

<style scoped>
.e2ee-file-name {
   overflow: hidden;
   text-overflow: ellipsis;
   white-space: nowrap;
}
</style>
