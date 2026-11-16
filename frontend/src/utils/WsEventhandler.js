import i18n from "@/i18n/index.js"
import { useMainStore } from "@/stores/mainStore.js"
import { forceLogout } from "@/utils/auth.js"
import router from "@/router/index.js"
import { useToast } from "vue-toastification"
import { WebsocketEvent } from "@/utils/constants.js"
import throttle from "lodash.throttle"

const toast = useToast()

const USAGE_CHANGING_EVENTS = new Set([
   WebsocketEvent.ITEM_CREATE,
   WebsocketEvent.ITEM_DELETE,
   WebsocketEvent.ITEM_MOVE_OUT,
   WebsocketEvent.ITEM_MOVE_IN,
   WebsocketEvent.ITEM_MOVE_TO_TRASH,
   WebsocketEvent.ITEM_RESTORE_FROM_TRASH
])

const requestUsageRefresh = throttle((store) => {
   store.requestUsageRefresh()
}, 5000)


async function deriveKey(variableKey) {
   let encoder = new TextEncoder()
   let keyData = encoder.encode(variableKey)

   return await crypto.subtle.digest("SHA-256", keyData)
}


async function decryptMessage(key, encryptedData) {
   let keyBytes = await deriveKey(key)
   let encryptedBuffer = Uint8Array.from(atob(encryptedData), c => c.charCodeAt(0))

   let iv = encryptedBuffer.slice(0, 16) // First 16 bytes (IV)
   let ciphertext = encryptedBuffer.slice(16) // Remaining encrypted data

   let cryptoKey = await crypto.subtle.importKey(
      "raw", keyBytes, { name: "AES-CBC", length: 256 }, false, ["decrypt"]
   )


   let decryptedBuffer = await crypto.subtle.decrypt(
      { name: "AES-CBC", iv },
      cryptoKey,
      ciphertext
   )

   let decodedText = new TextDecoder().decode(decryptedBuffer)
   return JSON.parse(decodedText)
}


function removeItemsByIds(store, ids) {
   let itemsToRemove = store.items.filter(item => ids.includes(item.id))

   let updatedItems = store.items.filter(item => !ids.includes(item.id))
   store.setItems(updatedItems)

   if (store.searchActive) {
      let updatedSearchItems = store.searchItems.filter(item => !ids.includes(item.id))
      store.setSearchItems(updatedSearchItems)
   }
   itemsToRemove.forEach(itemToRemove => {
      removeFromUsage(store, itemToRemove)
   })

}


function addToUsage(store, item) {
   if (item.isDir) return
   let usage = store.usage
   usage.used += item.size
   usage.total += item.size
   store.setUsage(usage)
}


function removeFromUsage(store, item) {
   if (item.isDir) return
   let usage = store.usage
   usage.used = Math.max(0, usage.used - item.size)
   usage.total = Math.max(0, usage.total - item.size)
   store.setUsage(usage)
}


//todo currentFolder is no longer indicative of if the files route is currently active

export async function onEvent(data) {
   const store = useMainStore()
   /**
    Each event looks like this:
    {"is_encrypted": bool, "lockFrom": int/null, event: {"op_code": int, "folder_context_id", str, "data": [...], ...other data specific for op_code}}
    */
   let currentFolder = store.currentFolder
   let jsonObject = JSON.parse(data)
   let event = jsonObject.event
   let folder_context_id = jsonObject.folder_context_id
   let currentRoute = router.currentRoute.value.name

   if (jsonObject.is_encrypted) {
      let eventKey = store.getFolderEventKey(jsonObject.lockFrom)
      if (!eventKey) return
      try {
         event = await decryptMessage(eventKey, event)
      } catch {
         // A rotated event key invalidates the cached password and key.
         store.updateFolderPassword({ folderId: jsonObject.lockFrom, password: null })
         return
      }
   }

   let op_code = event.op_code

   // The sidebar owns the authoritative folder usage. Signal it before any
   // event-specific early return so every file lifecycle event refreshes it.
   if (USAGE_CHANGING_EVENTS.has(op_code)) {
      requestUsageRefresh(store)
   }

   if (op_code === WebsocketEvent.WEBSOCKET_ERROR) {
      let error_code = event.data[0].error_code
      if (error_code === "rate_limit_exceeded") {
         toast.error(`${i18n.global.t("errors.websocketError")}\n${i18n.global.t("errors.rateLimit")}`)
      } else if (error_code === "internal_websocket_error") {
         toast.error(`${i18n.global.t("errors.websocketError")}\n${i18n.global.t("errors.internal")}`)
      } else {
         toast.error(`${i18n.global.t(error_code)}`)
      }
   }

   if (op_code === WebsocketEvent.ITEM_CREATE) {
      if (folder_context_id !== currentFolder?.id || currentRoute === "Trash") return
      for (let item of event.data) {
         store.pushToItems(item)
         addToUsage(store, item)
      }

   }
   if (op_code === WebsocketEvent.ITEM_DELETE) {
      if (currentRoute === "Trash") {
         let updatedItems = store.items.filter(item => !event.data.includes(item.id))
         store.setItems(updatedItems)
      }
      //if the deleted folder was the current folder, then let's redirect to root
      if (event.data.includes(currentFolder?.id)) {
         this.$router.replace({ name: `Files` })
      }

   }
   if (op_code === WebsocketEvent.ITEM_UPDATE) {
      for (let item of event.data) {
         //todo make all of these events work with/based on breadcrumbs too just like here
         store.updateBreadcrumbsAndCurrentFolder(item)
         if (item.parent_id !== currentFolder?.id && !store.searchActive) continue
         store.updateItem(item)
      }
   }

   if (op_code === WebsocketEvent.ITEM_MOVE_OUT) {
      if (folder_context_id !== currentFolder?.id && !store.searchActive) return
      removeItemsByIds(store, event.data)
   }

   if (op_code === WebsocketEvent.ITEM_MOVE_IN) {
      for (let item of event.data) {
         if (item.parent_id !== currentFolder?.id) continue
         store.pushToItems(item)
         addToUsage(store, item)
      }
   }

   if (op_code === WebsocketEvent.ITEM_MOVE_TO_TRASH) {
      for (let item of event.data) {
         if (currentRoute === "Trash") {
            store.pushToItems(item)
         } else if (item.parent_id === currentFolder?.id || store.searchActive) {
            removeItemsByIds(store, [item.id])
         }
      }
   }

   if (op_code === WebsocketEvent.ITEM_RESTORE_FROM_TRASH) {
      if (currentRoute === "Trash") {
         let idsToRemove = new Set(event.data.map(item => item.id))
         let updatedItems = store.items.filter(item => !idsToRemove.has(item.id))
         store.setItems(updatedItems)
         return
      }
      for (let item of event.data) {
         if (item.parent_id === currentFolder?.id) {
            store.pushToItems(item)
            addToUsage(store, item)
         }
      }
   }

   //todo migrate this event to the general scheme
   if (op_code === WebsocketEvent.MESSAGE_SENT || op_code === WebsocketEvent.MESSAGE_UPDATE) {
      let message_data = event.data[0]

      let timeout = 0
      let type = "info"
      if (message_data.isFinished) {
         type = "success"
      }

      if (message_data.isError) {
         type = "error"
      }
      if (message_data.isFinished) {
         timeout = 3000
      }

      toast.update(message_data.task_id, {
         content: i18n.global.t(message_data.message, message_data.args),

         options: { timeout: timeout, type: type, draggable: true, closeOnClick: true }
      }, true)
   }

   if (op_code === WebsocketEvent.FOLDER_LOCK_STATUS_CHANGE) {
      for (let item of event.data) {
         if (item.parent_id !== currentFolder?.id) return
         store.changeLockStatusAndPasswordCache({ folderId: item.id, newLockStatus: item.isLocked, lockFrom: item.lockFrom })
      }
   }

   if (op_code === WebsocketEvent.FORCE_LOGOUT) {
      if (store.isLogged) {
         await forceLogout()
      }
   }

   if (op_code === WebsocketEvent.NOTIFICATIONS_UPDATE) {
      store.setUnreadNotifications(event.data[0].unreadNotifications)
   }

}
