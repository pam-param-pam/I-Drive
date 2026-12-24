<template>
   <div class="epub-preview" :class="{ dark: isDark, scrolled: isScrolled }" @keydown.esc.stop.prevent="tocOpen = false">
      <VueReader v-if="book" :key="file.id" :url="book" :location="savedLocation" :showToc="false"
         :tocChanged="onTocChanged" :getRendition="onRendition" @update:location="onRelocated">
      </VueReader>
      <template v-if="book">
         <button class="epub-menu-toggle" type="button" aria-label="Table of contents"
            aria-controls="epub-contents" :aria-expanded="tocOpen" @click="tocOpen = !tocOpen">
            <i class="material-icons" aria-hidden="true">menu</i>
         </button>
         <button v-if="supportsFlow" class="epub-flow-toggle" type="button"
            :aria-label="`Switch to ${isScrolled ? 'paginated' : 'scrolled'} view`"
            :aria-pressed="isScrolled" :title="`Switch to ${isScrolled ? 'paginated' : 'scrolled'} view`"
            @click="toggleReadingMode">
            <i class="material-icons" aria-hidden="true">{{ isScrolled ? 'view_agenda' : 'auto_stories' }}</i>
            <span>{{ isScrolled ? 'Scroll' : 'Pages' }}</span>
         </button>
         <div v-if="tocOpen" class="epub-menu-backdrop" @click="tocOpen = false"></div>
         <nav v-if="tocOpen" id="epub-contents" class="epub-menu" aria-label="Table of contents">
            <div class="epub-menu-title">Contents <span>· {{ pageNumber && pageCount ? `Page ${pageNumber} of ${pageCount}` : 'Loading page...' }}</span></div>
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
         <div class="epub-page-number">{{ pageNumber && pageCount ? `Page ${pageNumber} of ${pageCount}` : 'Loading page...' }}</div>
      </template>
   </div>
</template>

<script>
import { VueReader } from "vue-book-reader"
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
         currentChapterHref: null, savedLocation: undefined, pageNumber: null, pageCount: null,
         readingMode: "paginated", supportsFlow: false, boundaryWheelDistance: 0,
         boundaryWheelTimer: null, boundaryWheelRenderer: null, loadedSectionIndex: null,
         sectionAnimation: null }
   },
   computed: {
      ...mapState(useMainStore, ["settings"]),
      isDark() {
         return this.settings?.theme === "dark"
      },
      isScrolled() {
         return this.readingMode === "scrolled"
      },
      positionKey() {
         const prefix = this.file?.name?.toLowerCase().endsWith(".epub") ? "epub" : "book"
         return `idrive:${prefix}:position:${this.file.id}`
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
            this.removeBoundaryWheelListener()
            this.removeSectionAnimationListener()
            this.book = null
            this.rendition = null
            this.supportsFlow = false
            this.toc = []
            this.tocOpen = false
            this.currentChapterHref = null
            this.savedLocation = undefined
            this.pageNumber = null
            this.pageCount = null
            if (!src) return

            try {
               this.savedLocation = localStorage.getItem(this.positionKey) ?? undefined
               const readingMode = localStorage.getItem("idrive:book:reading-mode")
               this.readingMode = readingMode === "scrolled" ? "scrolled" : "paginated"
            } catch (error) {
               console.warn("Could not restore ebook reader preferences", error)
            }

            const controller = new AbortController()
            this.requestController = controller
            try {
               const data = await getFileRawData(src, {
                  responseType: "arraybuffer",
                  signal: controller.signal
               })
               if (!controller.signal.aborted) this.book = markRaw(new File([data], this.file.name))
            } catch (error) {
               if (!controller.signal.aborted) this.$emit("error", error)
            }
         }
      }
   },
   methods: {
      onRelocated(location) {
         this.currentChapterHref = location?.tocItem?.href ?? null
         if (location?.cfi) {
            try {
               localStorage.setItem(this.positionKey, location.cfi)
            } catch (error) {
               console.warn("Could not save ebook reading position", error)
            }
         }
         const progress = location?.location
         this.pageNumber = progress?.total ? Math.min(progress.current + 1, progress.total) : null
         this.pageCount = progress?.total || null
      },
      onTocChanged(toc) {
         this.toc = toc
      },
      openChapter(href) {
         this.tocOpen = false
         this.rendition?.goTo(href)
      },
      onRendition(rendition) {
         this.rendition = markRaw(rendition)
         const renderer = rendition.renderer
         this.supportsFlow = renderer?.localName === "foliate-paginator"
         renderer?.setAttribute("max-inline-size", "900px")
         rendition.addEventListener("load", this.onSectionLoad)
         if (this.supportsFlow) {
            renderer.addEventListener("wheel", this.onBoundaryWheel, { passive: true })
            this.boundaryWheelRenderer = renderer
         }
         this.applyReadingMode()
         this.applyBookTheme()
      },
      onSectionLoad(event) {
         const sectionIndex = event.detail?.index
         if (!Number.isInteger(sectionIndex)) return

         const previousIndex = this.loadedSectionIndex
         this.loadedSectionIndex = sectionIndex
         if (previousIndex === null || previousIndex === sectionIndex
            || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return

         this.sectionAnimation?.cancel()
         const offset = sectionIndex > previousIndex ? "14px" : "-14px"
         this.sectionAnimation = markRaw(this.rendition.animate([
            { opacity: 0.35, transform: `translateY(${offset})` },
            { opacity: 1, transform: "translateY(0)" }
         ], { duration: 180, easing: "cubic-bezier(0.2, 0, 0, 1)" }))
      },
      removeSectionAnimationListener() {
         this.rendition?.removeEventListener("load", this.onSectionLoad)
         this.sectionAnimation?.cancel()
         this.sectionAnimation = null
         this.loadedSectionIndex = null
      },
      onBoundaryWheel(event) {
         if (!this.isScrolled || Math.abs(event.deltaY) <= Math.abs(event.deltaX)) return

         const renderer = this.boundaryWheelRenderer
         if (!renderer) return
         const goingForward = event.deltaY > 0
         const atBoundary = goingForward
            ? renderer.viewSize - renderer.end <= 2
            : renderer.start <= 0
         if (!atBoundary) {
            this.resetBoundaryWheel()
            return
         }

         const multiplier = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? renderer.size : 1
         this.boundaryWheelDistance += event.deltaY * multiplier
         clearTimeout(this.boundaryWheelTimer)
         this.boundaryWheelTimer = setTimeout(() => {
            if (Math.abs(this.boundaryWheelDistance) >= 80) {
               if (this.boundaryWheelDistance > 0) this.rendition?.next()
               else this.rendition?.prev()
            }
            this.resetBoundaryWheel()
         }, 60)
      },
      resetBoundaryWheel() {
         clearTimeout(this.boundaryWheelTimer)
         this.boundaryWheelTimer = null
         this.boundaryWheelDistance = 0
      },
      removeBoundaryWheelListener() {
         this.boundaryWheelRenderer?.removeEventListener("wheel", this.onBoundaryWheel)
         this.boundaryWheelRenderer = null
         this.resetBoundaryWheel()
      },
      toggleReadingMode() {
         this.readingMode = this.isScrolled ? "paginated" : "scrolled"
         try {
            localStorage.setItem("idrive:book:reading-mode", this.readingMode)
         } catch (error) {
            console.warn("Could not save ebook reading mode", error)
         }
         this.applyReadingMode()
      },
      applyReadingMode() {
         const renderer = this.rendition?.renderer
         if (!this.supportsFlow || !renderer) return
         if (this.isScrolled) renderer.setAttribute("flow", "scrolled")
         else renderer.removeAttribute("flow")
      },
      applyBookTheme() {
         const color = this.isDark ? "#f0f0f0" : "#20292f"
         const background = this.isDark ? "#20292f" : "#ffffff"
         this.rendition?.renderer?.setStyles(`html, body { background-color: ${background} !important; color: ${color} !important; } body * { color: ${color} !important; }`)
      }
   },
   beforeUnmount() {
      this.requestController?.abort()
      this.removeBoundaryWheelListener()
      this.removeSectionAnimationListener()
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

.epub-preview :deep(.reader) {
   inset: 50px clamp(28px, 2vw, 36px) 20px;
}

.epub-preview :deep(foliate-view) {
   display: block;
   height: 100%;
}

.epub-preview.scrolled :deep(.reader) {
   bottom: 36px;
}

.epub-preview.scrolled :deep(.arrow) {
   display: none;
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

.epub-flow-toggle {
   display: flex;
   align-items: center;
   gap: 6px;
   position: absolute;
   z-index: 3;
   top: 10px;
   right: 10px;
   height: 34px;
   padding: 0 10px;
   border: 0;
   border-radius: 4px;
   background: var(--surfacePrimary, #fff);
   color: var(--textPrimary, #20292f);
   cursor: pointer;
}

.epub-flow-toggle:hover,
.epub-flow-toggle:focus-visible {
   background: var(--surfaceSecondary, #eee);
}

.epub-flow-toggle .material-icons {
   font-size: 20px;
}

.epub-flow-toggle span {
   font-size: 0.85em;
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
