import { useMainStore } from "@/stores/mainStore.js"
import { watch } from "vue"
import { getFile } from "@/api/files.js"


let fileConfigResolver = null
const unlockedE2eeFiles = new Map()

function serviceWorkerFileConfig(file) {
   return {
      id: file.id,
      encryption_method: file.encryption_method,
      download_url: file.download_url,
      key: file.key,
      iv: file.iv,
      end_to_end_encryption: file.end_to_end_encryption,
      e2ee: file.e2ee ? { counter: file.e2ee.counter } : null
   }
}


export function registerFileConfigResolver(resolver) {
   fileConfigResolver = resolver

   return () => {
      if (fileConfigResolver === resolver) {
         fileConfigResolver = null
      }
   }
}


async function handleServiceWorkerMessage(event) {
   const message = event.data

   if (message?.type === "SW_LOG") {
      console.log("[SW LOGS] " + message.message)
      return
   }

   if (message?.type === "E2EE_KEY_MISSING") {
      try {
         const file = unlockedE2eeFiles.get(message.fileId)
         if (!file) throw new Error("E2EE file is not unlocked in this page")
         const { requestE2eeUnlock } = await import("@/utils/crypto/e2ee.js")
         await requestE2eeUnlock(file)
      } catch (error) {
         navigator.serviceWorker.controller?.postMessage({
            type: "E2EE_KEY_MISSING_RESPONSE",
            fileId: message.fileId,
            requestId: message.requestId,
            error: error.message || String(error)
         })
      }
      return
   }

   if (message?.type === "FILE_CONFIG_MISSING") {
      try {
         const file = fileConfigResolver
            ? await fileConfigResolver(message.fileId)
            : await getFile(message.fileId, unlockedE2eeFiles.get(message.fileId)?.lockFrom)
         if (unlockedE2eeFiles.has(file.id)) unlockedE2eeFiles.set(file.id, file)

         navigator.serviceWorker.controller?.postMessage({
            type: "FILE_CONFIG_MISSING_RESPONSE",
            requestId: message.requestId,
            file: serviceWorkerFileConfig(file)
         })
      } catch (error) {
         navigator.serviceWorker.controller?.postMessage({
            type: "FILE_CONFIG_MISSING_RESPONSE",
            requestId: message.requestId,
            error: error.message || String(error)
         })
      }
   }
}


let stopFileConfigSync = null

export function startFileConfigServiceWorkerSync(pinia) {
   if (stopFileConfigSync) return

   const mainStore = useMainStore(pinia)

   stopFileConfigSync = watch(
      () => mainStore.sortedItems,
      async items => {
         await registerFileConfigsInServiceWorker(items)
      },
      { immediate: true, flush: "post" }
   )
}

function waitForServiceWorkerActivation(registration) {
   const worker = registration.installing || registration.waiting || registration.active

   if (!worker) {
      return Promise.resolve()
   }

   if (worker.state === "activated") {
      return Promise.resolve()
   }

   return new Promise((resolve, reject) => {
      const timeoutId = setTimeout(() => {
         worker.removeEventListener("statechange", onStateChange)
         reject(new Error("Timed out waiting for service worker activation"))
      }, 1000)

      function onStateChange() {
         if (worker.state === "activated") {
            clearTimeout(timeoutId)
            worker.removeEventListener("statechange", onStateChange)
            resolve()
         }
      }

      worker.addEventListener("statechange", onStateChange)
   })
}

function waitForServiceWorkerController() {
   if (navigator.serviceWorker.controller) {
      return Promise.resolve()
   }

   return new Promise((resolve, reject) => {
      const timeoutId = setTimeout(() => {
         navigator.serviceWorker.removeEventListener("controllerchange", onControllerChange)
         reject(new Error("Timed out waiting for service worker controller"))
      }, 500)

      function onControllerChange() {
         clearTimeout(timeoutId)
         navigator.serviceWorker.removeEventListener("controllerchange", onControllerChange)
         resolve()
      }

      navigator.serviceWorker.addEventListener("controllerchange", onControllerChange)
   })
}

function pingServiceWorker() {
   const controller = navigator.serviceWorker.controller

   if (!controller) {
      throw new Error("No active service worker controller")
   }

   const requestId = crypto.randomUUID()

   return new Promise((resolve, reject) => {
      const timeoutId = setTimeout(() => {
         navigator.serviceWorker.removeEventListener("message", onMessage)
         reject(new Error("Timed out waiting for service worker PONG"))
      }, 5000)

      function onMessage(event) {
         const message = event.data

         if (message?.type !== "SW_PONG" || message.requestId !== requestId) {
            return
         }

         clearTimeout(timeoutId)
         navigator.serviceWorker.removeEventListener("message", onMessage)
         resolve()
      }

      navigator.serviceWorker.addEventListener("message", onMessage)

      controller.postMessage({
         type: "SW_PING",
         requestId
      })
   })
}

export async function initServiceWorker() {
   if (!globalThis.isSecureContext) {
        throw new Error("ZIP archive mode requires a secure browser context. Open the application over HTTPS or use a trusted local origin.")
   }

   if (!("serviceWorker" in navigator)) {
      throw new Error("Service workers are not supported")
   }

   navigator.serviceWorker.addEventListener("message", handleServiceWorkerMessage)

   const registration = await navigator.serviceWorker.register("/service_worker.js", {
      scope: "/",
      type: "module"
   })

   await waitForServiceWorkerActivation(registration)
   await waitForServiceWorkerController()
   await pingServiceWorker()

   return registration
}


export function waitForServiceWorkerAck(requestId) {
   return new Promise((resolve, reject) => {
      const timeout = setTimeout(() => {
         navigator.serviceWorker.removeEventListener("message", onMessage)
         reject(new Error("Timed out waiting for service worker ACK"))
      }, 3000)


      function onMessage(event) {
         if (event.data?.type !== "ACK") {
            return
         }

         if (event.data.requestId !== requestId) {
            return
         }

         clearTimeout(timeout)
         navigator.serviceWorker.removeEventListener("message", onMessage)
         resolve()
      }


      navigator.serviceWorker.addEventListener("message", onMessage)
   })
}


export async function registerFileConfigsInServiceWorker(files) {
   if (!globalThis.isSecureContext || !("serviceWorker" in navigator)) {
      return false
   }

   const registration = await navigator.serviceWorker.ready
   const sw = navigator.serviceWorker.controller || registration.active

   if (!sw) {
      throw new Error("No active service worker")
   }

   const requestId = crypto.randomUUID()
   sw.postMessage({
      requestId,
      type: "REGISTER_FILE_CONFIGS",
      files: files.map(serviceWorkerFileConfig)
   })

   await waitForServiceWorkerAck(requestId)
   return true
}

export async function registerE2eeKeyInServiceWorker(file, key) {
   const controller = navigator.serviceWorker?.controller
   if (!controller) throw new Error("Service worker is unavailable")
   await registerFileConfigsInServiceWorker([file])
   const requestId = crypto.randomUUID()
   const ack = waitForServiceWorkerAck(requestId)
   controller.postMessage({ type: "UNLOCK_E2EE_FILE", requestId, fileId: file.id, key })
   await ack
   unlockedE2eeFiles.set(file.id, file)
}

