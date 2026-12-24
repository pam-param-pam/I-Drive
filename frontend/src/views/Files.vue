<template>
   <div style="height: 100%">
      <breadcrumbs v-if="!searchActive" :folderList="breadcrumbs" base="/files" />
      <errors v-if="itemsError" :error="itemsError" />

      <h4 v-if="!itemsError && searchActive && !itemsLoading">
         {{ $t("files.searchItemsFound", { amount: searchItems.length }) }}
      </h4>
      <FileListing
         ref="listing"
         :headerButtons="headerButtons"
         :minusSize="80"
         @download="download"
         @dragEnter="onDragEnter"
         @dragLeave="onDragLeave"
         @dropUpload="onDropUpload"
         @onOpen="onOpen"
         @onSearchQuery="onSearchQuery"
         @openInNewWindow="openInNewWindow"
         @upload="upload"
         @uploadInput="onUploadInput"
         @onLocateItem="onLocateItem"
      ></FileListing>
      <router-view />
   </div>
</template>

<script>
import { getItems } from "@/api/folder.js"
import { search } from "@/api/search.js"
import { useMainStore } from "@/stores/mainStore.js"
import { mapActions, mapState } from "pinia"
import { scanDataTransfer } from "@/transfers/upload/utils/uploadHelper.js"
import { name } from "@/utils/constants"
import Breadcrumbs from "@/components/listing/Breadcrumbs.vue"
import Errors from "@/components/Errors.vue"
import FileListing from "@/components/FileListing.vue"
import { getUploader } from "@/transfers/upload/Uploader.js"
import axios from "axios"
import { isE2eeZip, resolveItemAction } from "@/utils/common.js"
import { uploadType } from "@/transfers/upload/constants.js"
import { smartDownload } from "@/utils/downloadUtils.js"
import { cancelRequestBySignature } from "@/axios/helper.js"
import buttons from "@/utils/buttons.js"

export default {
   name: "files",

   components: {
      Breadcrumbs,
      Errors,
      FileListing
   },

   props: {
      folderId: {
         type: String,
         required: true
      },
      lockFrom: {
         type: String
      }
   },

   data() {
      return {
         folderList: [],
         dragCounter: 0
      }
   },

   computed: {
      ...mapState(useMainStore, ["itemsLoading", "itemsError", "currentPrompt", "searchItems", "breadcrumbs", "user", "selected", "perms", "selected",
         "currentFolder", "disabledCreation", "getFolderPassword", "selectedCount", "searchActive"]),

      headerButtons() {
         return {
            info: !this.disabledCreation || this.selectedCount > 0,
            upload: this.perms.create && this.currentFolder && !this.searchActive,
            download: this.perms.download && this.selectedCount > 0,
            moveToTrash: this.selectedCount > 0 && this.perms.delete,
            modify: this.selectedCount === 1 && this.perms.modify,
            move: this.selectedCount >= 1 && this.perms.modify,
            share: this.selectedCount === 1 && this.perms.share,
            lock: this.selectedCount === 1 && this.selected[0].isDir === true && this.perms.lock && this.perms.modify,
            locate: this.selectedCount === 1 && this.searchActive,
            search: true,
            advancedSearch: true,
            openInNewWindow: this.selectedCount === 1,
            modifyFile: this.selectedCount === 1 && !this.selected[0].isDir && this.perms.modify
         }
      }
   },

   created() {
      if (this.searchActive) {
         return
      }
      this.setDisabledCreation(false)
      this.fetchFolder()
   },

   watch: {
      "$route"() {
         cancelRequestBySignature("search")
      },
      "$route.params.folderId"() {
         this.fetchFolder()
      }

   },

   methods: {
      ...mapActions(useMainStore, ["setLastFolder", "setItemsLoading", "setItemsError", "setSearchItems", "setCurrentFolderData", "setDisabledCreation",
         "setCurrentFolder", "closeHover", "showHover", "setSearchActive", "setLocateItem", "closeContextMenu"]),

      async onSearchQuery(searchParams) {
         if (this.$route.name !== "Files") return
         try {
            this.setItemsLoading(true)
            this.setSearchActive(true)
            let lockFrom = this.currentFolder?.lockFrom
            let password = this.getFolderPassword(lockFrom)
            let items = await search(searchParams, lockFrom, password)
            this.setSearchItems(items)
         } catch (error) {
            if (axios.isCancel(error)) return
            this.setItemsError(error)
         } finally {
            this.setItemsLoading(false)
         }
      },

      upload() {
         if (typeof window.DataTransferItem !== "undefined" && typeof DataTransferItem.prototype.webkitGetAsEntry !== "undefined") {
            this.showHover("upload")
         } else {
            document.getElementById("upload-input").click()
         }
      },

      async fetchFolder() {
         await this.$refs?.listing?.$refs?.search?.exit()
         this.setItemsError(null)

         if (this.currentFolder?.id === this.folderId && this.items) {
            this.folderList = this.currentFolder.breadcrumbs
         } else {
            try {
               this.setItemsLoading(true)
               let res = await getItems(this.folderId, this.lockFrom)
               this.setCurrentFolderData(res)
            } catch (error) {
               if (axios.isCancel(error)) return
               console.error(error)
               this.setItemsError(error)
            } finally {
               this.setItemsLoading(false)

            }
         }
         //only set title if its not root folder and isn't locked
         if (this.currentFolder?.parent_id && !this.currentFolder.isLocked) {
            document.title = `${this.currentFolder.name} - ` + name
         } else {
            document.title = name
         }
      },

      onDragEnter() {
         if (this.currentPrompt) return
         this.dragCounter++

         // When the user starts dragging an item, put every
         // file on the listing with 50% opacity.
         let items = document.getElementsByClassName("item")

         Array.from(items).forEach((file) => {
            file.style.opacity = 0.5
         })
      },

      onDragLeave() {
         this.dragCounter--
         if (this.dragCounter === 0) {
            this.resetOpacity()
         }
      },

      async download() {
         await smartDownload()
      },

      resetOpacity() {
         let items = document.getElementsByClassName("item")

         Array.from(items).forEach((file) => {
            file.style.opacity = 1
         })
      },

      async onDropUpload(event) {
         if (this.currentPrompt) return

         event.preventDefault()

         this.dragCounter = 0
         this.resetOpacity()

         let dt = event.dataTransfer
         let el = event.target

         if (dt.files.length <= 0) return

         let folderContextId = this.currentFolder.id

         //obtaining parent folder id
         for (let i = 0; i < 5; i++) {
            if (el !== null && !el.classList.contains("item")) {
               el = el.parentElement
            }
         }
         if (el !== null && el.classList.contains("item") && el.dataset.dir === "true") {
            folderContextId = el.dataset.id
         }
         let toastId
         let scanToastTimeout = setTimeout(() => {
            toastId = this.$toast.info(this.$t("toasts.scanningFiles"), { timeout: null })
         }, 500)

         let files

         try {
            files = await scanDataTransfer(dt)
         } finally {
            clearTimeout(scanToastTimeout)
            this.$toast.dismiss(toastId)
         }
         await getUploader().startUploadWithChecks(uploadType.dragAndDropInput, folderContextId, files)
      },

      async onUploadInput(event) {
         this.closeHover()
         let folderContextId = this.currentFolder.id
         await getUploader().startUploadWithChecks(uploadType.browserInput, folderContextId, event.currentTarget.files)
      },

      getNewRoute(item) {
         const action = resolveItemAction(item)

         switch (action) {
            case "dir":
               return { name: "Files", params: { folderId: item.id, lockFrom: item.lockFrom } }
            case "zip":
               return isE2eeZip(item)
                  ? { name: "Preview", params: { ...this.$route.params, fileId: item.id } }
                  : { name: "Zip", params: { folderId: item.parent_id, zipFileId: item.id } }
            case "preview":
               return {name: "Preview", params: { ...this.$route.params, fileId: item.id }}
         }
      },

      openInNewWindow(item) {
         let route = this.getNewRoute(item)
         let url = this.$router.resolve(route).href
         window.open(url, "_blank")
      },

      onOpen(item) {
         // if we are in search mode, and we click to open a folder that we currently are in
         // routing won't work(as its already in that route, so we need to just quit the search)
         if (this.searchActive && item.id === this.currentFolder.id) {
            this.$refs?.listing?.$refs?.search?.exit()
            return
         }
         let route = this.getNewRoute(item)
         //todo i dont remember what i was supposed to fix here lol
         if (item.isLocked === true) {
            let password = this.getFolderPassword(item.lockFrom)
            if (!password) {
               this.showHover({
                  prompt: "FolderPassword",

                  props: { requiredFolderPasswords: [{ id: item.lockFrom, name: item.name }] },
                  confirm: () => {
                     this.$router.replace(route)
                  }
               })
               return
            }
         }

         this.$router.replace(route)
      },
      async onLocateItem(item) {
         let message = this.$t("toasts.locating")
         this.$toast.info(message)

         let parent_id = item.parent_id

         this.setLocateItem(item)
         this.closeContextMenu()

         this.$router.replace({ name: "Files", params: { folderId: parent_id } })
      }
   }
}
</script>
<style scoped>
h4 {
  padding-left: 1em;
}
</style>
