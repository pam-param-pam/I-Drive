import { useMainStore } from "@/stores/mainStore.js"
import { v4 as uuidv4 } from "uuid"
import { canUpload } from "@/api/user.js"
import { UploadRuntime } from "@/transfers/upload/UploadRuntime.js"
import { showToast } from "@/utils/common.js"
import { checkFileDepth, checkFilesSizes } from "@/transfers/upload/utils/uploadHelper.js"
import { watch } from "vue"
import { UploadQueues } from "@/transfers/upload/UploadQueues.js"
import { DiscordUploadPool } from "@/transfers/upload/DiscordUploadPool.js"
import { DiscordResponseStage } from "@/transfers/upload/workers/DiscordResponseStage.js"
import { BackendFileConsumer } from "@/transfers/upload/workers/BackendFileConsumer.js"
import { RequestProducer } from "@/transfers/upload/workers/RequestProducer.js"
import { InternetProbe } from "@/transfers/shared/InternetProbe.js"
import { beforeUnloadEvent } from "@/transfers/shared/helper.js"
import { uploadState, uploadType } from "@/transfers/upload/constants.js"
import { useTransferStore } from "@/stores/transferStore.js"
import { createE2eeFileSecrets, generateDecryptionPhrase } from "@/utils/crypto/e2ee.js"

/*
FileProcessorWorker
   -> fileQueue
      -> RequestProducer
         -> requestQueue
            -> DiscordUploadConsumer x N
               -> discordResponseQueue
                  -> DiscordResponseConsumer
                     -> backendFileQueue
                        -> BackendFileConsumer
*/

export class Uploader {
   constructor() {
      this.mainStore = useMainStore()
      this.transferStore = useTransferStore()

      this.uploadRuntime = null
      this.queues = null

      this.fileProcessorWorker = null
      this.fileProcessorMessageChain = Promise.resolve()
      this.fileProcessorGeneration = 0
      this.e2eePhrases = new Map()

      this.requestProducer = null
      this.uploadPool = null
      this.discordResponseConsumer = null
      this.backendFileConsumer = null

      this.internetProbe = new InternetProbe({
         onRestored: () => this._onInternetRestored() //todo
      })

      watch(
         () => this.mainStore.settings.concurrentUploadRequests,
         value => this.setUploadConcurrency(value)
      )

      // this.startQueueStatsLogging()
   }

   startQueueStatsLogging() {
      if (this._logInterval) return

      this._logInterval = setInterval(() => {
         this.logQueueStats()
      }, 1000)
   }

   stopQueueStatsLogging() {
      if (!this._logInterval) return

      clearInterval(this._logInterval)
      this._logInterval = null
   }

   logQueueStats() {
      if (!this.queues) return

      this.queues.logStats()
   }

   async startUploadWithChecks(type, folderContext, filesList) {
      const res = await canUpload(folderContext)
      if (!res.can_upload) return

      const maxFolderDepth = this.mainStore.config.maxFolderDepth
      const depth = await checkFileDepth(filesList, maxFolderDepth)

      if (depth) {
         showToast("error", "toasts.fileDepthTooBig", {}, { max: maxFolderDepth, current: depth })
         return
      }

      const proceed = async () => {
         if (this.mainStore.settings.endToEndEncryption) {
            if (this.mainStore.settings.encryptionMethod === 0) {
               showToast("error", "settings.e2eeRequiresEncryption")
               return
            }
            const phrase = await generateDecryptionPhrase()
            this.mainStore.showHover({
               prompt: "SaveE2eePhrase",
               props: { phrase },
               confirm: () => {
                  this.mainStore.addE2eeDecryptionPhrase(phrase)
                  return this.startUpload(type, folderContext, filesList, res.lockFrom, phrase)
               },
               skip: () => this.startUpload(type, folderContext, filesList, res.lockFrom)
            })
         } else {
            await this.startUpload(type, folderContext, filesList, res.lockFrom)
         }
      }

      if (await checkFilesSizes(filesList)) {
         this.mainStore.showHover({
            prompt: "notOptimizedForSmallFiles",
            confirm: proceed
         })
      } else {
         await proceed()
      }
   }

   async startUpload(type, folderContext, filesList, lockFrom, e2eePhrase = null) {
      this.initRuntimeUpload()
      this.initQueues()
      this.startConsumers()
      this.startProducer()

      if (this.uploadRuntime.uploadState === uploadState.idle) {
         this.uploadRuntime.setUploadingState(uploadState.uploading)
      }

      this.processNewFiles(type, folderContext, filesList, lockFrom, e2eePhrase)
   }

   initRuntimeUpload() {
      if (this.uploadRuntime) return

      this.uploadRuntime = new UploadRuntime({ uploadFinishCallback: () => this.onUploadSessionFinished() })

      this.uploadRuntime.onGlobalStateChange(snapshot => {
         this.transferStore.onUploadGlobalStateChange(snapshot)
      })

      this.uploadRuntime.onFileChange(["status", "progress", "error", "fileObj", "frontendId"], ({ frontendId, field, current }) => {
         this.transferStore.updateUploadFileField(frontendId, field, current)
      })

      this.uploadRuntime.onFileFinished(frontendId => {
         this.transferStore.onUploadFileSaved(frontendId)
      })

      this.uploadRuntime.onTransferStateChange((newState, prevState) => {
         if (newState === uploadState.noInternet) {
            this.internetProbe.start()
         } else if (prevState === uploadState.noInternet) {
            this.internetProbe.stop()
         }
      })
   }

   initQueues() {
      if (!this.queues) {
         this.queues = new UploadQueues()
      } else {
         this.queues.openAll()
      }
   }

   startProducer() {
      if (!this.requestProducer) {
         this.requestProducer = new RequestProducer({
            uploadRuntime: this.uploadRuntime,
            fileQueue: this.queues.fileQueue,
            requestQueue: this.queues.requestQueue,
            requestMoreFiles: this.requestMoreFiles.bind(this)
         })
      }

      if (!this.requestProducer.isRunning()) {
         this.requestProducer.run().catch(err => {
            console.error("RequestProducer crashed", err)
            this.uploadRuntime.setUploadingState(uploadState.error)
         })
      }
   }

   startConsumers() {
      this.startUploadPool()
      this.startDiscordResponseConsumer()
      this.startBackendFileConsumer()
   }

   startUploadPool() {
      if (!this.uploadPool) {
         this.uploadPool = new DiscordUploadPool({
            requestQueue: this.queues.requestQueue,
            discordResponseQueue: this.queues.discordResponseQueue,
            uploadRuntime: this.uploadRuntime
         })
      }

      this.uploadPool.setConcurrency(this.mainStore.settings.concurrentUploadRequests)
   }

   startDiscordResponseConsumer() {
      if (!this.discordResponseConsumer) {
         this.discordResponseConsumer = new DiscordResponseStage({
            discordResponseQueue: this.queues.discordResponseQueue,
            backendFileQueue: this.queues.backendFileQueue,
            uploadRuntime: this.uploadRuntime
         })
      }

      if (!this.discordResponseConsumer.isRunning()) {
         this.discordResponseConsumer.run().catch(err => {
            console.error("DiscordResponseConsumer crashed", err)
            this.uploadRuntime.setUploadingState(uploadState.error)
         })
      }
   }

   startBackendFileConsumer() {
      if (!this.backendFileConsumer) {
         this.backendFileConsumer = new BackendFileConsumer({
            backendFileQueue: this.queues.backendFileQueue,
            uploadRuntime: this.uploadRuntime
         })
      }

      if (!this.backendFileConsumer.isRunning()) {
         this.backendFileConsumer.run().catch(err => {
            console.error("BackendFileConsumer crashed", err)
            this.uploadRuntime.setUploadingState(uploadState.error)
         })
      }
   }

   setUploadConcurrency(target) {
      this.uploadPool?.setConcurrency(target)
   }

   ensureQueuesOpen() {
      this.queues.openAll()
   }

   processNewFiles(typeOfUpload, folderContext, filesList, lockFrom, e2eePhrase = null) {
      const uploadId = uuidv4()
      if (e2eePhrase) this.e2eePhrases.set(uploadId, e2eePhrase)
      const encryptionMethod = this.mainStore.settings.encryptionMethod
      const parentPassword = this.mainStore.getFolderPassword(lockFrom)

      this.ensureFileProcessorWorker()

      this.uploadRuntime.setFileProcessorDone(false)
      this.uploadRuntime.setPendingWorkerFilesLength(this.uploadRuntime.pendingWorkerFilesLength + filesList.length)
      this.uploadRuntime.updateAllBytesToTransfer(this.calculateTotalBytes(typeOfUpload, filesList))

      this.fileProcessorWorker.postMessage({
         type: "init",
         typeOfUpload,
         folderContext,
         filesList,
         uploadId,
         endToEndEncryption: e2eePhrase !== null,
         encryptionMethod,
         parentPassword,
         lockFrom
      })

      this.requestMoreFiles()
   }

   ensureFileProcessorWorker() {
      if (this.fileProcessorWorker) return

      this.fileProcessorWorker = new Worker(new URL("../../workers/fileProcessorWorker.js", import.meta.url), { type: "module" })
      const generation = this.fileProcessorGeneration

      this.fileProcessorWorker.onmessage = event => {
         this.fileProcessorMessageChain = this.fileProcessorMessageChain.then(async () => {
            if (generation !== this.fileProcessorGeneration || !this.uploadRuntime || !this.queues) return
            const msg = event.data
            try {
               if (msg.type === "crash") {
                  console.error("fileProcessorWorker crashed", msg.error)
                  this.uploadRuntime.setUploadingState(uploadState.error)
                  return
               }

               const { files, done } = msg.data

               if (!done) {
                  this.initQueues()
                  this.startConsumers()
                  this.startProducer()
               }

               if (files?.length) {
                  for (const file of files) {
                     this.uploadRuntime.registerFile(file)
                     if (file.fileObj.endToEndEncryption) {
                        const phrase = this.e2eePhrases.get(file.fileObj.uploadId)
                        if (!phrase) throw new Error("Missing E2EE decryption phrase for queued upload")
                        const secrets = await createE2eeFileSecrets(phrase, file.fileObj.frontendId)
                        if (generation !== this.fileProcessorGeneration) return
                        const fileState = this.uploadRuntime.getFileState(file.fileObj.frontendId)
                        fileState.e2eeKey = secrets.key
                        fileState.e2eeCounter = secrets.counter
                        file.fileObj.e2eeMetadata = secrets.metadata
                     }
                     this.uploadRuntime.setPendingWorkerFilesLength(this.uploadRuntime.pendingWorkerFilesLength - 1)
                     await this.queues.fileQueue.put(file)
                     if (generation !== this.fileProcessorGeneration) return
                  }
               }

               if (done) {
                  this.queues.fileQueue.close()
                  this.uploadRuntime.setFileProcessorDone(true)
               }
            } catch (err) {
               if (generation !== this.fileProcessorGeneration) return
               console.error("fileProcessorWorker onmessage crashed", err)
               this.uploadRuntime.setUploadingState(uploadState.error)
            }
         })
      }
   }

   calculateTotalBytes(typeOfUpload, filesList) {
      let totalBytes = 0

      for (const item of filesList) {
         if (typeOfUpload === uploadType.dragAndDropInput) {
            totalBytes += item.file.size
         } else {
            totalBytes += item.size
         }
      }

      return totalBytes
   }

   requestMoreFiles() {
      this.fileProcessorWorker.postMessage({ type: "produce" })
   }

   // todo we need to fix this queue opening madness
   pauseAll() {
      if (this.uploadRuntime.uploadState !== uploadState.uploading) return

      this.uploadRuntime.setUploadingState(uploadState.paused)
      this.queues.requestQueue.open()
      this.uploadPool.abortAllUploadRequests()
      //yes we technically should close the queue if needed (if we indeed had just opened it but oh well)
   }

   resumeAll() {
      if (this.uploadRuntime.uploadState !== uploadState.paused) return

      this.uploadRuntime.setUploadingState(uploadState.uploading)
   }

   retrySaveFailedFiles() {
      if (this.uploadRuntime.uploadState !== uploadState.uploading) return
      //here we must only open the needed queues

      this.queues.backendFileQueue.open()
      this.startBackendFileConsumer()
      return this.backendFileConsumer.retryFailedFiles().finally(() => {
         this.queues.backendFileQueue.close()
      })
   }

   retryFailedRequests() {
      if (this.uploadRuntime.uploadState !== uploadState.uploading) return

      this.ensureQueuesOpen()
      this.uploadPool.retryFailedUploads().then(() => {
         this.startConsumers()
         this.queues.fileQueue.close()
         this.queues.requestQueue.close()
      })
   }

   retryGoneFile(frontendId) {
      if (this.uploadRuntime.uploadState !== uploadState.uploading) return

      this.ensureQueuesOpen()

      let file = this.requestProducer.getGoneFile(frontendId)
      if (file) {
         this.queues.fileQueue.put(file).then(() => {
            this.queues.fileQueue.close()
            this.startProducer()
         })
      }
      this.startConsumers()
      this.uploadPool.retryGoneFile(frontendId)
   }

   dismissFile(frontendId) {
      this.uploadRuntime.finishExistingFile(frontendId)
      //todo remove from failed lists in workers
   }

   onUploadSessionFinished() {
      this.cleanup().then(() => {
         showToast("success", "toasts.uploadFinished")
      })
   }

   async cleanup() {
      this.fileProcessorGeneration++
      this.fileProcessorMessageChain = Promise.resolve()
      this.e2eePhrases.clear()
      window.removeEventListener("beforeunload", beforeUnloadEvent) //todo

      if (this.uploadPool) {
         await this.uploadPool.stopAll()
         this.uploadPool = null
      }

      if (this.discordResponseConsumer) {
         await this.discordResponseConsumer.stop()
         this.discordResponseConsumer = null
      }

      if (this.backendFileConsumer) {
         await this.backendFileConsumer.stop()
         this.backendFileConsumer = null
      }

      if (this.requestProducer) {
         await this.requestProducer.stop()
         this.requestProducer = null
      }

      if (this.queues) {
         this.queues.closeAll()
         this.queues = null
      }

      if (this.fileProcessorWorker) {
         this.fileProcessorWorker.terminate()
         this.fileProcessorWorker = null
      }

      this.internetProbe.stop()
      this.stopQueueStatsLogging()

      this.uploadRuntime = null
      this.transferStore.cleanupUpload()
   }

   async abortAll() {
      this.fileProcessorGeneration++
      this.fileProcessorMessageChain = Promise.resolve()
      this.e2eePhrases.clear()
      if (this.uploadRuntime.uploadState === uploadState.aborting) return
      this.uploadRuntime.setUploadingState(uploadState.aborting)
      await this.backendFileConsumer.saveFilesIfNeeded()

      window.removeEventListener("beforeunload", beforeUnloadEvent)

      if (this.uploadPool) {
         await this.uploadPool.killAll()
         this.uploadPool = null
      }

      if (this.discordResponseConsumer) {
         await this.discordResponseConsumer.kill()
         this.discordResponseConsumer = null
      }

      if (this.backendFileConsumer) {
         await this.backendFileConsumer.kill()
         this.backendFileConsumer = null
      }

      if (this.requestProducer) {
         await this.requestProducer.kill()
         this.requestProducer = null
      }

      if (this.queues) {
         this.queues.closeAll()
         this.queues = null
      }

      if (this.fileProcessorWorker) {
         this.fileProcessorWorker.terminate()
         this.fileProcessorWorker = null
      }

      this.internetProbe.stop()
      this.stopQueueStatsLogging()

      this.uploadRuntime = null
      this.transferStore.cleanupUpload()
      showToast("success", "toasts.uploadAborted")
   }

   _onInternetRestored() {
      if (this.uploadRuntime?.uploadState !== uploadState.noInternet) return
      this.uploadRuntime.setUploadingState(uploadState.uploading)
   }
}

let _uploaderInstance = null


export function getUploader() {
   if (!_uploaderInstance) {
      _uploaderInstance = new Uploader()
   }
   return _uploaderInstance
}
