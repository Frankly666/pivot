// @ts-nocheck
/** SA-58: donor CommentInput spreads voice.rootRef / onFocusCapture and renders
 *  VoiceHud / VoiceSetupDialog / VoiceErrorRow; keep them inert but present. */
export function useComposerVoice() {
  return { holding: false, showStrip: false, rootRef: { current: null }, onFocusCapture: () => undefined }
}
export function VoiceErrorRow(){ return null }
export function VoiceHud(){ return null }
export function VoiceSetupDialog(){ return null }
