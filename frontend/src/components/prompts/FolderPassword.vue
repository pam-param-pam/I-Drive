<template>
   <div class="card floating">
      <div class="card-title">
         <h2 v-if="!isInShareContext">{{ $t("prompts.unlockFolder") }}</h2>
         <h2 v-else>{{ $t("prompts.unlockShare") }}</h2>

      </div>

      <div class="card-content">
         <p v-if="!isInShareContext">
            {{ $t("prompts.enterFolderPassword") }} <code>{{ folder?.name }}</code>
         </p>
         <p v-else>
            {{ $t("prompts.enterSharePassword") }} <code>{{ folder?.name }}</code>
         </p>
         <input v-focus v-model.trim="password" class="input input--block" type="text" />
         <button
            v-if="!isInShareContext && perms?.resetLock"
            :aria-label="$t('buttons.forgotFolderPassword')"
            :title="$t('buttons.forgotFolderPassword')"
            class="button button--small button--text-blue"
            @click="forgotPassword()"
         >
            {{ $t("buttons.forgotFolderPassword") }}
         </button>
      </div>

      <div class="card-action">
         <button
            :aria-label="$t('buttons.cancel')"
            :title="$t('buttons.cancel')"
            class="button button--flat button--grey"
            @click="cancel()"
         >
            {{ $t("buttons.cancel") }}
         </button>
         <button
            :aria-label="$t('buttons.submit')"
            :title="$t('buttons.submit')"
            class="button button--flat"
            type="submit"
            @click="submit()"
         >
            {{ $t("buttons.unlock") }}
         </button>
      </div>
   </div>
</template>

<script>
import throttle from "lodash.throttle"
import { mapActions, mapState } from "pinia"
import { useMainStore } from "@/stores/mainStore.js"
import { isSharePasswordCorrect } from "@/api/share.js"
import { fetchFolderLockAccess } from "@/api/item.js"

export default {
   name: "FolderPassword",

   data() {
      return {
         password: "",
         remainingFolderLockFromIds: []
      }
   },

   props: {
      requiredFolderPasswords: {
         type: Array,
         default: () => []
      },
      isInShareContext: {
         type: Boolean,
         default: false
      },
      promptId: String

   },
   mounted() {
      this.reCheckFolderIds()
   },
   computed: {
      ...mapState(useMainStore, ["currentPrompt", "perms"]),
      folder() {
         return this.remainingFolderLockFromIds[0]
      },
      isActive() {
         return this.currentPrompt?.id === this.promptId
      }
   },
   watch: {
      async isActive() {
         this.reCheckFolderIds()
      }
   },

   methods: {
      ...mapActions(useMainStore, ["closeHover", "setFolderPassword", "showHover", "getFolderPassword"]),
      reCheckFolderIds() {
         this.remainingFolderLockFromIds = this.requiredFolderPasswords.filter(folder => {
            const pwd = this.getFolderPassword(folder.id)
            return !pwd
         })
         if (this.remainingFolderLockFromIds.length === 0) {
            this.finishAndShowAnotherPrompt()
         }
      },
      submit: throttle(async function(event) {
         if (this.isInShareContext) {
            if ((await isSharePasswordCorrect(this.folder.id, this.password)) === true) {
               this.setFolderPassword({ folderId: this.folder.id, password: this.password })
               this.finishAndShowAnotherPrompt()
            }
         } else {
            let verified = await fetchFolderLockAccess(this.folder.id, this.password)
            if (verified) {
               this.setFolderPassword({ folderId: verified.lockFrom, password: this.password, eventKey: verified.eventKey })
               this.finishAndShowAnotherPrompt()
            }
         }
      }, 1000),

      cancel() {
         this.$toast.error(this.$t("toasts.passwordIsRequired"))

         // Call the callback supplied during showHover()
         if (this.currentPrompt && typeof this.currentPrompt.cancel === "function") {
            this.currentPrompt.cancel()
         }

         this.closeHover()
      },

      finishAndShowAnotherPrompt() {
         this.remainingFolderLockFromIds.shift()

         if (this.remainingFolderLockFromIds.length === 0) {
            let confirmFunc = this.currentPrompt?.confirm
            this.closeHover()
            if (confirmFunc) confirmFunc()
         } else {
            let confirm = this.currentPrompt.confirm
            let cancel = this.currentPrompt.cancel

            this.closeHover()
            this.$nextTick(() => {
               this.showHover({
                  prompt: "FolderPassword",
                  props: { requiredFolderPasswords: this.remainingFolderLockFromIds },
                  confirm: confirm,
                  cancel: cancel
               })
            })
         }
      },

      onPasswordReset() {
         this.finishAndShowAnotherPrompt()
      },

      forgotPassword() {
         this.showHover({
            prompt: "ResetFolderPassword",
            props: { folderId: this.folder.id, lockFrom: this.folder.lockFrom },

            confirm: () => {
               this.onPasswordReset()
            }
         })
      }
   }
}
</script>

<style scoped>
.button--small {
  font-size: 0.875rem;
  padding: 0.5rem 1rem;
  border: none;
  background: none;
  color: #3a96f6;
}

.button--small:hover {
  text-decoration: underline;
  background: none;
}
</style>
