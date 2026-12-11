/* Pivot2 stub for 'sonner'. Keep the existing no-op behaviour for Pivot's own pages, and add
 * the methods the vendored Orca settings modules call (toast.dismiss / toast.custom / etc).
 * All additions are empty implementations, so no existing toast behaviour changes. */
const noop = (): void => {}
const noopToast = (): string => ''

export const toast = {
  success: noop,
  error: noop,
  message: noop,
  info: noop,
  warning: noop,
  loading: noopToast,
  dismiss: noop,
  custom: noopToast,
  promise: noopToast,
}

export const useSonner = (): null => null
export type ToasterProps = Record<string, unknown>
export const Toaster = (_props: ToasterProps): null => null
