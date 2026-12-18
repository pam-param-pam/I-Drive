<template>
   <object
      v-if="inlineSrc"
      :data="inlineSrc"
      type="application/pdf"
      class="pdf"
      @error="onError"
   ></object>
</template>

<script>
const MAX_E2EE_PDF_PREVIEW_BYTES = 50 * 1024 * 1024

export default {
   name: "PdfPreview",

   props: {
      file: {
         type: Object,
         required: true
      },
      src: {
         type: String,
         required: true
      }
   },

   emits: ["previewEvent", "error"],
   data() {
      return { blobUrl: null, requestController: null }
   },
   computed: {
      inlineSrc() {
         if (this.file.end_to_end_encryption) return this.blobUrl
         return `${this.src}${this.src.includes("?") ? "&" : "?"}inline=true`
      }
   },
   watch: {
      src: {
         immediate: true,
         handler() {
            this.loadProtectedPdf()
         }
      }
   },
   beforeUnmount() {
      this.clearProtectedPdf()
   },
   methods: {
      clearProtectedPdf() {
         this.requestController?.abort()
         this.requestController = null
         if (this.blobUrl) URL.revokeObjectURL(this.blobUrl)
         this.blobUrl = null
      },
      async loadProtectedPdf() {
         this.clearProtectedPdf()
         if (!this.file.end_to_end_encryption) return
         if (this.file.size > MAX_E2EE_PDF_PREVIEW_BYTES) {
            this.$emit("error", { code: 999, details: "errors.e2eePdfTooBig" })
            return
         }
         if (!this.src) return

         const controller = new AbortController()
         this.requestController = controller
         try {
            const response = await fetch(this.src, { signal: controller.signal })
            if (!response.ok) throw new Error(`Failed to load PDF (${response.status})`)
            if (!response.headers.get("content-type")?.toLowerCase().includes("application/pdf")) {
               throw new Error("PDF preview returned a non-PDF response")
            }
            const blob = await response.blob()
            if (controller.signal.aborted) return
            this.blobUrl = URL.createObjectURL(blob)
         } catch (error) {
            if (!controller.signal.aborted) this.$emit("error", error.message || String(error))
         } finally {
            if (this.requestController === controller) this.requestController = null
         }
      },
      onError() {
         this.$emit("error", "Failed to load pdf file")
      }
   }
}
</script>

<style scoped>
.pdf {
  width: 100%;
  height: 100%;
}
</style>
