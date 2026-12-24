import sodium from "libsodium-wrappers-sumo"

self.onmessage = async event => {
   const { id, phrase, salt, memoryKiB, passes } = event.data
   try {
      await sodium.ready
      const master = sodium.crypto_pwhash(32, phrase, new Uint8Array(salt), passes,
         memoryKiB * 1024, sodium.crypto_pwhash_ALG_ARGON2ID13)
      self.postMessage({ id, master }, [master.buffer])
   } catch (error) {
      self.postMessage({ id, error: error?.message || String(error) })
   }
}
