<template>
   <h4 v-if="shareState === 'error'" class="listing-notice">{{ $t("share.shareNotFound") }}</h4>

   <h4 v-if="shareState === 'success'" class="listing-notice">
      {{ $t("share.info", { expiry: humanTime(expiry) }) }}
   </h4>

   <breadcrumbs v-if="shareState === 'success'" :base="'/share/' + token" :folderList="folderList" :showRoot="true"/>
   <errors v-if="itemsError" :error="itemsError" />

   <FileListing
      ref="listing"
      :headerButtons="headerButtons"
      :readonly="true"
      :minusSize="150"
      @copyFileShareUrl="copyFileShareUrl"
      @download="download"
      @onOpen="onOpen"
      @openInNewWindow="openInNewWindow"
   ></FileListing>
   <router-view />

</template>

<script>
import { createShareZIP, getShare } from "@/api/share.js"
import { useMainStore } from "@/stores/mainStore.js"
import { mapActions, mapState } from "pinia"
import Breadcrumbs from "@/components/listing/Breadcrumbs.vue"
import Errors from "@/components/Errors.vue"
import FileListing from "@/components/FileListing.vue"
import { humanTime, isE2eeZip, resolveItemAction } from "../utils/common.js"
import { useWebSocketStore } from "@/stores/websocketStore.js"
import { baseWS } from "@/utils/constants.js"
import { getDownloader } from "@/transfers/downloads/Downloader.js"
import { smartDownload } from "@/utils/downloadUtils.js"
import buttons from "@/utils/buttons.js"
import { registerFileConfigResolver } from "@/utils/serviceWorkerUtils.js"

export default {
   name: "files",

   components: {
      Errors,
      FileListing,
      Breadcrumbs
   },

   props: {
      token: {
         type: String,
         required: true
      },
      folderId: {
         type: String
      }
   },

   data() {
      return {
         folderList: [],
         expiry: null,
         shareObj: {},
         shareState: "fetching",
         loading: false,
         error: null,
         unregisterFileConfigResolver: null
      }
   },

   computed: {
      ...mapState(useMainStore, ["itemsLoading", "itemsError", "selected", "disabledCreation", "selectedCount"]),

      headerButtons() {
         return {
            download: this.selectedCount > 0,
            info: this.selectedCount > 0,
            openInNewWindow: this.selectedCount === 1,
            copyShare: this.selectedCount === 1 && !this.selected[0].isDir && !this.selected[0].end_to_end_encryption
         }
      }
   },

   created() {
      document.title = "share"

      this.unregisterFileConfigResolver = registerFileConfigResolver(fileId => this.resolveShareFileConfig(fileId))
      this.setDisabledCreation(true)
      this.fetchShare()
      this.startWebsocket()
   },
   unmounted(){
      this.unregisterFileConfigResolver?.()
      this.disconnect("share")
   },
   watch: {
      '$route.params.folderId'() {
         this.fetchShare()
      }
   },

   methods: {
      humanTime,
      ...mapActions(useMainStore, ["setItemsLoading", "setItemsError", "setDisabledCreation", "setItems", "setLastFolder", "updateItem"]),
      ...mapActions(useWebSocketStore, ["connect", "send", "disconnect", "send"]),
      async resolveShareFileConfig(fileId) {
         const response = await getShare(this.token, this.folderId)
         const file = response.share.find(item => String(item.id) === String(fileId))

         if (!file) {
            throw new Error(`File ${fileId} is not available in this share`)
         }

         this.updateItem(file)
         return file
      },
      startWebsocket() {
         this.connect("share", baseWS + "/share", this.token)
      },

      async download() {
         await smartDownload({shareToken: this.token})
      },

      getNewRoute(item) {
         const action = resolveItemAction(item)

         switch (action) {
            case "dir":
               this.setLastFolder(item)
               return { name: "Share", params: { ...this.$route.params, folderId: item.id }}
            case "zip":
               if (isE2eeZip(item)) return { name: "SharePreview", params: { ...this.$route.params, fileId: item.id } }
               return { name: "ShareZip", params: {
                  token: this.token,
                  folderId: this.folderId || "root",
                  zipFileId: item.id
               } }
            case "preview":
               return {name: "SharePreview", params: { ...this.$route.params, fileId: item.id }}
         }
      },

      openInNewWindow(item) {
         let route = this.getNewRoute(item)
         let url = this.$router.resolve(route).href
         window.open(url, "_blank")
      },

      onOpen(item) {
         let route = this.getNewRoute(item)
         this.$router.replace(route)
      },

      copyFileShareUrl() {
         const file = this.selected[0]
         if (!file || file.end_to_end_encryption) return
         const url = file.download_url + "&inline=True"
         navigator.clipboard.writeText(url)
         this.$toast.success(this.$t("toasts.linkCopied"))
      },

      async fetchShare() {
         this.setItemsError(null)
         try {
            this.setItemsLoading(true)
            let res = await getShare(this.token, this.folderId)

            this.shareObj = res
            this.folderList = res.breadcrumbs
            this.expiry = res.expiry
            this.id = res.id

            this.setItems(res.share)
            this.shareState = "success"
         } catch (e) {
            this.shareState = "error"
            this.setItemsError(e)
         } finally {
            this.setItemsLoading(false)
         }
      }

   }
}
</script>
