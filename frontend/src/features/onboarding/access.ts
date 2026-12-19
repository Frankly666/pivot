import { createContext } from 'react'

export type Access = { mode: 'claim' | 'password' | 'paired', authorized: boolean, workspace?: string }
export const AccessContext = createContext<{
  access: Access
  manage: () => void
  guide: () => void
  restart: () => void
  signOut: () => void
  paused: boolean
} | null>(null)

export const enabled = () => typeof document !== 'undefined' &&
  !!document.querySelector('meta[name="pivot-owner-access"][content="1"]')

export async function owner(fields?: Record<string, string>): Promise<Access> {
  const response = await fetch('/pivot2/access', {
    method: fields ? 'POST' : 'GET', mode: 'same-origin', cache: 'no-store', redirect: 'error',
    headers: { 'Content-Type': 'application/json', 'X-Pivot-Intent': 'access' },
    body: fields && JSON.stringify(fields),
  })
  if (!response.ok) throw new Error(response.status === 429 ? '尝试次数过多，请等一分钟再试。'
    : response.status === 401 ? fields?.code ? '确认码无效或过期，请从服务器重新获取。' : '密码不正确，请重试。'
      : response.status === 422 ? '请设置至少 12 个字符的密码。' : '状态已变化，请刷新页面再试。')
  return response.json()
}
