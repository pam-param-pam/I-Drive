<template>
   <div
      id="previewer"
      v-touch:swipe.left="onSwipeLeft"
      v-touch:swipe.right="onSwipeRight"
      v-touch:swipe.top="onSwipeTop"
      v-touch:swipe.bottom="onSwipeBottom"
      @mousemove="toggleNavigation"
      @touchstart="toggleNavigation"
   >
      <header-bar :showLogo="false">
         <action :label="$t('buttons.close')" icon="close" @action="close" />
         <title v-if="file">{{ file?.name }}</title>
         <title v-else></title>

         <template #actions>
            <action
               v-if="headerButtons.toggleImageFullSize && file?.type === 'Image' && file?.thumbnail_url"
               :icon="imageFullSize ? 'fullscreen_exit' : 'fullscreen'"
               :label="$t('buttons.toggleSize')"
               @action="imageFullSize = !imageFullSize"
            />
            <action
              v-if="headerButtons.showMoments && !file?.end_to_end_encryption && file?.type === 'Video' && notEmpty"
               :disabled="disabledMoments"
               :label="$t('buttons.moments')"
               icon="bookmarks"
               @action="showMoments"
            />
            <action
              v-if="headerButtons.rename"
               :disabled="loading || error"
               :label="$t('buttons.rename')"
               icon="mode_edit"
               @action="rename"
            />
            <action
              v-if="headerButtons.delete"
               id="delete-button"
               :disabled="loading || error"
               :label="$t('buttons.moveToTrash')"
               icon="delete"
               @action="moveToTrash"
            />
            <action
              v-if="headerButtons.download"
               :disabled="loading || (error && !e2eePdfTooBig)"
               :label="$t('buttons.download')"
               icon="file_download"
               @action="download"
            />
            <action
               v-if="headerButtons.download"
               :disabled="loading || error"
               :label="$t('buttons.info')"
               icon="info"
               show="info" />
         </template>
      </header-bar>

      <loading-spinner v-if="loading || e2eePending" :loading="loading || e2eePending" :show-text="false"/>

      <template v-else>
         <div class="preview">
            <errors v-if="error" :error="error" :simple="false" @close="close" />

            <VideoPreview
              v-else-if="previewerType === 'video'"
              ref="videoPreview"
              :src="fileSrcUrl"
              :file="file"
              :subtitles="subtitles"
              :mediaPosition="mediaPosition"
              :thumbSrc="thumbSrcUrl"
              @previewEvent="onPreviewEvent"
              @error="onPreviewError"
            />

            <EditorPreview
              v-else-if="previewerType === 'editor'"
              :src="fileSrcUrl"
              :file="file"
              :readonly="readonly || file?.end_to_end_encryption"
              @previewEvent="onPreviewEvent"
              @error="onPreviewError"
            />

            <ImagePreview
              v-else-if="previewerType === 'image'"
              :src="fileSrcUrl"
              :thumbSrc="thumbSrcUrl"
              :imageFullSize="imageFullSize"
              @previewEvent="onPreviewEvent"
              @error="onPreviewError"
            />

            <AudioPreview
              v-else-if="previewerType === 'audio'"
              :src="fileSrcUrl"
              :thumbSrc="thumbSrcUrl"
              :file="file"
              :mediaPosition="mediaPosition"
              @previewEvent="onPreviewEvent"
              @error="onPreviewError"
            />

            <PdfPreview
              v-else-if="previewerType === 'pdf'"
              :src="file?.end_to_end_encryption ? fileSrcUrl : decryptedFileSrcUrl"
              :file="file"
              @previewEvent="onPreviewEvent"
              @error="onPreviewError"
            />

            <OfficePreview
              v-else-if="previewerType === 'office'"
              :src="fileSrcUrl"
              :file="file"
              @previewEvent="onPreviewEvent"
              @error="onPreviewError"
            />
            <EbookPreview
               v-else-if="previewerType === 'ebook'"
               :src="fileSrcUrl"
               :file="file"
               @error="onPreviewError"
            />
            <div v-else-if="file" class="info">
               <div class="title">
                  <i class="material-icons">feedback</i>
                  {{ $t("files.noPreview") }}
               </div>
               <p v-if="e2eeZip" class="description">{{ $t("errors.e2eeZipCannotOpen") }}</p>
               <div>
                  <button v-if="canOpenZipArchive" class="button button--flat" type="button" @click="openZipArchive">
                     <i class="material-icons">folder_open</i>{{ $t("buttons.openZipArchiveViewer") }}
                  </button>
                  <a v-if="!e2eeZip && file?.type === 'Other' && sizeAllowedForEditor" class="button button--flat" target="_blank" @click="openEditor">
                     <div>
                        <i class="material-icons">edit</i>{{ $t("buttons.openEditor") }}
                     </div>
                  </a>
                  <a :href="file?.end_to_end_encryption ? undefined : file?.download_url" class="button button--flat" download target="_blank" @click="file?.end_to_end_encryption ? download() : null">
                     <div>
                        <i class="material-icons">file_download</i>{{ $t("buttons.download") }}
                     </div>
                  </a>
                  <a v-if="!file?.end_to_end_encryption && !canOpenZipArchive" :href="fileSrcUrl" class="button button--flat" target="_blank">
                     <div>
                        <i class="material-icons">open_in_new</i>{{ $t("buttons.openFile") }}
                     </div>
                  </a>
               </div>
            </div>

         </div>
      </template>

      <button
         :aria-label="$t('buttons.previous')"
         :class="{ hidden: previewerType === 'ebook' || !hasPrevious || !showNav }"
         :title="$t('buttons.previous')"
         @click="prev"
         @mouseleave="hoverNav = false"
         @mouseover="hoverNav = true"
      >
         <i class="material-icons">chevron_left</i>
      </button>
      <button
         :aria-label="$t('buttons.next')"
         :class="{ hidden: previewerType === 'ebook' || !hasNext || !showNav }"
         :title="$t('buttons.next')"
         @click="next"
         @mouseleave="hoverNav = false"
         @mouseover="hoverNav = true"
      >
         <i class="material-icons">chevron_right</i>
      </button>
   </div>
</template>

<script>
import throttle from "lodash.throttle"
import HeaderBar from "@/components/header/HeaderBar.vue"
import Action from "@/components/header/Action.vue"
import { useMainStore } from "@/stores/mainStore.js"
import { mapActions, mapState } from "pinia"
import { defineAsyncComponent } from "vue"
import Errors from "@/components/Errors.vue"
import { ClientsideDecryptionMethod, PreviewEvent } from "@/utils/constants.js"
import VideoPreview from "@/views/preview/displayComponents/VideoPreview.vue"
import AudioPreview from "@/views/preview/displayComponents/AudioPreview.vue"
import PdfPreview from "@/views/preview/displayComponents/PdfPreview.vue"
import ImagePreview from "@/views/preview/displayComponents/ImagePreview.vue"
import loadingSpinner from "@/components/loadingSpinner.vue"
import { registerFileConfigsInServiceWorker } from "@/utils/serviceWorkerUtils.js"
import { smartDownload } from "@/utils/downloadUtils.js"
import { E2eeDecryptionRequiredError, requestE2eeUnlock } from "@/utils/crypto/e2ee.js"
import { isE2eeZip } from "@/utils/common.js"

export default {
   name: "CorePreview",

   emits: ["PreviewEvent", "close"],

   components: {
      loadingSpinner,
      Errors,
      HeaderBar,
      Action,
      VideoPreview,
      ImagePreview,
      AudioPreview,
      PdfPreview,
      EditorPreview: defineAsyncComponent(() =>
        import("@/views/preview/displayComponents/EditorPreview.vue")
      ),
      OfficePreview: defineAsyncComponent(() =>
         import("@/views/preview/displayComponents/OfficePreview.vue")
      ),
      EbookPreview: defineAsyncComponent(() =>
         import("@/views/preview/displayComponents/EbookPreview.vue")
      ),
   },

   props: {
      file: {
         required: true
      },
      headerButtons: {
         required: true,
      },
      useSW: {
         required: false,
         default: false,
      },
      subtitles: {
         required: false,
      },
      mediaPosition: {
         required: false,
      },
      readonly: {
         required: false,
         default: false,
      }
   },

   data() {
      return {
         error: null,
         e2eePending: false,
         fullSize: false,
         showNav: true,
         navTimeout: null,
         hoverNav: false,

         isVideoFullscreen: false,

         prefetchTimeout: null,

         disabledMoments: true,

         imageFullSize: false,

         isFullscreen: false,
         isEditorClean: true,
      }
   },
   watch: {
      file: {
         async handler() {
           await this.handleFileChange(false)
         }
      }
   },
   async created() {
      await this.handleFileChange(true)
   },
   computed: {
       ...mapState(useMainStore, ["itemsLoading", "sortedItems", "selected", "currentFolder", "currentPrompt", "swActive", "settings"]),
      loading() {
        return this.itemsLoading
      },
      e2eePdfTooBig() {
         return this.error?.details === "errors.e2eePdfTooBig"
      },
      e2eeZip() {
         return isE2eeZip(this.file)
      },
      canOpenZipArchive() {
         return this.file?.extension?.toLowerCase() === ".zip"
            && !this.file.end_to_end_encryption
            && (this.$route.name === "Preview" || this.$route.name === "SharePreview")
      },
      previewerType() {
         if (!this.file) return null
         if (this.e2eeZip) return "unknown"

         if (this.file.type === "Video" && this.notEmpty) return "video"

         if ((this.file.type === "Image" || (this.file.type === "Raw image" && this.file.thumbnail_url)) && this.notEmpty) return "image"

         if ((this.file.type === "Audio") && this.notEmpty) return "audio"

         if ((this.file.name?.endsWith(".pdf") && this.notEmpty)) return "pdf"

         if ((this.file.name?.endsWith(".docx")) && this.notEmpty) return "office"

         if (this.file.type === "Ebook" && /\.(epub|mobi|azw3?|fb2)$/i.test(this.file.name ?? "") && this.notEmpty) return "ebook"

         if ((this.file.type === "Code" || this.file.type === "Text" || this.file.type === "Database") && this.sizeAllowedForEditor) return "editor"

         return "unknown"
      },
      notEmpty() {
         return this.file?.size > 0
      },
      sizeAllowedForEditor() {
        return this.file?.size < 2 * 1024 * 1024
      },
      thumbSrcUrl() {
         return this.file?.thumbnail_url
      },
      fileSrcUrl() {
         return this.getFileSrcURL(this.file)
      },
      decryptedFileSrcUrl() {
         return this.file?.download_url
      },
      currentIndex() {
         if (this.files && this.file) {
            return this.files.findIndex((item) => item.id === this.file.id)
         }
         return -1
      },
      files() {
         let files = []

         if (this.sortedItems != null) {
            this.sortedItems.forEach((item) => {
               if (!item.isDir && item.type !== "text" && item.type !== "application") {
                  files.push(item)
               }
            })
         }

         return files
      },
      hasNext() {
         return this.currentIndex < this.files.length - 1 // list starts at 0 lul
      },
      hasPrevious() {
         return this.files.length > 1 && this.currentIndex > 0
      },
      disableSwipe() {
         return this.previewerType === "image" || this.previewerType === "editor" || this.previewerType === "ebook"
      }
   },

   async mounted() {
      document.addEventListener("keydown", this.key)
   },

   unmounted() {
      document.removeEventListener("keydown", this.key)
   },

   methods: {
      openZipArchive() {
         if (!this.canOpenZipArchive) return
         const shared = this.$route.name === "SharePreview"
         this.$router.push({
            name: shared ? "ShareZip" : "Zip",
            params: {
               ...(shared ? { token: this.$route.params.token } : {}),
               folderId: shared ? (this.$route.params.folderId || "root") : this.file.parent_id,
               zipFileId: this.file.id
            }
         })
      },
      ...mapActions(useMainStore, ["updateItem", "setLastFile", "addSelected", "showHover", "resetSelected"]),

      getFileSrcURL(file) {
         if (this.useSW) {
            if (!this.swActive) return null
            const backendDecryptNormal = file?.end_to_end_encryption &&
               this.settings?.clientsideDecryptionMethod === ClientsideDecryptionMethod.NO_DECRYPTION
            return `/raw-file/${file?.id}${backendDecryptNormal ? "?normalDecryption=server" : ""}`
         }

         return file?.download_url
      },
      openEditor() {
         const itemCopy = { ...this.file }
         itemCopy.type = "Text"
         this.updateItem(itemCopy)
      },
      async handleFileChange() {
         if (this.e2eePending) return
         this.setError(null)
         if (this.file?.end_to_end_encryption && !this.e2eeZip && !this.error) {
            const fileToUnlock = this.file
            this.e2eePending = true
            try {
               await requestE2eeUnlock(fileToUnlock)
            } catch (error) {
               if (this.file?.id === fileToUnlock.id) {
                  this.setError(error instanceof E2eeDecryptionRequiredError
                     ? { code: 423, details: "errors.e2eeDecryptionRequiredDetails" }
                     : { code: 999, details: error.message || String(error) })
               }
            } finally {
               this.e2eePending = false
            }
            if (this.file?.id !== fileToUnlock.id) return this.handleFileChange()
         }
         if (!this.loading && !this.file) {
            this.setError({code: 404, details: "File not found"})
         }
         if (
            this.file &&
            (this.file.type === "Video" || this.file.type === "Audio") &&
            this.useSW &&
            !globalThis.isSecureContext
         ) {
            this.setError({
               code: 999,
               error: "errors.clientError",
               details: "Media preview with client-side decryption requires a secure browser context. Open the application over HTTPS or use a trusted local origin."
            })
         }
         if (this.file && !this.error) {
            this.onPreviewEvent({type: PreviewEvent.OPEN, payload: {}})
         }
         this.setLastFile(this.file)
         this.resetSelected()
         this.addSelected(this.file)
      },
      onPreviewError(error) {
         console.log(error)
        this.setError(error)
      },
      setError(value) {
         this.error = value
      },
      onPreviewEvent({type, payload}) {
         if (type === PreviewEvent.MEDIA_LOADED) {
            this.disabledMoments = false
         } else if (type === PreviewEvent.FULLSCREEN_CHANGE) {
            this.isVideoFullscreen = payload.is_fullscreen
         } else if (type === PreviewEvent.EDITOR_CLEAN_CHANGE) {
            this.isEditorClean = payload.is_clean
         }
         this.$emit("PreviewEvent", {type, payload})
      },

      moveToTrash() {
         this.showHover({
            prompt: "moveToTrash",
            confirm: () => {
               this.close()
            }
         })
      },

      showMoments() {
         let videoRef = this.$refs.videoPreview.getVideo()
         if (!videoRef) {
            this.$toast.error(this.$t("toasts.playVideoFirst"))
            return
         }
         videoRef.pause()

         this.showHover({
            prompt: "moments",
            props: { video: videoRef }

         })
      },
      rename() {
         if (!this.isEditorClean) {
            this.$toast.error(this.$t("toasts.saveFileFirst"))
            return
         }
         this.showHover({
            prompt: "rename"
         })
      },

      async download() {
         await smartDownload({ useSW: this.useSW })
      },

      prev() {
         if (this.isVideoFullscreen) return
         this.hoverNav = false
         if (!this.hasPrevious) return

         this.prefetch()

         const previousFile = this.files[this.currentIndex - 1]

         this.$router.replace({
            name: this.$route.name,
            params: {
               ...this.$route.params,
               fileId: previousFile.id
            }
         })
      },

      next() {
         if (this.isVideoFullscreen) return
         this.hoverNav = false
         if (!this.hasNext) return

         this.prefetch()
         const nextFile = this.files[this.currentIndex + 1]

         this.$router.replace({
            name: this.$route.name,
            params: {
               ...this.$route.params,
               fileId: nextFile.id
            }
         })
      },
      onSwipeLeft(event) {
         if (this.disableSwipe) return
         this.next()
      },
      onSwipeRight(event) {
         if (this.disableSwipe) return
         this.prev()
      },
      onSwipeTop(event) {
         if (this.isVideoFullscreen) return
         if (this.disableSwipe) return
         this.showHover("info")
      },
      onSwipeBottom(event) {
         if (this.isVideoFullscreen) return
         if (this.disableSwipe) return
         this.close()
      },

      async prefetch() {
         this.prefetchTimeout = setTimeout(() => {
            let file1 = this.files[this.currentIndex + 1]
            let file2 = this.files[this.currentIndex + 2]
            let thumb_url1 = file1?.thumbnail_url
            let thumb_url2 = file2?.thumbnail_url
            if (thumb_url1) {
               let img1 = new Image()
               img1.src = thumb_url1
            }
            if (thumb_url2) {
               let img2 = new Image()
               img2.src = thumb_url2
            }

            if (this.previewerType === "video" && file1?.download_url && !file1.end_to_end_encryption) {
               registerFileConfigsInServiceWorker([file1])
               let video_url = this.getFileSrcURL(file1)
               let videoPlayer = document.createElement("video")
               videoPlayer.src = video_url
            }
         }, 250)
      },

      key(event) {
         if (this.currentPrompt !== null) return

         if (this.previewerType === "ebook" && (event.which === 37 || event.which === 39)) return

         if (event.which === 39) {
            // right arrow
            this.next()
         } else if (event.which === 37) {
            // left arrow
            this.prev()
         } else if (event.which === 27) {
            // esc
            this.close()
         }
      },

      toggleNavigation: throttle(function() {
         this.showNav = true

         if (this.navTimeout) {
            clearTimeout(this.navTimeout)
         }

         this.navTimeout = setTimeout(() => {
            this.showNav = this.hoverNav
            this.navTimeout = null
         }, 1500)
      }, 500),

      close() {
         if (!this.isEditorClean) {
            this.showHover({
               prompt: "discardEditorChanges",
               confirm: () => {
                  this.$emit('close')
               }
            })
            return
         }
         this.$emit('close')
      }
   },


}
</script>
<style scoped>

.info .description {
  margin: 0 0 1.5em;
  color: rgba(255, 255, 255, 0.7);
  font-size: 0.7em;
  line-height: 1.4;
}

html body {
  padding-left: 1px !important;
}

</style>
