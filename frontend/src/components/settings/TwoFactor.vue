<template>
   <section class="card two-factor">
      <div class="card-title">
         <h2>{{ $t("settings.twoFactor.title") }}</h2>
      </div>

      <div class="card-content">
         <template v-if="!enabled && !enrollment">
            <p>{{ $t("settings.twoFactor.disabled") }}</p>
            <input
               v-model="currentPassword"
               class="input input--block"
               type="password"
               autocomplete="current-password"
               :placeholder="$t('settings.currentPassword')"
            />
            <button class="button button--flat" type="button" :disabled="busy || !currentPassword" @click="startEnrollment">
               {{ $t("settings.twoFactor.enable") }}
            </button>
         </template>

         <template v-else-if="enrollment">
            <p>{{ $t("settings.twoFactor.scanInstructions") }}</p>
            <VueQrcode
               v-if="enrollment.otpauth_uri"
               :value="enrollment.otpauth_uri"
               :options="{ width: 220, margin: 2 }"
            />
            <p v-if="enrollment.secret" class="two-factor-secret">
               <strong>{{ $t("settings.twoFactor.manualKey") }}:</strong>
               <code>{{ enrollment.secret }}</code>
            </p>
            <form @submit.prevent="confirmEnrollment">
               <TwoFactorCodeInput
                  v-model="code"
                  class="input input--block"
                  :max-length="6"
                  :placeholder="$t('settings.twoFactor.code')"
               />
               <div class="two-factor-actions">
                  <button class="button button--flat button--grey" type="button" :disabled="busy" @click="cancelEnrollment">
                     {{ $t("buttons.cancel") }}
                  </button>
                  <button class="button button--flat" type="submit" :disabled="code.length !== 6 || busy">
                     {{ $t("settings.twoFactor.confirm") }}
                  </button>
               </div>
            </form>
         </template>

         <template v-else-if="recoveryCodes.length">
            <p>{{ $t("settings.twoFactor.recoveryCodesWarning") }}</p>
            <div class="recovery-codes-block">
               <pre class="recovery-codes">{{ recoveryCodes.join("\n") }}</pre>
               <button type="button" class="e2ee-copy" :aria-label="$t('settings.twoFactor.copyRecoveryCodes')" :title="$t('settings.twoFactor.copyRecoveryCodes')" @click="copyRecoveryCodes">
                  <i class="material-icons" aria-hidden="true">content_copy</i>
               </button>
            </div>
            <button class="button button--flat recovery-download" type="button" @click="downloadRecoveryCodes">
               <i class="material-icons" aria-hidden="true">file_download</i>
               {{ $t("settings.twoFactor.downloadRecoveryCodes") }}
            </button>
         </template>

         <template v-else>
            <p>{{ $t("settings.twoFactor.enabled") }}</p>
            <input
               v-model="currentPassword"
               class="input input--block"
               type="password"
               autocomplete="current-password"
               :placeholder="$t('settings.currentPassword')"
            />
         </template>
      </div>

      <div v-if="enabled && !enrollment && !recoveryCodes.length" class="card-action">
         <button class="button button--flat button--red" type="button" :disabled="busy || !currentPassword" @click="disable">
            {{ $t("settings.twoFactor.disable") }}
         </button>
      </div>

   </section>
</template>

<script>
import VueQrcode from "@chenfengyuan/vue-qrcode"
import TwoFactorCodeInput from "@/components/TwoFactorCodeInput.vue"
import axios from "axios"
import {
   confirmTwoFactorEnrollment,
   disableTwoFactor,
   enrollTwoFactor
} from "@/api/auth.js"

export default {
   name: "TwoFactor",
   components: { VueQrcode, TwoFactorCodeInput },
   emits: ["update:enabled"],
   props: {
      enabled: {
         type: Boolean,
         default: false
      }
   },
   data() {
      return {
         enrollment: null,
         code: "",
         currentPassword: "",
         busy: false,
         recoveryCodes: []
      }
   },
   methods: {
      async startEnrollment() {
         this.busy = true
         try {
            this.enrollment = await enrollTwoFactor({ current_password: this.currentPassword })
            this.code = ""
         } catch (error) {
            this.$toast.error(this.$t("settings.twoFactor.requestFailed"))
         } finally {
            this.busy = false
         }
      },
      async confirmEnrollment() {
         if (this.code.length !== 6) return
         this.busy = true
         const toastId = this.$toast.info(this.$t("settings.twoFactor.confirmingToast"), { timeout: null })
         try {
            const response = await confirmTwoFactorEnrollment({ code: this.code })
            this.enrollment = null
            this.code = ""
            this.$emit("update:enabled", true)
            this.currentPassword = ""
            this.recoveryCodes = response.recovery_codes || []
            this.$toast.update(toastId, {
               content: this.$t("settings.twoFactor.enabledToast"),
               options: { type: "success", timeout: 3000 }
            }, true)
         } catch (error) {
            this.$toast.dismiss(toastId)
            throw error
         } finally {
            this.busy = false
         }
      },
      cancelEnrollment() {
         this.enrollment = null
         this.code = ""
      },
      async disable() {
         this.busy = true
         try {
            await disableTwoFactor({ current_password: this.currentPassword })
            this.$emit("update:enabled", false)
            this.currentPassword = ""
            this.$toast.success(this.$t("settings.twoFactor.disabledToast"))
         } finally {
            this.busy = false
         }
      },
      async copyRecoveryCodes() {
         await navigator.clipboard.writeText(this.recoveryCodes.join("\n"))
         this.$toast.success(this.$t("buttons.copied"))
      },
      downloadRecoveryCodes() {
         const blob = new Blob([this.recoveryCodes.join("\n") + "\n"], { type: "text/plain;charset=utf-8" })
         const url = URL.createObjectURL(blob)
         const link = document.createElement("a")
         link.href = url
         link.download = "idrive-two-factor-recovery-codes.txt"
         document.body.appendChild(link)
         link.click()
         link.remove()
         URL.revokeObjectURL(url)
         this.recoveryCodes = []
         this.currentPassword = ""
      }
   }
}
</script>

<style scoped>
.two-factor-secret code {
   user-select: all;
   overflow-wrap: anywhere;
}

.two-factor-actions {
   display: flex;
   gap: 0.75rem;
   margin-top: 1rem;
}

.two-factor-actions button:first-child {
   margin-right: auto;
}

.recovery-codes-block {
   display: flex;
   align-items: flex-end;
   gap: 0.75rem;
   padding: 0.9rem 0.75rem;
   border: 1px solid var(--divider, rgba(0, 0, 0, 0.12));
   border-radius: 6px;
   background: var(--surfaceSecondary);
}

.recovery-codes {
   flex: 1;
   min-width: 0;
   padding: 1rem;
   white-space: pre-wrap;
   user-select: all;
   margin: 0;
}

.recovery-download {
   display: inline-flex;
   align-items: center;
   gap: 0.4rem;
   margin-top: 1rem;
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
