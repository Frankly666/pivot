import { browserPreferences } from '../../lib/prefs'
import type { KernelTransport } from '../../lib/transport'
import { getSharedTransport } from '../../entities/conversation/conversationTransport'

export const api: KernelTransport = getSharedTransport()
const deviceKey = 'pivot2.feedback.device'

export function randomId() {
  // Also works for desktop HTTP previews without crypto.randomUUID.
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 15) | 64
  bytes[8] = (bytes[8] & 63) | 128
  return Array.from(bytes, (v, i) =>
    ([4, 6, 8, 10].includes(i) ? '-' : '') + v.toString(16).padStart(2, '0')).join('')
}

export function device() {
  const value = browserPreferences.read(deviceKey)
  if (value) return value
  const id = randomId()
  browserPreferences.write(deviceKey, id)
  return id
}

export function validate(files: File[]) {
  if (files.length > 6) return '最多添加 6 张截图'
  if (files.some(f => !f.size || !['image/png', 'image/jpeg'].includes(f.type))) return '请选择 PNG 或 JPEG 图片'
  if (files.some(f => f.size > 8 * 1024 ** 2)) return '单张截图不能超过 8 MB'
  if (files.reduce((n, f) => n + f.size, 0) > 12 * 1024 ** 2) return '截图合计不能超过 12 MB'
  return ''
}

export function clipboardImages(data: DataTransfer) {
  const files = Array.from(data.files).filter(f => f.type.startsWith('image/'))
  if (files.length) return files
  return Array.from(data.items).flatMap(item => {
    const file = item.type.startsWith('image/') && item.getAsFile()
    return file ? [file] : []
  })
}

export function encode(image: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result).split(',')[1])
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(image)
  })
}
