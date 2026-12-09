export function formatDateOnly(iso: string): string {
  try { return new Date(iso).toLocaleDateString('zh-CN') } catch { return iso }
}
