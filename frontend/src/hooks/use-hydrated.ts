"use client";

import { useSyncExternalStore } from "react";

const noopSubscribe = () => () => {};

/** False while prerendering and during hydration, true afterwards. Use it to delay
 *  anything that depends on the clock or on the signed-in user, so the first client
 *  render matches the server HTML. */
export function useHydrated(): boolean {
  return useSyncExternalStore(noopSubscribe, () => true, () => false);
}
