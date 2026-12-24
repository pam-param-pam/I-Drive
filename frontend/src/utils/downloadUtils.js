import { useMainStore } from "@/stores/mainStore.js"
import { getDownloader } from "@/transfers/downloads/Downloader.js"
import { createZIP } from "@/api/item.js"
import { createShareZIP } from "@/api/share.js"
import { buildResourcePasswords, showToast } from "@/utils/common.js"
import { useWebSocketStore } from "@/stores/websocketStore.js"
import { ClientsideDecryptionMethod } from "@/utils/constants.js"
import { FilePickerNotSupported } from "@/transfers/downloads/utils/helper.js"
import { isAxiosError } from "axios"
import buttons from "@/utils/buttons.js"
import { requestE2eeUnlock } from "@/utils/crypto/e2ee.js"
import { backendInstance } from "@/axios/networker.js"

function isDownloadAborted(error) {
   return error?.name === "AbortError" || error?.code === "ABORT_ERR" || error?.code === "ERR_CANCELED" ||
      error?.aborted === true || (typeof error?.message === "string" && error.message.toLowerCase().includes("aborted"))
}

export async function smartDownload({ shareToken = null, useSW = null } = {}) {
   try {
      buttons.loading("download")

      const mainStore = useMainStore()
      const wsStore = useWebSocketStore()

      const selected = mainStore.selected
      const isSingleFile = mainStore.selectedCount === 1 && !selected[0].isDir
      const backendDecryptNormal = mainStore.settings.clientsideDecryptionMethod === ClientsideDecryptionMethod.NO_DECRYPTION
      const requiresClientSideDownload = mainStore.settings.clientsideDecryptionMethod !== ClientsideDecryptionMethod.NO_DECRYPTION || shareToken || (isSingleFile && selected[0].end_to_end_encryption)
      const swActive = mainStore.swActive

      const useClientSideDecryption = requiresClientSideDownload && swActive && useSW !== false
      if (isSingleFile) {
         await downloadSingleFile({
            file: selected[0],
            wsStore,
            useClientSideDecryption,
            backendDecryptNormal,
            shareToken
         })
         return
      }

      await downloadZip({
         ids: selected.map(item => item.id),
         resourcePasswords: buildResourcePasswords(selected),
         useClientSideDecryption,
         shareToken
      })
   } finally {
      buttons.done("download")
   }
}


async function downloadSingleFile({ file, wsStore, useClientSideDecryption, backendDecryptNormal, shareToken }) {
   if (shareToken) {
      wsStore.send("share", JSON.stringify({ type: "file_download", args: { file_id: file.id } }))
   }

   if (file.end_to_end_encryption) {
      if (!useClientSideDecryption) {
         showToast("error", "toasts.e2eeRequiresServiceWorker")
         return
      }
      try {
         await requestE2eeUnlock(file)
         await getDownloader().downloadFile(file, { backendDecryptNormal })
      } catch (error) {
         if (!isDownloadAborted(error)) showToast("error", error.message || String(error))
      }
      return
   }

   if (useClientSideDecryption) {
      try {
         await getDownloader().downloadFile(file)
         return
      } catch (error) {
         if (isDownloadAborted(error)) return
         console.warn("Client-side file download failed", error)
         if (!(error instanceof FilePickerNotSupported || isAxiosError(error))) {
            showToast("error", error?.message ?? String(error))
            return
         }
      }
   }

   window.open(`${file.download_url}&download=true`, "_blank")
   showToast("success", "toasts.downloadingSingle", {}, { name: file.name })
}


async function downloadZip({ ids, resourcePasswords, useClientSideDecryption, shareToken }) {

   if (useClientSideDecryption) {
      console.log("requiresClientSideDownload")
      try {
         await getDownloader().downloadZip(ids, shareToken, resourcePasswords)
         return
      } catch (error) {
         if (isDownloadAborted(error) || isUnsupportedE2eeZip(error)) return

         console.warn("Client-side ZIP download failed", error)
         if (!(error instanceof FilePickerNotSupported || isAxiosError(error))) {
            showToast("error", error?.message ?? String(error))
            return
         }
      }
   }

   const response = !shareToken
      ? await createZIP({ ids, resourcePasswords })
      : await createShareZIP(shareToken, { ids, resourcePasswords })
   try {
      await backendInstance.get(response.download_url, {
         headers: { Range: "bytes=0-0" },
         responseType: "arraybuffer",
         baseURL: ""
      })
   } catch (error) {
      if (isUnsupportedE2eeZip(error)) return

      throw error
   }
   window.open(response.download_url, "_blank")
   showToast("success", "toasts.downloadingZIP")
}

function isUnsupportedE2eeZip(error) {
   return isAxiosError(error) && error.response?.status === 400 &&
      error.response?.data?.details === "ZIP download does not support end to end encrypted files"
}
