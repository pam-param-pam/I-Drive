<template>
   <div id="login">
      <form @submit.prevent.stop="submit">
         <h1>&#8205;{{ text }}&#8205;</h1>
         <div v-if="error" class="wrong">{{ error }}</div>

         <div v-if="twoFactorRequired" class="two-factor-login">
            <TwoFactorCodeInput
               v-model="twoFactorCode"
               :placeholder="$t('login.twoFactorCode')"
               autofocus
            />
            <input
               :disabled="operationInProgress || !twoFactorCode"
               :value="$t('login.verifyTwoFactor')"
               type="submit"
            />
         </div>

         <div v-else-if="qrMode && !createMode" class="qr-container">
            <div v-if="qrSessionId" class="qr-box">
               <VueQrcode
                  :options="{ width: 200, margin: 2}"
                  :value="qrCodeData"
               />
               <h2 v-if="!qrSessionUser" class="qr-instruction">
                  {{ $t("login.QrLoginInfo") }}

               </h2>
               <div v-if="qrSessionUser" class="qr-login-status">
                  <h3>{{ $t("login.QrCheckPhone") }}</h3>
                  <h4>{{ $t("login.QrLoggingInAs", { "user": qrSessionUser }) }}</h4>
               </div>
            </div>
         </div>
         <div v-else>
            <input
               v-model="username"
               :placeholder="$t('login.username')"
               autocapitalize="off"
               autofocus
               type="text"
            />
            <input v-model="password" :placeholder="$t('login.password')" type="password" />
            <input
               v-if="createMode"
               v-model="passwordConfirm"
               :placeholder="$t('login.passwordConfirm')"
               type="password"
            />

            <input :disabled="operationInProgress" :value="buttonText" type="submit" />

         </div>
         <p v-if="!createMode" @click="toggleQRMode()">
            {{ qrMode ? $t("login.loginNormally") : $t("login.loginWithQrCode") }}
         </p>
         <p v-if="signup" @click="toggleMode">
            {{ createMode ? $t("login.loginInstead") : $t("login.createAnAccount") }}
         </p>
      </form>
   </div>
</template>

<script>
import * as auth from "@/utils/auth"
import { baseURL, baseWS, logoURL, name, signup } from "@/utils/constants"
import { useMainStore } from "@/stores/mainStore.js"
import { mapState } from "pinia"
import throttle from "lodash.throttle"
import { isMobile, onceAtATime } from "@/utils/common.js"
import { validateLogin } from "@/utils/auth"
import VueQrcode from "@chenfengyuan/vue-qrcode"
import TwoFactorCodeInput from "@/components/TwoFactorCodeInput.vue"
import { createQrSession } from "@/api/auth.js"

export default {
   name: "login",
   components: { VueQrcode, TwoFactorCodeInput },

   computed: {
      ...mapState(useMainStore, ["user"]),
      signup: () => signup,
      name: () => name,
      logoURL: () => logoURL,
      qrCodeData() {
         return baseURL + `/auth/qrcode/${this.qrSessionId}`
      },
      buttonText() {
         if (this.operationInProgress) {
            return this.createMode
              ? this.$t('login.signingUp')
              : this.$t('login.loggingIn')
         }

         return this.createMode
           ? this.$t('login.signup')
           : this.$t('login.submit')
      }
   },

   data() {
      return {
         operationInProgress: false,
         createMode: false,
         qrMode: false,
         qrSessionId: null,
         qrExpireAt: null,
         qrSessionUser: "",
         twoFactorRequired: false,
         twoFactorCode: "",
         error: "",
         username: "",
         password: "",
         passwordConfirm: "",
         refreshKey1: 0,
         text: "I Drive",
         sentences: [
            ["You look lonely", 5000, 0],
            ["I can fix that", 5000, 0],
            ["I Drive", 20000, 0]
         ],
         currentSentenceIndex: 0,
         typingDelay: 100, // Delay between typing characters (ms)
         erasingDelay: 40 // Delay between erasing characters (ms)
      }
   },

   watch: {
      username() {
         this.error = ""
      },
      password() {
         this.error = ""
      },
      passwordConfirm() {
         this.error = ""
      }
   },

   async mounted() {
      await this.$nextTick()
      this.setBackgroundImage()
      this.throttledResizeHandler = throttle(this.setBackgroundImage, 100)
      window.addEventListener("resize", this.throttledResizeHandler)
      window.addEventListener("visibilitychange", this.visibilityChangeListener)
      await this.refreshQrSession()

      setTimeout(() => {
         this.typeAndErase()
      }, 60000)
   },

   unmounted() {
      window.removeEventListener("resize", this.throttledResizeHandler)
      window.removeEventListener("visibilitychange", this.visibilityChangeListener)
   },

   methods: {
      toggleMode() {
         this.clearTwoFactor()
         this.createMode = !this.createMode
         this.error = ""
      },
      async toggleQRMode() {
         this.clearTwoFactor()
         this.qrMode = !this.qrMode
         this.error = ""
         if (this.qrMode) {
            await this.refreshQrSession()
         }
      },

      clearTwoFactor() {
         this.twoFactorRequired = false
         this.twoFactorCode = ""
         this.password = ""
      },

      loginErrorMessage(error) {
         const response = error.response
         if (!response) return this.$t(error.request ? "errors.connection" : "login.unknownError")
         if (response.status === 429) {
            const seconds = Number.parseFloat(response.headers?.["x-ratelimit-reset-after"] ?? response.headers?.["retry-after"] ?? response.data?.retry_after)
            return Number.isFinite(seconds) && seconds > 0
               ? this.$t("login.tooManyRequests", { seconds: Math.ceil(seconds) })
               : this.$t("errors.rateLimitExceeded")
         }
         const key = response.data?.error
         if (typeof key === "string" && key.startsWith("errors.") && this.$te(key)) return this.$t(key)
         if (response.status === 403) return this.$t("login.notAllowed")
         if (response.status >= 500) return this.$t("login.unexpectedError")
         return this.$t("login.unknownError")
      },

      async refreshQrSession() {
         let now = Math.floor(Date.now() / 1000)

         if (this.qrSessionId && this.qrExpireAt && now < this.qrExpireAt && this.qrMode) return
         this.qrSessionId = null
         this.qrExpireAt = null
         this.qrSessionUser = null

         // Clear any previous timeout
         if (this.qrRefreshTimeout) clearTimeout(this.qrRefreshTimeout)

         // Create new QR session
         let data = await createQrSession()
         this.qrSessionId = data.session_id
         this.qrExpireAt = data.expire_at

         // Close previous socket
         this.closeQrWebsocket()

         // Open new WebSocket
         this.qrSocket = new WebSocket(`${baseWS}/qrcode`, this.qrSessionId)
         this.qrSocket.onmessage = (event) => this.onQRWebSocketMessage(event)
         this.qrSocket.onerror = (error) => {
            this.$toast.error("Failed to open a websocket connection for QR login, report this")
            console.error("QR WebSocket error", error)
         }

         // Calculate delay until next refresh
         let delay = Math.max((this.qrExpireAt - now) * 1000 - 1000, 0)

         // Schedule next refresh only if tab is visible
         const schedule = () => {
            if (!document.hidden) {
               this.qrRefreshTimeout = setTimeout(() => this.refreshQrSession(), delay)
            }
         }

         schedule()
      },
      visibilityChangeListener() {
         if (!document.hidden && this.qrMode) {
            this.refreshQrSession()
         }
      },
      closeQrWebsocket() {
         if (this.qrSocket) this.qrSocket.close()
      },
      async onQRWebSocketMessage(event) {
         const data = JSON.parse(event.data)

         if (data.opcode === 1) {
            this.qrSessionUser = data.user
         } else if (data.opcode === 2) {
            localStorage.setItem("token", data.auth_token)
            localStorage.setItem("device_id", data.device_id)
            await validateLogin()
            this.closeQrWebsocket()
            await this.$router.replace({ path: `/files/${this.user.root}` })
         } else if (data.opcode === 3) {
            this.qrSessionUser = null
         }

      },

      typeAndErase() {
         const currentSentenceData = this.sentences[this.currentSentenceIndex]
         this.typeSentence(currentSentenceData[0], currentSentenceData[1], currentSentenceData[2])
      },

      // Method to type a sentence
      typeSentence(sentence, eraseDelay, nextSentenceDelay) {
         let index = 0
         let typedText = ""

         let minus = 0

         const typeInterval = setInterval(() => {
            // If the current character is a space, set the delay to -this.typingDelay
            if (sentence[index] === " ") {
               typedText += " "
               this.text = typedText
               index++
               minus = this.typingDelay
               return
            }
            minus = 0

            // Otherwise, type the character with a delay
            typedText += sentence[index]
            this.text = typedText
            index++

            // When the sentence is fully typed, stop typing and start erasing
            if (index === sentence.length) {
               clearInterval(typeInterval)
               setTimeout(() => {
                  this.eraseSentence(eraseDelay, nextSentenceDelay)
               }, eraseDelay)
            }
         }, this.typingDelay - minus)
      },

      // Method to erase the current sentence
      eraseSentence(eraseDelay, nextSentenceDelay) {
         let currentText = this.text
         const eraseInterval = setInterval(() => {
            currentText = currentText.slice(0, -1)
            this.text = currentText

            // When the sentence is fully erased, move to the next sentence
            if (currentText === "") {
               clearInterval(eraseInterval)
               this.moveToNextSentence(nextSentenceDelay)
            }
         }, this.erasingDelay)
      },

      // Method to move to the next sentence
      moveToNextSentence(nextSentenceDelay) {
         this.currentSentenceIndex = (this.currentSentenceIndex + 1) % this.sentences.length // Loop through the sentences
         setTimeout(() => {
            this.typeAndErase()
         }, nextSentenceDelay)
      },

      setBackgroundImage() {
         this.refreshKey1++
         let element = document.querySelector("#login")
         let img = new Image()
         let src
         if (isMobile()) {
            src = "img/loginMobile.jpg"
         } else {
            src = "/img/loginDesktop.jpg"
         }
         img.src = src
         img.onload = () => {
            element.style.backgroundImage = "none"
            element.style.backgroundImage = `url('${img.src}')`
         }
      },

      submit: onceAtATime(async function(event) {
         let redirect = this.$route.query.redirect

         if (this.createMode) {
            if (this.password !== this.passwordConfirm) {
               this.error = this.$t("login.passwordsDontMatch")
               return
            }
         }
         this.error = ""
         try {
            this.operationInProgress = true

            if (this.createMode) {
               await auth.signup(this.username, this.password)
            } else {
               const loginData = await auth.login(this.username, this.password, this.twoFactorCode)
               if (loginData?.two_factor_required) {
                  this.twoFactorRequired = true
                  this.twoFactorCode = ""
                  return
               }
               this.clearTwoFactor()
            }
            if (redirect === "" || redirect === undefined || redirect === null) {
               redirect = `/files/${this.user.root}`
            }
            this.closeQrWebsocket()

            await this.$router.replace({ path: redirect })
         } catch (e) {
            if (e.response?.data?.error === "errors.invalidCredentials") this.clearTwoFactor()
            this.error = this.loginErrorMessage(e)
         } finally {
            this.operationInProgress = false
         }
      }, 1000)
   }
}
</script>
<style scoped>
#login {
  background: url('/img/loginPreview.jpg');
}

#login form {
  position: fixed;
  left: 50%;
  transform: translate(-50%, -50%);
  max-width: 16em;
  width: 90%;
}

#login .wrong {
  background: radial-gradient(
    circle,
    rgba(255, 0, 0, 0.6) 30%,
    rgba(255, 0, 0, 0.3) 60%,
    rgba(255, 0, 0, 0) 100%
  );
  color: #fff;
  padding: 0.5em;
  text-align: center;
  animation: 0.2s opac forwards;
}

@keyframes opac {
  0% {
    opacity: 0;
  }
  100% {
    opacity: 1;
  }
}

#login p {
  cursor: pointer;
  text-align: right;
  color: var(--blue);
  font-weight: 500;
  font-size: 0.9rem;
  margin: 0.5rem 0;
}

#login {
  position: fixed;
  top: 0;
  left: 0;
  width: 100%;
  height: 100%;
  background-size: cover;
  background-position: center;
}

#login h1 {
  text-align: center;
  font-size: 2.5em;
  margin: 0.4em 0 0.67em;
  white-space: nowrap;
}

#login input::placeholder {
  color: white;
}

#login input {
  width: 100%;
  padding: 0.7em;
  color: white;
  border-radius: 5px;
  background: rgba(0, 0, 0, 0.1);
}

#login input:disabled {
   opacity: 0.85;
   background: rgba(0, 0, 0, 0.05);
   box-shadow: none;
   cursor: wait !important;
}

#login form {
  top: 65%;
}

#login h1 {
  color: #fc2f99;
  text-shadow: 0 0 10px deeppink,
  0 0 20px deeppink,
  0 0 30px hotpink;
  font-weight: bold;
}

#login input[type='submit'] {
  background-color: rgba(255, 105, 180, 0.7);
  border: none;
  color: white;
  padding: 0.7em;
  font-size: 1em;
  cursor: pointer;
  transition: box-shadow 0.3s ease,
  background-color 0.3s ease;
  box-shadow: 0 0 6px rgba(255, 105, 180, 1);
}

#login input[type='submit']:hover {
  background-color: rgba(255, 105, 180, 0.8);
  box-shadow: 0 0 8px rgba(255, 105, 180, 0.5);
}


/* Change Autocomplete styles in Chrome */
input:-webkit-autofill,
input:-webkit-autofill:hover,
input:-webkit-autofill:focus,
textarea:-webkit-autofill,
textarea:-webkit-autofill:hover,
textarea:-webkit-autofill:focus,
select:-webkit-autofill,
select:-webkit-autofill:hover,
select:-webkit-autofill:focus {
  -webkit-text-fill-color: white;
  transition: background-color 900000s ease-in-out 0s;
  -webkit-box-shadow: 0 0 8px rgba(255, 255, 255, 0.6);
}


.qr-container {
  display: flex;
  flex-direction: column;
  align-items: center;
  margin: 1em 0;
}

.qr-box {
  padding: 1em;
  background: rgba(0, 0, 0, 0.4);
  border-radius: 12px;
  text-align: center;
  -webkit-box-shadow: 0 0 8px rgba(255, 255, 255, 0.6);
}

.qr-info {
  color: white;
  margin-top: 0.5em;
  font-size: 0.9rem;
}

.qr-loading {
  color: white;
  font-style: italic;
  text-align: center;
  padding: 1em;
}


.qr-instruction {
  color: #fff;
  font-size: 0.95rem;
  margin-top: 0.6em;
  line-height: 1.3;
  font-weight: 500;
}

.qr-login-status {
  margin-top: 1em;
  padding: 0.8em;
  background: rgba(0, 0, 0, 0.3);
  border-radius: 10px;
  text-align: center;
  color: #fff;
  -webkit-box-shadow: 0 0 8px rgba(131, 130, 130, 0.6);
}

.qr-login-status h3 {
  margin: 0 0 0.4em 0;
  font-size: 1.1rem;
  color: #fc2f99;
}

.qr-login-status h4 {
  margin: 0;
  font-size: 0.95rem;
  font-weight: 500;
}
</style>
