import { useMemo } from 'react'
import { KernelTransport, resolveApiBase, type KernelTransport as KernelTransportType } from '../../lib/transport'

let sharedTransport: KernelTransportType | undefined

export function bindSharedTransport(transport: KernelTransportType): KernelTransportType {
  sharedTransport = transport
  return transport
}

export function getSharedTransport(): KernelTransportType {
  const base = resolveApiBase()
  return sharedTransport && sharedTransport.base === base ? sharedTransport : (sharedTransport = new KernelTransport(base))
}

export function useSharedTransport(injected?: KernelTransportType): KernelTransportType {
  return useMemo(() => bindSharedTransport(injected ?? getSharedTransport()), [injected])
}

export interface ConversationTransport {
  readonly transport: KernelTransportType
  readonly fetchMessages: KernelTransportType['fetchMessages']
  readonly sendMessage: KernelTransportType['sendMessage']
}

export function useConversationTransport(injected?: KernelTransportType): ConversationTransport {
  const transport = useSharedTransport(injected)
  return useMemo(() => ({ transport, fetchMessages: transport.fetchMessages.bind(transport), sendMessage: transport.sendMessage.bind(transport) }), [transport])
}
