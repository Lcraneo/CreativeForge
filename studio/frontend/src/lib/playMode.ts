export const bundledPlay =
  import.meta.env.VITE_PUBLIC_PLAY === "true" ||
  /(^|\.)creativeforge\.pages\.dev$/.test(globalThis.location?.hostname ?? "");

export function isBundledPlayer(id?: string | null) {
  return bundledPlay && (id === "night" || id === "sword");
}
