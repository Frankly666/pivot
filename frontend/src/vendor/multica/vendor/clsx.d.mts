export type ClassValue = string | number | null | boolean | undefined | ClassValue[] | Record<string, unknown>
export function clsx(...inputs: ClassValue[]): string
export default clsx
