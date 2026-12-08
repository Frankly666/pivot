// @ts-nocheck
export function useCommentUploads(..._args: any[]) {
  return {
    attachments: [] as any[], pendingAttachments: [] as any[], uploads: [] as any[],
    handleUpload: () => undefined, removeUpload: () => undefined,
    gate: { uploading: false }, storageRefusal: undefined, dismissStorageRefusal: () => undefined,
  }
}
