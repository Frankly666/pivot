// @ts-nocheck
/** SA-58: donor CommentInput spreads voice.rootRef / onFocusCapture and renders
 *  VoiceHud / VoiceSetupDialog / VoiceErrorRow; keep them inert but present. */
export function useComposerVoice() {
  return { holding: false, showStrip: false, available: false, rootRef: { current: null }, onFocusCapture: () => undefined }
}
/** packages/views/voice/voice-ui.tsx:169-172 — the mic is only mounted when the
 *  voice engine is available. This port has no voice engine, so the donor's
 *  `if (!voice.available) return null` gate is reproduced verbatim (the tools
 *  row then has exactly the donor's attach tool for this environment). */
export function VoiceMicButton({ voice }: { voice: any; className?: string }) {
  if (!voice.available) return null
  return null
}
/** packages/views/voice/voice-ui.tsx:220-223 — showStrip is false in the shim. */
export function VoiceStrip({ voice }: { voice: { showStrip?: boolean } }) {
  if (!voice.showStrip) return null
  return null
}
export function VoiceErrorRow(){ return null }
export function VoiceHud(){ return null }
export function VoiceSetupDialog(){ return null }
