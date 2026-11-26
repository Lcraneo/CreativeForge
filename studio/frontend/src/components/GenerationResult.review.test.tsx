import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { GenerationResult } from "./GenerationResult";
import { api } from "../api/client";
import type { CreativeAsset } from "../types";

let root: Root;
let container: HTMLDivElement;
beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div"); document.body.append(container); root = createRoot(container);
});
afterEach(async () => { await act(async () => root.unmount()); container.remove(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });
it("allows confirming a new artwork even when an older revision was approved", async () => {
  const asset = {id: "a", revision_id: "rev_new", source: {width: 32, height: 48},
    review: {approved: true, asset_revision: "rev_old", stale: true}} as CreativeAsset;
  const review = vi.spyOn(api, "reviewAsset").mockResolvedValue({status: "ok", asset_id: "a",
    review: {approved: true, asset_revision: "rev_new", scope: "source_artwork_only", stale: false}});
  await act(async () => root.render(<MemoryRouter><GenerationResult asset={asset}/></MemoryRouter>));
  expect(container.textContent).toContain("历史确认未绑定当前原画");
  expect(container.textContent).not.toContain("本版原画已人工确认");
  const confirm = [...container.querySelectorAll("button")].find(b => b.textContent?.includes("审核通过"))!;
  await act(async () => confirm.click());
  expect(review).toHaveBeenCalledExactlyOnceWith("a", true, undefined, "rev_new");
});
it("legacy unbound confirmation is not displayed as current-version approval", async () => {
  const asset = {id: "a", revision_id: "rev_current", source: {width: 32, height: 48}, review: {approved: true}} as CreativeAsset;
  await act(async () => root.render(<MemoryRouter><GenerationResult asset={asset}/></MemoryRouter>));
  expect(container.textContent).toContain("历史确认未绑定当前原画");
  expect([...container.querySelectorAll("button")].some(b=>b.textContent?.includes("审核通过"))).toBe(true);
});
