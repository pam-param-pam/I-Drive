import { backendInstance } from "@/axios/networker.js"

export async function createQrSession() {
   let url = "/auth/qrcode"
   let response = await backendInstance.post(url, {}, {
      __skipAuth: true
   })
   return response.data
}


export async function changePassword(data) {
   let url = `/auth/password`
   let response = await backendInstance.patch(url, data)
   return response.data
}


export async function registerUser(data) {
   let url = "/auth/register"
   let response = await backendInstance.post(url, data, {
      __skipAuth: true,
      __displayErrorToast: false
   })
   return response.data
}


export async function logoutUser(token) {
   let url = "/auth/token/logout"
   let response = await backendInstance.post(url, {}, {
      headers: {
         "Authorization": "token " + token
      }
   })
   return response.data
}


export async function getQrSessionDeviceInfo(sessionId) {
   let url = `/auth/qrcode/${sessionId}`
   let response = await backendInstance.get(url, {
      __displayErrorToast: false
   })
   return response.data
}


export async function closePendingQrSession(sessionId) {
   let url = `/auth/qrcode/${sessionId}`
   let response = await backendInstance.delete(url, {
      __displayErrorToast: false
   })
   return response.data
}


export async function approveQrSession(sessionId, longLived = false) {
   let url = `/auth/qrcode/${sessionId}`
   let response = await backendInstance.patch(url, {
      long_lived: longLived
   }, {
      __displayErrorToast: false
   })
   return response.data
}


export async function getActiveDevices() {
   let url = `/auth/devices`
   let response = await backendInstance.get(url)
   return response.data
}


export async function revokeDevice(deviceId) {
   let url = `/auth/devices/${deviceId}`
   let response = await backendInstance.delete(url)
   return response.data
}


export async function logoutAllDevices() {
   let url = `/auth/devices/logout-all`
   let response = await backendInstance.post(url)
   return response.data
}


export async function loginUser(data) {
   let url = "/auth/token/login"
   let response = await backendInstance.post(url, data, {
      __skipAuth: true,
      __displayErrorToast: false
   })
   return response.data
}

export async function enrollTwoFactor(data) {
   let response = await backendInstance.post("/auth/2fa/enroll", data)
   return response.data
}

export async function confirmTwoFactorEnrollment(data) {
   let response = await backendInstance.post("/auth/2fa/enroll/confirm", data)
   return response.data
}

export async function disableTwoFactor(data) {
   let response = await backendInstance.post("/auth/2fa/disable", data)
   return response.data
}
