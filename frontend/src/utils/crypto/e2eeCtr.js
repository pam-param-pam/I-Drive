export async function transformE2eeBytes(bytes, key, initialCounter, offset, operation) {
   if (!Number.isSafeInteger(offset) || offset < 0) throw new Error("Invalid E2EE byte offset")
   if (initialCounter.byteLength !== 16) throw new Error("Invalid E2EE counter")
   const blockOffset = Math.floor(offset / 16)
   const skip = offset % 16
   const counter = new Uint8Array(initialCounter)
   let carry = BigInt(blockOffset)
   for (let i = 15; i >= 8; i--) {
      const sum = BigInt(counter[i]) + (carry & 255n)
      counter[i] = Number(sum & 255n)
      carry = (carry >> 8n) + (sum >> 8n)
   }
   if (carry) throw new Error("E2EE counter exhausted")
   const remainingBlocks = BigInt(Math.ceil((skip + bytes.byteLength) / 16))
   let lowCounter = 0n
   for (let i = 8; i < 16; i++) lowCounter = (lowCounter << 8n) | BigInt(counter[i])
   if (lowCounter + remainingBlocks > (1n << 64n)) throw new Error("E2EE counter exhausted")
   const input = new Uint8Array(skip + bytes.byteLength)
   input.set(bytes, skip)
   const output = new Uint8Array(await crypto.subtle[operation]({ name: "AES-CTR", counter, length: 64 }, key, input))
   return output.slice(skip)
}
