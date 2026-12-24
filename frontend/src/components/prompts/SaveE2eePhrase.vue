<template>
   <div class="card floating">
      <div class="card-title"><h2>{{ $t("prompts.saveE2eePhrase") }}</h2></div>
      <div class="card-content">
         <p>{{ $t("prompts.saveE2eePhraseWarning") }}</p>
         <div class="e2ee-phrase-block">
            <code>{{ phrase }}</code>
            <button type="button" class="e2ee-copy" :aria-label="$t('prompts.copyE2eePhrase')" :title="$t('prompts.copyE2eePhrase')" @click="copyPhrase">
               <i class="material-icons" aria-hidden="true">content_copy</i>
            </button>
         </div>
         <p><label><input v-model="saved" type="checkbox" /> {{ $t("prompts.iSavedE2eePhrase") }}</label></p>
      </div>
      <div class="card-action">
         <button class="button button--flat button--grey" type="button" @click="cancel">{{ $t("buttons.cancel") }}</button>
         <button class="button button--flat button--red" type="button" :title="$t('prompts.skipE2eePhrase')" :aria-label="$t('prompts.skipE2eePhrase')" @click="skip">{{ $t("buttons.skip") }}</button>
         <button class="button button--flat" type="button" :disabled="!saved" @click="submit">{{ $t("buttons.proceed") }}</button>
      </div>
   </div>
</template>

<script>
import { mapActions, mapState } from "pinia"
import { useMainStore } from "@/stores/mainStore.js"

export default {
   name: "SaveE2eePhrase",
   props: { phrase: { type: String, required: true } },
   data: () => ({ saved: false }),
   computed: { ...mapState(useMainStore, ["currentPrompt"]) },
   methods: {
      ...mapActions(useMainStore, ["closeHover"]),
      async copyPhrase() {
         await navigator.clipboard.writeText(this.phrase)
         this.$toast.success(this.$t("buttons.copied"))
      },
      submit() {
         if (!this.saved) return
         const confirm = this.currentPrompt?.confirm
         this.closeHover()
         confirm?.()
      },
      skip() {
         const skipUpload = this.currentPrompt?.skip
         this.closeHover()
         skipUpload?.()
      },
      cancel() { this.closeHover() }
   }
}
</script>

<style scoped>
.e2ee-phrase-block {
   display: flex;
   align-items: flex-end;
   gap: 0.75rem;
   padding: 0.9rem 0.75rem;
   border: 1px solid var(--divider, rgba(0, 0, 0, 0.12));
   border-radius: 6px;
   background: var(--surfaceSecondary);
}

.e2ee-phrase-block code {
   flex: 1;
   min-width: 0;
   font-size: 0.95rem;
   line-height: 1.6;
   overflow-wrap: anywhere;
   user-select: all;
}

.e2ee-copy {
   flex: none;
   display: grid;
   place-items: center;
   width: 2rem;
   height: 2rem;
   border: 0;
   border-radius: 4px;
   background: transparent;
   color: inherit;
   cursor: pointer;
}

.e2ee-copy:hover,
.e2ee-copy:focus-visible {
   background: var(--surfacePrimary);
}

.e2ee-copy .material-icons {
   font-size: 1.2rem;
}
</style>
