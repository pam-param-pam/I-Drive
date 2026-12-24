import { useMainStore } from "@/stores/mainStore.js"
import { registerE2eeKeyInServiceWorker } from "@/utils/serviceWorkerUtils.js"

export const E2EE_MEMORY_KIB = 65536
export const E2EE_PASSES = 3

export class IncorrectE2eePhraseError extends Error {
   constructor() {
      super("Incorrect decryption phrase")
      this.name = "IncorrectE2eePhraseError"
   }
}

export class E2eeDecryptionRequiredError extends Error {
   constructor() {
      super("This file requires E2EE decryption")
      this.name = "E2eeDecryptionRequiredError"
   }
}

let words

export async function generateDecryptionPhrase() {
   if (!words) {
      const { default: wordlistText } = await import("@/assets/eff_large_wordlist.txt?raw")
      const loadedWords = wordlistText.trim().split(/\r?\n/).map(line => line.split(/\s+/)[1])
      if (loadedWords.length !== 7776 || new Set(loadedWords).size !== 7776 || loadedWords.some(word => !/^[a-z]+(?:-[a-z]+)*$/.test(word))) {
         throw new Error("Invalid EFF wordlist")
      }
      words = loadedWords
   }
   const result = []
   const count = words.length
   const limit = Math.floor(65536 / count) * count
   while (result.length < 7) {
      const value = crypto.getRandomValues(new Uint16Array(1))[0]
      if (value < limit) result.push(words[value % count])
   }
   return result.join(" ")
}

export function normalizeDecryptionPhrase(value) {
   return value.trim().replace(/\s+/g, " ")
}

export function bytesToBase64(bytes) {
   return btoa(String.fromCharCode(...bytes))
}

export function base64ToBytes(value) {
   return Uint8Array.from(atob(value), char => char.charCodeAt(0))
}

let kdfWorker
let requestId = 0
const pending = new Map()

function deriveMaster(phrase, salt, memoryKiB, passes) {
   if (!kdfWorker) {
      kdfWorker = new Worker(new URL("../../workers/e2eeKdfWorker.js", import.meta.url), { type: "module" })
      kdfWorker.onmessage = ({ data }) => {
         const item = pending.get(data.id)
         if (!item) return
         pending.delete(data.id)
         if (data.error) item.reject(new Error(data.error))
         else item.resolve(new Uint8Array(data.master))
      }
      kdfWorker.onerror = error => {
         for (const item of pending.values()) item.reject(error)
         pending.clear()
         kdfWorker.terminate()
         kdfWorker = null
      }
   }
   const id = ++requestId
   return new Promise((resolve, reject) => {
      pending.set(id, { resolve, reject })
      kdfWorker.postMessage({ id, phrase, salt, memoryKiB, passes })
   })
}

async function deriveSubkey(master, label, usage, algorithm) {
   const hkdfKey = await crypto.subtle.importKey("raw", master, "HKDF", false, ["deriveKey"])
   return crypto.subtle.deriveKey({ name: "HKDF", hash: "SHA-256", salt: new Uint8Array(0),
      info: new TextEncoder().encode(`IDrive E2EE v1 ${label}`) }, hkdfKey, algorithm, false, usage)
}

async function deriveKeys(phrase, salt) {
   const master = await deriveMaster(phrase, salt, E2EE_MEMORY_KIB, E2EE_PASSES)
   try {
      const encryptionKey = await deriveSubkey(master, "encryption", ["encrypt", "decrypt"], { name: "AES-CTR", length: 256 })
      const verifierKey = await deriveSubkey(master, "verifier", ["sign"], { name: "HMAC", hash: "SHA-256", length: 256 })
      return { encryptionKey, verifierKey }
   } finally {
      master.fill(0)
   }
}

async function computeVerifier(verifierKey, frontendId) {
   const input = new TextEncoder().encode(`IDrive E2EE verifier v1:${frontendId}`)
   return new Uint8Array(await crypto.subtle.sign("HMAC", verifierKey, input)).slice(0, 16)
}

export async function createE2eeFileSecrets(phrase, frontendId) {
   const salt = crypto.getRandomValues(new Uint8Array(16))
   const counter = crypto.getRandomValues(new Uint8Array(16))
   const { encryptionKey, verifierKey } = await deriveKeys(phrase, salt)
   const verifier = await computeVerifier(verifierKey, frontendId)
   return {
      key: encryptionKey,
      counter,
      metadata: {
         e2ee: {
            salt: bytesToBase64(salt),
            counter: bytesToBase64(counter),
            verifier: bytesToBase64(verifier)
         }
      }
   }
}

export async function unlockE2eeFile(file, phrase) {
   const metadata = file.e2ee
   if (!metadata?.salt || !metadata?.verifier || !metadata?.frontend_id) throw new Error("Missing E2EE metadata")
   const { encryptionKey, verifierKey } = await deriveKeys(normalizeDecryptionPhrase(phrase), base64ToBytes(metadata.salt))
   const actual = await computeVerifier(verifierKey, metadata.frontend_id)
   const expected = base64ToBytes(metadata.verifier)
   let different = actual.length ^ expected.length
   for (let i = 0; i < actual.length; i++) different |= actual[i] ^ (expected[i] || 0)
   if (different) throw new IncorrectE2eePhraseError()
   return encryptionKey
}

export async function requestE2eeUnlock(file) {
   if (!file?.end_to_end_encryption) return
   const store = useMainStore()
   for (const phrase of store.e2eeDecryptionPhrases) {
      try {
         const key = await unlockE2eeFile(file, phrase)
         await registerE2eeKeyInServiceWorker(file, key)
         return
      } catch (error) {
         if (!(error instanceof IncorrectE2eePhraseError)) throw error
      }
   }
   return new Promise((resolve, reject) => {
      store.showHover({
         prompt: "UnlockE2eeFile",
         props: { fileName: file.name },
         confirm: async phrase => {
            const key = await unlockE2eeFile(file, phrase)
            await registerE2eeKeyInServiceWorker(file, key)
            store.addE2eeDecryptionPhrase(phrase)
            resolve()
         },
         cancel: () => reject(new E2eeDecryptionRequiredError())
      })
   })
}
