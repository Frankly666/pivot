// @ts-nocheck
// SA-58: donor CommentInput's toolbar imports these from the shim path; the
// donor chrome implementation lives in ../composer-frame.tsx and is re-exported
// verbatim so the visible composer tree is donor-driven.
export * from '../composer-frame'
