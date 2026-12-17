/** Presentation hint only. The server independently authenticates every request. */
export function isCloud() {
  return typeof document !== 'undefined' && !!document.querySelector('meta[name="pivot-cloud"][content="1"]')
}

export function isIntranetHttp() {
  return typeof document !== 'undefined' && !!document.querySelector('meta[name="pivot-intranet-http"][content="1"]')
}
