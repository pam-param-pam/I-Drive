import JSChaCha20 from "js-chacha20"
import { encryptionMethod } from "@/utils/constants.js"
import { attachmentType } from "@/transfers/upload/constants.js"

export function bytesToBase64(iv) {
   // First, convert the Uint8Array to a regular binary string
   let binary = ""
   iv.forEach((byte) => binary += String.fromCharCode(byte))

   // Then, encode the binary string in Base64
   return btoa(binary)
}

export function generateKey(method) {
   if (method === encryptionMethod.NotEncrypted) {
      return null
   }
   let key = crypto.getRandomValues(new Uint8Array(32))
   return bytesToBase64(key)
}

export function generateIv(method) {
   let iv
   if (method === encryptionMethod.AesCtr) {
      iv = crypto.getRandomValues(new Uint8Array(16))
   } else if (method === encryptionMethod.ChaCha20) {
      iv = crypto.getRandomValues(new Uint8Array(12))
   } else if (method === encryptionMethod.NotEncrypted) {
      return null
   } else {
      throw Error(`unable to match encryptionMethod: ${method}`)
   }
   return bytesToBase64(iv)
}

function base64ToUint8Array(base64) {
   let binaryString = window.atob(base64)
   let len = binaryString.length
   let bytes = new Uint8Array(len)
   for (let i = 0; i < len; i++) {
      bytes[i] = binaryString.charCodeAt(i)
   }
   return bytes
}


export async function encryptWithAesCtr(file, base64Key, base64IV, bytesToSkip) {
   let key = base64ToUint8Array(base64Key)
   let iv = base64ToUint8Array(base64IV)

   iv = incrementIV(iv, bytesToSkip)
   const counterOffset = bytesToSkip % 16

   let algorithm = { name: "AES-CTR", counter: iv, length: 128 }
   let cryptoKey = await crypto.subtle.importKey(
      "raw",
      key,
      algorithm,
      false,
      ["encrypt"]
   )

   let arrayBuffer = await file.arrayBuffer()
   if (counterOffset) {
      const padded = new Uint8Array(counterOffset + arrayBuffer.byteLength)
      padded.set(new Uint8Array(arrayBuffer), counterOffset)
      arrayBuffer = padded.buffer
   }
   let encryptedArrayBuffer = await crypto.subtle.encrypt(
      algorithm,
      cryptoKey,
      arrayBuffer
   )

   return new Blob([new Uint8Array(encryptedArrayBuffer).slice(counterOffset)])
}


export async function encryptWithChaCha20(file, base64Key, base64IV, bytesToSkip) {

   let key = base64ToUint8Array(base64Key)
   let iv = base64ToUint8Array(base64IV)

   let counter = calculateCounter(bytesToSkip)
   let arrayBuffer = await file.arrayBuffer()
   const counterOffset = bytesToSkip % 64
   if (counterOffset) {
      const padded = new Uint8Array(counterOffset + arrayBuffer.byteLength)
      padded.set(new Uint8Array(arrayBuffer), counterOffset)
      arrayBuffer = padded.buffer
   }

   let encryptedData = new JSChaCha20(key, iv, counter).encrypt(new Uint8Array(arrayBuffer))

   return new Blob([new Uint8Array(encryptedData).slice(counterOffset)])
}


// Calculate iv for AES CTR
function incrementIV(iv, bytesToSkip) {
   if (bytesToSkip === 0) {
      return iv
   }

   let ivArray = new Uint8Array(iv)

   // Calculate how many blocks have been processed
   let blocksProcessed = Math.floor(bytesToSkip / 16)

   let carry = BigInt(blocksProcessed)
   for (let i = 15; i >= 0 && carry; i--) {
      const sum = BigInt(ivArray[i]) + (carry & 255n)
      ivArray[i] = Number(sum & 255n)
      carry = (carry >> 8n) + (sum >> 8n)
   }
   if (carry) throw new Error("AES CTR counter overflow")

   return ivArray

}


// Calculate counter for ChaCha20
function calculateCounter(bytesToSkip) {
   if (bytesToSkip === 0) {
      return 0
   }
   // ChaCha20 block size is 64 bytes
   return Math.floor(bytesToSkip / 64)

}


export async function encryptAttachment(attachment, fileState) {
   let fileObj = attachment.fileObj

   let bytesToSkip = 0
   let iv
   let key
   if (attachment.type === attachmentType.file) {
      bytesToSkip = attachment.offset
      iv = fileState.iv
      key = fileState.key
   } else {
      if (fileObj.encryptionMethod !== encryptionMethod.NotEncrypted) {
         iv = generateIv(fileObj.encryptionMethod)
         key = generateKey(fileObj.encryptionMethod)
         attachment.iv = iv
         attachment.key = key
      }
   }

   return await encrypt(attachment.rawBlob, fileObj.encryptionMethod, key, iv, bytesToSkip)

}


export async function encrypt(rawBlob, method, key, iv, bytesToSkip) {
   if (typeof rawBlob === "string") {
      rawBlob = new Blob([rawBlob])
   }

   if (method === encryptionMethod.NotEncrypted) {
      return rawBlob
   }

   if (method === encryptionMethod.ChaCha20) {
      return await encryptWithChaCha20(rawBlob, key, iv, bytesToSkip)

   } else if (method === encryptionMethod.AesCtr) {
      return await encryptWithAesCtr(rawBlob, key, iv, bytesToSkip)

   } else {
      console.warn("encrypt: invalid encryptionMethod: " + method)
   }


}
