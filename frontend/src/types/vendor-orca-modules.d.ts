/* Ambient declarations for Orca's Electron/native-only dependencies.
 *
 * The vendored Orca source is compiled by tsc because Pivot's own settings pane imports it, but
 * its Electron main/preload and terminal addon modules are never imported by the Pivot bundle.
 * These declarations supply the type surface the Orca sources reference; no runtime shim is added.
 */
declare module 'electron' {
  export type BrowserWindow = any
  export type IpcMainInvokeEvent = any
  export type IpcRendererEvent = any
  export type WebContents = any
  export type App = any
  export type IpcMain = any
  export type IpcRenderer = any
  export type Shell = any
  export type Clipboard = any
  export type NativeImage = any
  export type Menu = any
  export type MenuItem = any
  export type Session = any
  export type WebPreferences = any
  export type BrowserWindowConstructorOptions = any
  export type OpenDialogOptions = any
  export type OpenDialogReturnValue = any
  export type MessageBoxOptions = any
  export type MessageBoxReturnValue = any
  export type Notification = any
  export type NotificationConstructorOptions = any
  export type Display = any
  export type Rectangle = any
  export type Point = any
  export type Size = any
  export type WebviewTag = any
  export const app: any
  export const ipcMain: any
  export const ipcRenderer: any
  export const shell: any
  export const clipboard: any
  export const nativeImage: any
  export const Menu: any
  export const BrowserWindow: any
  export const screen: any
  export const session: any
  export const contextBridge: any
  export const dialog: any
  export const globalShortcut: any
  export const systemPreferences: any
  export const powerMonitor: any
  export const webContents: any
  export const net: any
  export const utilityProcess: any
  const electron: any
  export default electron
}


declare namespace Electron {
  type BrowserWindow = any
  type IpcMainInvokeEvent = any
  type IpcRendererEvent = any
  type WebContents = any
  type App = any
  type IpcMain = any
  type IpcRenderer = any
  type WebviewTag = any
  type WebPreferences = any
  type BrowserWindowConstructorOptions = any
  type OpenDialogOptions = any
  type OpenDialogReturnValue = any
  type MessageBoxOptions = any
  type MessageBoxReturnValue = any
  type Display = any
  type Rectangle = any
  type Point = any
  type Size = any
  type Session = any
  type NativeImage = any
  type Menu = any
  type MenuItem = any
  type Notification = any
  type NotificationConstructorOptions = any
  type ContextBridge = any
  type WebFrameMain = any
  type SaveDialogOptions = any
  type SaveDialogReturnValue = any
  type JumpListCategory = any
  type AppDetailsOptions = any
  type Cookie = any
  type CookiesSetDetails = any
  type ProtocolRequest = any
  type ProtocolResponse = any
}


declare module 'semver' {
  const semver: {
    valid(v: string): string | null
    satisfies(version: string, range: string): boolean
    gt(a: string, b: string): boolean
    gte(a: string, b: string): boolean
    lt(a: string, b: string): boolean
    lte(a: string, b: string): boolean
    coerce(v: string): { version: string } | null
    parse(v: string): { version: string; major: number; minor: number; patch: number } | null
    compare(a: string, b: string): number
    diff(a: string, b: string): string | null
    prerelease(v: string): readonly (string | number)[] | null
    clean(v: string): string | null
    minVersion(range: string): { version: string } | null
    validRange(range: string): string | null
    inc(v: string, release: string): string | null
    eq(a: string, b: string): boolean
    sort(list: readonly string[]): string[]
    rcompare(a: string, b: string): number
  }
  export = semver
}

declare module 'ws' {
  import type { EventEmitter } from 'node:events'
  export type ClientOptions = Record<string, any>
  export type ServerOptions = any
  export type RawData = any
  export type MessageEvent = any
  export type CloseEvent = any
  export type ErrorEvent = any
  export type Event = any
  export const WebSocketServer: any
  export const WebSocket: any
  class WebSocket extends EventEmitter {
    constructor(address?: string, options?: unknown)
    readyState: number
    send(data: unknown, callback?: (error?: Error) => void): void
    close(code?: number, reason?: string): void
    terminate(): void
    on(event: string, listener: (...args: unknown[]) => void): this
    once(event: string, listener: (...args: unknown[]) => void): this
    static readonly OPEN: number
    static readonly CLOSED: number
    static readonly CONNECTING: number
    static readonly CLOSING: number
  }
  export = WebSocket
}

declare module '@tiptap/react' {
  export type JSONContent = {
    type?: string
    attrs?: Record<string, unknown>
    content?: JSONContent[]
    text?: string
    marks?: { type: string; attrs?: Record<string, unknown> }[]
    [key: string]: unknown
  }
}

/* Optional xterm/monaco addons and @noble/hashes subpaths that Orca's Electron surfaces import.
   Loose shapes are intentional: these modules never enter the Pivot2 agents settings bundle. */
declare module '@xterm/addon-webgl' { export class WebglAddon { constructor(...args: any[]); activate(...args: any[]): void; dispose(): void; onAddTextureAtlasCanvas: (listener: (page: any) => void) => any; [key: string]: any } }
declare module '@xterm/addon-web-links' { export class WebLinksAddon { constructor(...args: any[]); activate(...args: any[]): void; dispose(): void; [key: string]: any } }
declare module '@xterm/addon-unicode11' { export class Unicode11Addon { constructor(...args: any[]); activate(...args: any[]): void; dispose(): void; [key: string]: any } }
declare module '@xterm/addon-serialize' { export class SerializeAddon { constructor(...args: any[]); activate(...args: any[]): void; dispose(): void; [key: string]: any } }
declare module '@xterm/addon-search' { export class SearchAddon { constructor(...args: any[]); activate(...args: any[]): void; dispose(): void; [key: string]: any } }
declare module '@xterm/addon-ligatures' { export class LigaturesAddon { constructor(...args: any[]); activate(...args: any[]): void; dispose(): void; [key: string]: any } }
declare module 'monaco-editor' { export const editor: any; export const Uri: any; export const languages: any; export const Range: any; export const KeyCode: any; export const KeyMod: any; export type IDisposable = any; export type IMarkdownString = any; export type editor = any }
declare module 'monaco-editor/esm/vs/base/common/uri.js' { export const URI: any }
declare module '@noble/hashes/sha256' { export function sha256(data: Uint8Array): Uint8Array }
declare module '@noble/hashes/utils' { export const randomBytes: (n: number) => Uint8Array; export function bytesToHex(b: Uint8Array): string; export function hexToBytes(h: string): Uint8Array; export function concatBytes(...b: Uint8Array[]): Uint8Array }
declare module '@noble/hashes/hkdf' { export function hkdf(hash: unknown, ikm: Uint8Array, salt: Uint8Array, info: Uint8Array, length: number): Uint8Array }
declare module '@noble/hashes/blake3' { export function blake3(data: Uint8Array, opts?: unknown): Uint8Array }

/* Orca's Electron terminal surfaces type against newer xterm/image addon versions than the ones
   vendored here. These ambient augmentations describe the extra options Orca's sources pass;
   runtime terminal code is not part of the Pivot2 agents settings bundle. */
declare module '@xterm/xterm' {
  interface ITerminalOptions {
    vtExtensions?: Record<string, unknown>
    showCursorImmediately?: boolean
    scrollbar?: { showScrollbar?: boolean; width?: number }
  }
  interface ITerminalInitOnlyOptions {
    vtExtensions?: Record<string, unknown>
    showCursorImmediately?: boolean
  }
  interface Terminal {
    dimensions?: { device: any; css: any; [key: string]: any }
    element?: HTMLElement
    device?: unknown
    css?: unknown
    options?: ITerminalOptions
  }
}
declare module '@xterm/addon-image' {
  export interface IImageAddonOptions { kittySizeLimit?: number; [key: string]: unknown }
  export class ImageAddon {
    constructor(...args: any[])
    activate(...args: any[]): void
    dispose(): void
    onImageAdded?: (listener: () => void) => { dispose(): void }
    [key: string]: any
  }
}


/* Orca's layout oracle harness stashes errors on window. */
interface Window { __orcaLayoutCacheOracleErrors?: string[] }
