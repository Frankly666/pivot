/** Presentation hint only. The server independently authenticates every request. */
export const NATIVE_MAGPIE_PATH = '/magpie/'

export function isCloud() {
  return typeof document !== 'undefined' && !!document.querySelector('meta[name="pivot-cloud"][content="1"]')
}

export function isIntranetHttp() {
  return typeof document !== 'undefined' && !!document.querySelector('meta[name="pivot-intranet-http"][content="1"]')
}

export function isRestrictedCloud() {
  return isCloud() && !isIntranetHttp()
}

export function hasNativeMagpie() {
  return isCloud() && !!document.querySelector('meta[name="pivot-native-magpie"][content="/magpie/"]')
}
