import { defineStore } from "pinia"
import i18n from "@/i18n/index.js"
import dayjs from "@/utils/dayjsSetup.js"
import { v4 as uuidv4 } from "uuid"

let imagesBlockTimeout = null

const defaultSearchFilters = {
   files: true,
   folders: true,
   resultLimit: 100,
   orderBy: "name",
   ascending: true,
   type: null,
}

export const useMainStore = defineStore("main", {
   state: () => ({
      user: null,
      perms: null,
      settings: null,
      config: null,
      token: "",
      deviceId: "",
      selected: [],
      prompts: [],
      disabledCreation: false,
      folderPasswords: {},
      e2eeDecryptionPhrases: [],
      folderEventKeys: {},
      locateItem: null,
      lastFile: null,
      lastFolder: null,
      searchActive: false,
      searchItems: [],
      breadcrumbs: [],
      currentFolder: null,
      items: [],
      usage: { used: 0, total: 0 },
      usageRefreshVersion: 0,
      popupPreview: {},
      itemsLoading: false,
      itemsError: null,
      swActive: false,
      multiSelection: false,
      contextMenuState: {
         visible: false,
         advanced: false
      },
      imagesBlock: {
         lastError: null,
         blockedUntil: null
      },

      searchFilters: {
         internal: defaultSearchFilters,
         external: defaultSearchFilters
      },
   }),


   getters: {
      areImagesBlocked() {
         return this.imagesBlock.blockedUntil !== null
      },
      isLogged() {
         return this.user !== null
      },
      getFolderPassword(state) {
         return function(folderId) {
            return state.folderPasswords[folderId] || null
         }
      },
      getFolderEventKey(state) {
         return function(folderId) {
            return state.folderEventKeys[folderId] || null
         }
      },
      selectedCount() {
         return this.selected.length
      },
      previousPrompt() {
         return this.prompts.length > 1
            ? this.prompts[this.prompts.length - 2]
            : null
      },
      currentPrompt() {
         return this.prompts.length > 0
            ? this.prompts[this.prompts.length - 1]
            : null
      },
      currentPromptName() {
         return this.currentPrompt?.prompt
      },
      previousPromptName() {
         return this.previousPrompt?.prompt
      },
      sortedItems() {
         let items
         if (this.searchActive) {
            items = this.searchItems
         } else {
            items = this.items
         }
         if (!items || !this.settings) return []

         let fieldName = this.settings.sortingBy
         let hideLocked = this.settings.hideLockedFolders
         let orderFactor = this.settings.sortByAsc ? 1 : -1
         let filteredItems
         if (hideLocked) {
            filteredItems = items.filter(item => !item.isDir || !item.isLocked || item.in_trash_since)
         } else {
            filteredItems = items.slice()
         }

         return filteredItems
            .sort((a, b) => {
               // 1. Folders First
               if (a.isDir !== b.isDir) {
                  return a.isDir ? -1 : 1
               }

               // 2. Sort by chosen field
               let fieldA = a[fieldName]
               let fieldB = b[fieldName]

               if (fieldA < fieldB) return orderFactor
               if (fieldA > fieldB) return -1 * orderFactor

               return 0
            })
            .map((item, index) => ({ ...item, index }))
      }
   },

   actions: {
      setSwActive(value) {
        this.swActive = value
      },
      setUsage(value) {
         this.usage = value
      },
      requestUsageRefresh() {
         this.usageRefreshVersion += 1
      },
      setSearchItems(items) {
         if (!items) items = []
         this.searchItems = items
      },
      setSearchActive(value) {
         this.searchActive = value
      },
      setCurrentFolderData(value) {
         this.setItems(value.folder.children)
         this.setBreadcrumbs(value.breadcrumbs)
         this.setLastFolder(this.currentFolder)
         this.setCurrentFolder(value.folder)
      },
      setItemsLoading(value) {
        this.itemsLoading = value
      },
      setItemsError(value) {
         this.itemsError = value
      },
      setItems(value) {
         if (!value) value = []
         this.items = value
      },
      setBreadcrumbs(value) {
         this.breadcrumbs = value
      },
      setCurrentFolder(value) {
         this.currentFolder = value
      },
      setFolderPassword({ folderId, password, eventKey = null }) {
         this.folderPasswords[folderId] = password
         this.folderEventKeys[folderId] = eventKey
      },
      resetFolderPassword() {
         this.folderPasswords = {}
         this.folderEventKeys = {}
      },
      addE2eeDecryptionPhrase(phrase) {
         if (phrase && !this.e2eeDecryptionPhrases.includes(phrase)) this.e2eeDecryptionPhrases.push(phrase)
      },
      setSearchFilters(payload) {
         this.searchFilters = payload
      },
      resetSearchFilters() {
         this.searchFilters = {
            internal: defaultSearchFilters,
            external: defaultSearchFilters
         }
      },
      updateFolderPassword(payload) {
         this.folderPasswords[payload.folderId] = payload.password
         if (!payload.password) delete this.folderEventKeys[payload.folderId]
      },
      setDisabledCreation(value) {
         this.disabledCreation = value
      },
      closeHover() {
         this.prompts.pop()
      },
      closeHovers() {
         this.prompts = []
      },
      setUnreadNotifications(value) {
         this.user.unreadNotifications = value
      },

      showHover(value) {
         this.closeContextMenu()

         if (typeof value !== "object") {
            this.prompts.push({
               id: uuidv4(),
               prompt: value,
               confirm: null,
               props: null,
               cancel: null
            })
            return
         }

         this.prompts.push({
            id: uuidv4(),
            prompt: value.prompt,
            confirm: value?.confirm,
            props: value?.props,
            cancel: value?.cancel,
            skip: value?.skip
         })
      },
      setToken(value) {
         this.token = value
      },
      setDeviceId(value) {
         this.deviceId = value
      },
      setUser(value) {
         this.user = value
      },
      setConfig(value) {
         this.config = value
      },
      setLocateItem(value) {
         this.locateItem = value
      },
      setLastFile(value) {
         this.lastFile = value
      },
      setLastFolder(value) {
         this.lastFolder = value
      },
      setSelected(items) {
         this.selected = items
      },
      addSelected(value) {
         if (typeof value !== "object") return

         // Check if an object with the same 'file_id' already exists
         let exists = this.selected.some(item => item.id === value.id)

         if (exists) {
            console.warn(`Warning: Object with file_id ${value.id} already exists in the selected array.`)
            return
         }
         // If it doesn't exist, add the object to the array
         this.selected.push(value)
      },
      removeSelected(value) {
         this.selected = this.selected.filter(item => item.id !== value.id)
      },
      resetSelected() {
         this.selected = []
      },
      pushToItems(newItem) {
         if (this.items.length === 0) {
            this.items = [newItem]
            return
         }

         let exists = this.items.some(item => item.id === newItem.id)

         if (exists) {
            console.warn(`Item with ID ${newItem.id} already exists!`)
            return
         }
         this.items.push(newItem)
      },
      updateItem(newItem) {
         const index1 = this.items.findIndex(item => item.id === newItem.id)
         const index2 = this.selected.findIndex(item => item.id === newItem.id)
         const index3 = this.searchItems.findIndex(item => item.id === newItem.id)

         if (index1 !== -1) {
            this.items[index1] = newItem
         } else {
            console.warn(`Not found for id ${newItem.id}`)
         }

         if (index2 !== -1) {
            this.selected[index2] = newItem
         }

         if (index3 !== -1) {
            this.searchItems[index3] = newItem
         }
      },
      updateBreadcrumbsAndCurrentFolder(newItem) {
         if (this.currentFolder && this.currentFolder.id === newItem.id) {
            this.setCurrentFolder(newItem)
         }

         let changed = false

         const updated = this.breadcrumbs.map(bc => {
            if (bc.id === newItem.id && bc.name !== newItem.name) {
               changed = true
               return { ...bc, name: newItem.name }
            }
            return bc
         })

         if (changed) {
            this.setBreadcrumbs(updated)
         }

      },
      changeLockStatusAndPasswordCache({ folderId, newLockStatus, lockFrom }) {
         let index1 = this.items.findIndex(item => item.id === folderId)
         let index2 = this.selected.findIndex(item => item.id === folderId)

         if (index1 !== -1) {
            this.items[index1].isLocked = newLockStatus
            this.items[index1].lockFrom = lockFrom

         }
         if (index2 !== -1) {
            this.selected[index2].isLocked = newLockStatus
            this.selected[index2].lockFrom = lockFrom


         }
         this.updateFolderPassword({ folderId, password: null })
      },
      setPerms(value) {
         this.perms = value
      },
      setSortingBy(value) {
         this.settings.sortingBy = value
      },
      setSortByAsc(value) {
         this.settings.sortByAsc = value
      },
      setSettings(value) {
         let locale = value?.locale
         if (locale === "") {
            locale = i18n.detectLocale()
         }
         dayjs.locale(locale)
         i18n.global.locale = locale
         this.settings = value
      },
      setAnonState() {
         let locale = "pl"
         dayjs.locale(locale)
         i18n.global.locale = locale

         this.settings = { sortByAsc: false, sortingBy: "name", viewMode: "width grid", dateFormat: false, locale: locale }
         this.setTheme("dark")
      },
      updateSettings(value) {
         if (typeof value !== "object") return

         for (let field in value) {
            this.settings[field] = value[field]
         }

         let locale = value?.locale
         if (locale) {
            dayjs.locale(locale)
            i18n.global.locale = locale
         }
      },
      setTheme(theme) {
         this.settings.theme = theme
         let isDarkMode = false
         if (theme === "dark") isDarkMode = true
         document.body.classList.toggle("dark-mode", isDarkMode)

      },
      setPopupPreview(url) {
         this.popupPreview = url
      },
      clearPopupPreview() {
         this.popupPreview = null
      },
      setMultiSelection(value) {
         this.multiSelection = value
         if (!value) {
            this.resetSelected()
         }
      },
      openContextMenu({ pos, advanced = false }) {
         this.contextMenuState.visible = true
         this.contextMenuState.pos = pos
         this.contextMenuState.advanced = advanced
      },

      closeContextMenu() {
         this.contextMenuState.visible = false
      },
      blockImagesFor(duration) {
         const blockedUntil = Date.now()
         this.imagesBlock.blockedUntil = blockedUntil
         this.imagesBlock.lastError = 429

         clearTimeout(imagesBlockTimeout)
         imagesBlockTimeout = setTimeout(() => {
            if (this.imagesBlock.blockedUntil === blockedUntil) {
               this.imagesBlock.blockedUntil = null
               this.imagesBlock.lastError = null
            }
            imagesBlockTimeout = null
         }, duration)
      }
   }
})


