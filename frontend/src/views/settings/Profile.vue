<template>
   <div class="row">
      <div class="column">
         <form class="card" @submit.prevent="saveSettings">
            <div class="card-title">
               <h2>{{ $t("settings.profileSettings") }}</h2>
            </div>

            <div class="card-content">
               <p>
                  <label>
                     <input v-model="hideLockedFolders" type="checkbox" />
                     {{ $t("settings.hideLockedFolders") }}
                  </label>
               </p>
               <p>
                  <label>
                     <input v-model="subfoldersInShares" type="checkbox" />
                     {{ $t("settings.subfoldersInShares") }}
                  </label>
               </p>
               <p>
                  <label>
                     <input v-model="dateFormat" type="checkbox" />
                     {{ $t("settings.setDateFormat") }}
                  </label>
               </p>
               <p>
                  <label>
                     <input v-model="keepCreationTimestamp" type="checkbox" />
                     {{ $t("settings.keepCreationTimestamp") }}
                  </label>
               </p>
               <p>
                  <label>
                     <input v-model="popupPreview" type="checkbox" />
                     {{ $t("settings.popupPreview") }}
                  </label>
               </p>

               <p>
                  <label>
                     <input v-model="itemInfoShortcut" type="checkbox" />
                     {{ $t("settings.itemInfoShortcut") }}
                  </label>
               </p>

               <div>
                  <label>
                     <h3>{{ $t("settings.concurrentUploadRequests") }}</h3>
                     <input v-model="concurrentUploadRequests" class="input" type="number" min="1" :max="config.maxConcurrentUploadRequests" required />
                  </label>
               </div>

               <h3>{{ $t("settings.clientSideDecryption") }}</h3>
               <BaseSelect v-model="clientsideDecryptionMethod" :options="clientsideDecryptionMethods" value-type="number" class="input input--halfblock"/>

               <h3>{{ $t("settings.encryptionMethod") }}</h3>
               <BaseSelect v-model="encryptionMethod" :options="encryptionMethods" value-type="number" class="input input--halfblock"/>

               <p><label><input v-model="endToEndEncryption" type="checkbox" /> {{ $t("settings.endToEndEncryption") }}</label></p>

               <h3>{{ $t("settings.language") }}</h3>
               <languages v-model:locale="locale" class="input input--block"></languages>
            </div>

            <div class="card-action">
               <input :value="$t('buttons.update')" class="button button--flat" type="submit" />
            </div>
         </form>
      </div>

      <div class="column profile-security-column">
         <form class="card" @submit.prevent="savePassword">
            <div class="card-title">
               <h2>{{ $t("settings.changePassword") }}</h2>
            </div>

            <div class="card-content">
               <input
                  v-model="currentPassword"
                  :placeholder="$t('settings.currentPassword')"
                  class="input input--block"
                  name="password"
                  type="password"
               />
               <input
                  v-model="password"
                  :class="passwordClass"
                  :placeholder="$t('settings.newPassword')"
                  name="password"
                  type="password"
               />
               <input
                  v-model="passwordConf"
                  :class="passwordClass"
                  :placeholder="$t('settings.newPasswordConfirm')"
                  name="password"
                  type="password"
               />
            </div>

            <div class="card-action">
               <input :value="$t('buttons.update')" :disabled="!canUpdatePassword" class="button button--flat" type="submit" />
            </div>
         </form>

         <TwoFactor v-model:enabled="user.twoFactorEnabled" />
      </div>
   </div>
</template>

<script>
import Languages from "@/components/settings/Languages.vue"
import { updateSettings } from "@/api/user.js"
import router from "@/router/index.js"
import throttle from "lodash.throttle"
import { mapActions, mapState } from "pinia"
import { useMainStore } from "@/stores/mainStore.js"
import { changePassword } from "@/api/auth.js"
import BaseSelect from "@/components/settings/EncryptionMethod.vue"
import TwoFactor from "@/components/settings/TwoFactor.vue"
import axios from "axios"
import { ClientsideDecryptionMethods, encryptionMethods } from "@/utils/constants.js"

export default {
   name: "profile",

   components: {
      BaseSelect,
      TwoFactor,
       Languages
   },

   data() {
      return {
         password: "",
         currentPassword: "",
         passwordConf: "",
         hideLockedFolders: false,
         subfoldersInShares: false,
         dateFormat: false,
         locale: "",
         concurrentUploadRequests: 4,
         encryptionMethod: null,
         endToEndEncryption: false,
         keepCreationTimestamp: false,
         popupPreview: false,
         itemInfoShortcut: false,
         clientsideDecryptionMethod: null
      }
   },

   computed: {
      encryptionMethods() {
         return encryptionMethods
      },
      clientsideDecryptionMethods() {
         return ClientsideDecryptionMethods
      },
      ...mapState(useMainStore, ["user", "settings", "config"]),

      canUpdatePassword() {
         return Boolean(this.currentPassword && this.password && this.passwordConf && this.password === this.passwordConf)
      },

      passwordClass() {
         const baseClass = "input input--block"

         if (this.password === "" && this.passwordConf === "") {
            return baseClass
         }

         if (this.password === this.passwordConf) {
            return `${baseClass} input--green`
         }

         return `${baseClass} input--red`
      }
   },

   created() {
      this.locale = this.settings.locale
      this.hideLockedFolders = this.settings.hideLockedFolders
      this.subfoldersInShares = this.settings.subfoldersInShares
      this.dateFormat = this.settings.dateFormat
      this.concurrentUploadRequests = this.settings.concurrentUploadRequests
      this.encryptionMethod = this.settings.encryptionMethod
      this.endToEndEncryption = this.settings.endToEndEncryption
      this.keepCreationTimestamp = this.settings.keepCreationTimestamp
      this.popupPreview = this.settings.popupPreview
      this.itemInfoShortcut = this.settings.itemInfoShortcut
      this.clientsideDecryptionMethod = this.settings.clientsideDecryptionMethod
   },

   methods: {
      ...mapActions(useMainStore, ["setToken", "updateSettings", "setDeviceId"]),
      savePassword: throttle(async function(event) {
         if (!this.canUpdatePassword) {
            return
         }

         let data = { current_password: this.currentPassword, new_password: this.password }
         let toastId
         try {
            toastId = this.$toast.info(this.$t("toasts.updatingPassword"), {timeout: null})
            await changePassword(data)
            this.currentPassword = ""
            this.password = ""
            this.passwordConf = ""

         } catch(e) {
            this.$toast.dismiss(toastId)
            if (axios.isCancel(e)) return
            throw e
         }
         this.$toast.update(toastId, {
            content: this.$t("toasts.passwordUpdated"),
            options: { type: "success" }
         }, true)

      }, 1000),

      saveSettings: throttle(async function(event) {
         if (this.endToEndEncryption && this.encryptionMethod === 0) {
            this.$toast.error(this.$t("settings.e2eeRequiresEncryption"))
            return
         }
         if (!Number.isInteger(this.concurrentUploadRequests) || this.concurrentUploadRequests < 1 || this.concurrentUploadRequests > this.config.maxConcurrentUploadRequests) {
            this.$toast.error(this.$t("settings.invalidUploadConcurrency", { max: this.config.maxConcurrentUploadRequests }))
            return
         }
         let data = {
            locale: this.locale,
            subfoldersInShares: this.subfoldersInShares,
            hideLockedFolders: this.hideLockedFolders,
            dateFormat: this.dateFormat,
            concurrentUploadRequests: this.concurrentUploadRequests,
            encryptionMethod: this.encryptionMethod,
            endToEndEncryption: this.endToEndEncryption,
            keepCreationTimestamp: this.keepCreationTimestamp,
            popupPreview: this.popupPreview,
            itemInfoShortcut: this.itemInfoShortcut,
            clientsideDecryptionMethod: this.clientsideDecryptionMethod
         }

         await updateSettings(data)
         this.updateSettings(data)

         this.$toast.success(this.$t("settings.settingsUpdated"))
      }, 1000)
   }
}
</script>
<style scoped>
.profile-security-column {
   flex-direction: column;
}
</style>
