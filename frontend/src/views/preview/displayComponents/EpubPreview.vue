<template>
   <div class="epub-preview" :class="{ dark: isDark }" @keydown.esc.stop.prevent="tocOpen = false">
      <VueReader v-if="book" :key="file.id" :url="book" :location="savedLocation" :showToc="false"
         :tocChanged="onTocChanged" :getRendition="onRendition">
      </VueReader>
      <template v-if="book">
         <button class="epub-menu-toggle" type="button" aria-label="Table of contents"
            aria-controls="epub-contents" :aria-expanded="tocOpen" @click="tocOpen = !tocOpen">
            <i class="material-icons" aria-hidden="true">menu</i>
         </button>
         <div v-if="tocOpen" class="epub-menu-backdrop" @click="tocOpen = false"></div>
         <nav v-if="tocOpen" id="epub-contents" class="epub-menu" aria-label="Table of contents">
            <div class="epub-menu-title">Contents <span>· {{ locationsReady && pageNumber ? `Page ${pageNumber} of ${pageCount}` : 'Loading page...' }}</span></div>
            <div class="epub-chapters">
               <button v-for="entry in tocEntries" :key="entry.href" type="button"
                  class="epub-chapter" :class="{ active: entry.href === activeChapterHref }"
                  :aria-current="entry.href === activeChapterHref ? 'location' : undefined"
                  :style="{ paddingLeft: `${16 + entry.depth * 16}px` }"
                  @click="openChapter(entry.href)">
                  {{ entry.label }}
               </button>
            </div>
         </nav>
         <div class="epub-page-number">{{ locationsReady && pageNumber ? `Page ${pageNumber} of ${pageCount}` : 'Loading page...' }}</div>
      </template>
   </div>
</template>

<script>
import { VueReader } from "vue-reader"
import { getFileRawData } from "@/api/files.js"
import { mapState } from "pinia"
import { useMainStore } from "@/stores/mainStore.js"
import { markRaw, nextTick } from "vue"

export default {
   components: { VueReader },
   props: ["src", "file"],
   emits: ["error"],
   data() {
      return { book: null, requestController: null, rendition: null, toc: [], tocOpen: false,
         currentChapterHref: null, currentCfi: null, savedLocation: null,
         pageNumber: null, pageCount: null, locationsReady: false }
   },
   computed: {
      ...mapState(useMainStore, ["settings"]),
      isDark() {
         return this.settings?.theme === "dark"
      },
      tocEntries() {
         const entries = []
         const addEntries = (chapters, depth) => {
            for (const chapter of chapters) {
               if (chapter.href) entries.push({ href: chapter.href, label: chapter.label, depth })
               if (chapter.subitems?.length) addEntries(chapter.subitems, depth + 1)
            }
         }
         addEntries(this.toc, 0)
         return entries
      },
      activeChapterHref() {
         const currentPath = this.currentChapterHref?.split("#")[0]
         if (!currentPath) return null
         return this.tocEntries.find(entry => entry.href.split("#")[0] === currentPath)?.href ?? null
      }
   },
   watch: {
      async tocOpen(open) {
         if (!open) return
         await nextTick()
         this.$el.querySelector(".epub-chapter.active")?.scrollIntoView({ block: "nearest" })
      },
      isDark() {
         this.applyBookTheme()
      },
      src: {
         immediate: true,
         async handler(src) {
            this.requestController?.abort()
            this.rendition?.off("relocated", this.onRelocated)
            this.book = null
            this.rendition = null
            this.toc = []
            this.tocOpen = false
            this.currentChapterHref = null
            this.currentCfi = null
            this.savedLocation = null
            this.pageNumber = null
            this.pageCount = null
            this.locationsReady = false
            if (!src) return

            try {
               this.savedLocation = localStorage.getItem(`idrive:epub:position:${this.file.id}`)
            } catch (error) {
               console.warn("Could not restore EPUB reading position", error)
            }

            const controller = new AbortController()
            this.requestController = controller
            try {
               const data = await getFileRawData(src, {
                  responseType: "arraybuffer",
                  signal: controller.signal
               })
               if (!controller.signal.aborted) this.book = data
            } catch (error) {
               if (!controller.signal.aborted) this.$emit("error", error)
            }
         }
      }
   },
   methods: {
      onRelocated(location) {
         this.currentChapterHref = location?.start?.href ?? null
         this.currentCfi = location?.start?.cfi ?? null
         if (this.currentCfi) {
            try {
               localStorage.setItem(`idrive:epub:position:${this.file.id}`, this.currentCfi)
            } catch (error) {
               console.warn("Could not save EPUB reading position", error)
            }
         }
         if (!this.locationsReady) {
            this.pageNumber = location?.start?.displayed?.page ?? null
         }
         this.updatePageNumber()
      },
      updatePageNumber() {
         if (!this.locationsReady || !this.currentCfi || !this.rendition) return
         const locations = this.rendition.book.locations
         const index = locations.locationFromCfi(this.currentCfi)
         if (index < 0) return
         this.pageNumber = index + 1
         this.pageCount = locations.total + 1
      },
      onTocChanged(toc) {
         this.toc = toc
      },
      openChapter(href) {
         this.tocOpen = false
         this.rendition?.display(href)
      },
      onRendition(rendition) {
         this.rendition = markRaw(rendition)
         rendition.on("relocated", this.onRelocated)
         rendition.book.ready.then(() => rendition.book.locations.generate(1600)).then(() => {
            if (this.rendition !== rendition) return
            this.locationsReady = true
            this.updatePageNumber()
         }).catch(error => console.error("Could not calculate EPUB page count", error))
         rendition.themes.register("idrive-dark", {
            "html, body": { "background-color": "#20292f !important", "color": "#f0f0f0 !important" },
            "body *": { "color": "#f0f0f0 !important" }
         })
         rendition.themes.register("idrive-light", {
            "html, body": { "background-color": "#ffffff !important", "color": "#20292f !important" },
            "body *": { "color": "#20292f !important" }
         })
         this.applyBookTheme()
      },
      applyBookTheme() {
         this.rendition?.themes.select(this.isDark ? "idrive-dark" : "idrive-light")
      }
   },
   beforeUnmount() {
      this.requestController?.abort()
      this.rendition?.off("relocated", this.onRelocated)
   }
}
</script>

<style scoped>
.epub-preview {
   position: relative;
   width: 100%;
   height: calc(100% - 48px);
   background: #fff;
   color: #20292f;
}

.epub-preview.dark {
   background: var(--surfacePrimary);
   color: var(--textPrimary);
}

.epub-preview :deep(.readerArea) {
   background: inherit;
   color: inherit;
}

.epub-preview :deep(.titleArea) {
   display: none;
}

.epub-preview :deep(.arrow.pre) {
   left: 1px;
}

.epub-preview.dark :deep(.titleArea),
.epub-preview.dark :deep(.arrow) {
   color: var(--textSecondary);
}

.epub-menu-toggle {
   position: absolute;
   z-index: 6;
   top: 10px;
   left: 10px;
   width: 34px;
   height: 34px;
   border: 0;
   border-radius: 4px;
   background: var(--surfacePrimary, #fff);
   color: var(--textPrimary, #20292f);
   cursor: pointer;
}

.epub-menu-backdrop {
   position: absolute;
   z-index: 4;
   inset: 0;
   background: rgba(0, 0, 0, 0.45);
}

.epub-menu {
   display: flex;
   flex-direction: column;
   position: absolute;
   z-index: 5;
   top: 0;
   bottom: 0;
   left: 0;
   width: min(320px, 85%);
   overflow: hidden;
   box-sizing: border-box;
   padding: 54px 0 0;
   background: var(--surfacePrimary, #fff);
   color: var(--textPrimary, #20292f);
   text-align: left;
   box-shadow: 4px 0 16px rgba(0, 0, 0, 0.25);
}

.epub-menu-title {
   padding: 0 16px 12px;
   font-weight: bold;
}

.epub-menu-title span {
   font-weight: normal;
   font-size: 0.85em;
}

.epub-chapters {
   min-height: 0;
   flex: 1;
   overflow-y: auto;
   padding-bottom: 16px;
}

.epub-chapter {
   display: block;
   width: 100%;
   padding: 10px 16px;
   border: 0;
   background: transparent;
   color: inherit;
   text-align: left;
   cursor: pointer;
}

.epub-chapter:hover,
.epub-chapter:focus-visible {
   background: var(--surfaceSecondary, #eee);
}

.epub-chapter.active {
   background: var(--surfaceSecondary, #eee);
   border-left: 3px solid var(--dark-blue);
   font-weight: bold;
}

.epub-page-number {
   position: absolute;
   z-index: 2;
   bottom: 8px;
   left: 50%;
   transform: translateX(-50%);
   font-size: 0.85em;
   color: inherit;
   pointer-events: none;
}
</style>
