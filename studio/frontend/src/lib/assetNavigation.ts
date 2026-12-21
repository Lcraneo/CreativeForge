import { isBundledPlayer } from "./playMode";
import { useCallback } from "react";
import { useLocation } from "react-router-dom";
import { assetHref, useAssetStore } from "../stores/assetStore";

const ASSET_PAGES = new Set(["/asset", "/design", "/export"]);

export function navigationHref(path: string, search: string, currentId?: string | null) {
  const explicitId = new URLSearchParams(search).get("asset");
  if (isBundledPlayer(explicitId) && !["/playtest", "/scenes", "/arcade", "/pve"].includes(path)) return path;
  return assetHref(path, explicitId || (ASSET_PAGES.has(path) ? currentId : null));
}

export function useAssetNavigation() {
  const { search } = useLocation();
  const currentId = useAssetStore((state) => state.asset?.id);
  return useCallback(
    (path: string) => navigationHref(path, search, currentId),
    [search, currentId],
  );
}
