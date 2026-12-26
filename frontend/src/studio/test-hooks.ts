// The editor's store and preview engine on `window`, for checks: always while developing, and in the built app
// when the address has ?test-hooks (the preview-matches-export test, e2e/parity.spec.ts, seeks with them).
export const TEST_HOOKS = import.meta.env.DEV || new URLSearchParams(window.location.search).has("test-hooks");
