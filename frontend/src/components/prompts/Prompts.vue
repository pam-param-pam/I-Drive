<template>
   <div>
      <component
         :is="prompt.prompt"
         v-for="(prompt, index) in prompts"
         v-show="prompt.prompt === currentPromptName"
         :key="index"
         :promptId="prompt.id"
         :ref="prompt.prompt"
         v-bind="prompt.props"
      />

      <div v-show="showOverlay" class="overlay" @click="closeSinglePrompt"></div>
      <div v-show="!showOverlay" @click="closeSinglePrompt"></div>
   </div>
</template>

<script>
import Info from "./Info.vue"
import Delete from "./Delete.vue"
import Rename from "./Rename.vue"
import Move from "./Move.vue"
import NewFolder from "./NewFolder.vue"
import DiscardEditorChanges from "./DiscardEditorChanges.vue"
import Share from "./Share.vue"
import Upload from "./Upload.vue"
import ShareDelete from "./ShareDelete.vue"
import FolderPassword from "@/components/prompts/FolderPassword.vue"
import EditFolderPassword from "@/components/prompts/EditFolderPassword.vue"
import MoveToTrash from "@/components/prompts/MoveToTrash.vue"
import RestoreFromTrash from "@/components/prompts/RestoreFromTrash.vue"
import SearchTunePrompt from "@/components/prompts/SearchTunePrompt.vue"
import NotOptimizedForSmallFiles from "@/components/prompts/NotOptimizedForSmallFiles.vue"
import ResetFolderPassword from "@/components/prompts/ResetFolderPassword.vue"
import { mapActions, mapState } from "pinia"
import { useMainStore } from "@/stores/mainStore.js"
import Sidebar from "@/components/sidebar/Sidebar.vue"
import EditTags from "@/components/prompts/EditTags.vue"
import UploadDestinationWarning from "@/components/prompts/UploadDestinationWarning.vue"
import EditThumbnail from "@/components/prompts/EditThumbnail.vue"
import Moments from "@/components/prompts/Moments.vue"
import EditSubtitles from "@/components/prompts/EditSubtitles.vue"
import { defineAsyncComponent } from "vue"
import AbortAllWarning from "@/components/prompts/AbortTransferWarning.vue"
import NewFile from "@/components/prompts/newFile.vue"
import FixCredential from "@/components/prompts/FixCredential.vue"
import Notifications from "@/components/prompts/Notifications.vue"
import ShareVisits from "@/components/prompts/ShareVisits.vue"
import ShareVisitEvents from "@/components/prompts/ShareVisitEvents.vue"
import SingleNotification from "@/components/prompts/SingleNotification.vue"
import SkipOnboarding from "@/components/prompts/SkipOnboarding.vue"
import SaveE2eePhrase from "@/components/prompts/SaveE2eePhrase.vue"
import UnlockE2eeFile from "@/components/prompts/UnlockE2eeFile.vue"
import TwoFactorCodePrompt from "@/components/prompts/TwoFactorCodePrompt.vue"

export default {
   name: "prompts",

   components: {
      EditShareExpiry: defineAsyncComponent(() => import("./EditShareExpiry.vue")),
      Info,
      Delete,
      MoveToTrash,
      RestoreFromTrash,
      Rename,
      Move,
      Share,
      NewFolder,
      Upload,
      ShareDelete,
      Sidebar,
      DiscardEditorChanges,
      FolderPassword,
      EditFolderPassword,
      SearchTunePrompt,
      NotOptimizedForSmallFiles,
      ResetFolderPassword,
      EditTags,
      UploadDestinationWarning,
      EditThumbnail,
      Moments,
      EditSubtitles,
      AbortAllWarning,
      NewFile,
      FixCredential,
      Notifications,
      ShareVisits,
      ShareVisitEvents,
      SingleNotification,
      SkipOnboarding,
      SaveE2eePhrase,
      UnlockE2eeFile,
      TwoFactorCodePrompt,
      ScanQrCode: defineAsyncComponent(() => import("@/components/prompts/ScanQrCode.vue")),
      FileStats: defineAsyncComponent(() => import("@/components/prompts/FileStats.vue"))
   },
   created() {
      document.addEventListener("keydown", this.keyDown)
   },
   unmounted() {
      document.removeEventListener("keydown", this.keyDown)
   },
   computed: {
      ...mapState(useMainStore, ["currentPrompt", "currentPromptName", "prompts"]),
      showOverlay() {
         return this.currentPrompt !== null && this.currentPromptName !== "more"
      },
   },
   watch: {
      currentPromptName(val) {
         if (this.currentPrompt && !this.isAvailable(val) && this.currentPromptName !== "more") {
            this.$toast.error(this.$t("prompts.failedToLoadPrompt"))
         }
      }
   },
   methods: {
      ...mapActions(useMainStore, ["closeHover"]),
      keyDown(event) {
         if (this.currentPrompt == null) return

         // Esc!
         if (event.code === "Escape") {
            event.stopImmediatePropagation()
            this.closeSinglePrompt()
         }
         // Enter!
         if (event.code === "Enter") {
            event.preventDefault()

            let promptComponent = this.$refs[this.currentPromptName][0]
            if (promptComponent && typeof promptComponent.submit === "function") {
               promptComponent.submit()
            } else {
               console.warn("couldn't find submit method for prompt:")
               console.warn(this.currentPromptName)
            }
         }
      },
      isAvailable(name) {
         if (!name) return false

         const components = this.$options?.components ?? {}
         const lowerName = name.toLowerCase()

         return Object.keys(components)
            .some(key => key.toLowerCase() === lowerName)
      },
      closeSinglePrompt() {
         let promptComponent = this.$refs[this.currentPromptName]
         if (!promptComponent) {
            console.error("PROMPT RESET ERROR: Something gone wrong")
            this.closeHover()
            return
         }
         promptComponent = promptComponent[0]
         if (promptComponent && typeof promptComponent.cancel === "function") {
            promptComponent.cancel()
         } else {
            console.warn("couldn't find cancel method for prompt:")
            console.warn(this.currentPromptName)
            this.closeHover()
         }
      }
   }
}
</script>
