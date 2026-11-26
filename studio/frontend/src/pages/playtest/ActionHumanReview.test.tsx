import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ActionHumanReview } from "./ActionHumanReview";
import { PlaytestActionDock } from "./PlaytestActionDock";
import type { AnimationHumanReview } from "../../types";

let root: Root;
let container: HTMLDivElement;
const candidate: AnimationHumanReview = { animation_id: "held", action: "run",
  gif_url: "/api/animation/review/held/gif", sheet_url: "/api/animation/review/held/sheet",
  required: true, delivery_approved: false, human_approved: null, reason: "疑似转身" };
beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", { configurable: true,
    value: function(this: HTMLDialogElement) { this.setAttribute("open", ""); } });
  Object.defineProperty(HTMLDialogElement.prototype, "close", { configurable: true,
    value: function(this: HTMLDialogElement) { this.removeAttribute("open"); } });
  container = document.createElement("div"); document.body.append(container);
  root = createRoot(container);
});
afterEach(async () => {
  await act(async () => root.unmount()); container.remove(); vi.unstubAllGlobals();
  Reflect.deleteProperty(HTMLDialogElement.prototype, "showModal");
  Reflect.deleteProperty(HTMLDialogElement.prototype, "close");
});
function button(text: string) {
  return [...container.querySelectorAll("button")].find((b) => b.textContent === text)!;
}

it("shows blocked preview without adopting, and requires it to load before explicit confirmation", async () => {
  const review = vi.fn();
  await act(async () => root.render(<ActionHumanReview review={candidate} label="奔跑" busy={false} onReview={review} />));
  expect(container.textContent).toContain("系统已拦截");
  expect(container.querySelector("img")).toBeNull();
  await act(async () => button("人工核验").click());
  expect(container.querySelector("dialog")?.open).toBe(true);
  expect(container.textContent).toContain("疑似转身");
  expect(button("确认采用此动作").disabled).toBe(true);
  expect(review).not.toHaveBeenCalled();
  const image = container.querySelector("img")!;
  expect(image.getAttribute("src")).toContain("/api/animation/review/held/gif");
  await act(async () => image.dispatchEvent(new Event("load")));
  await act(async () => button("确认采用此动作").click());
  expect(review).toHaveBeenCalledExactlyOnceWith("held", true);
  expect(container.querySelector("dialog")?.open).toBe(false);
});

it("load failure prevents adoption but still allows rejecting the action", async () => {
  const review = vi.fn();
  await act(async () => root.render(<ActionHumanReview review={candidate} label="跳跃" busy={false} onReview={review} />));
  await act(async () => button("人工核验").click());
  await act(async () => container.querySelector("img")!.dispatchEvent(new Event("error")));
  expect(button("确认采用此动作").disabled).toBe(true);
  expect(container.textContent).toContain("预览加载失败");
  await act(async () => button("不采用此动作").click());
  expect(review).toHaveBeenCalledExactlyOnceWith("held", false);
});

it("keeps preview open if saving the user's decision fails", async () => {
  const review = vi.fn().mockRejectedValue(new Error("offline"));
  await act(async () => root.render(<ActionHumanReview review={candidate} label="行走" busy={false} onReview={review} />));
  await act(async () => button("人工核验").click());
  await act(async () => container.querySelector("img")!.dispatchEvent(new Event("load")));
  await act(async () => button("确认采用此动作").click());
  expect(container.querySelector("dialog")?.open).toBe(true);
});

it("offers review under every generated action, including idle and already accepted actions", async () => {
  const actions = ["idle", "walk", "run", "jump"];
  const review = vi.fn();
  await act(async () => root.render(<PlaytestActionDock actions={actions} strips={{}} thumbnails={{}}
    currentAction="idle" mode="live" submittingAction={null} batchTasks={[]} batchRunning={false}
    batchDoneCount={0} batchTotal={0} batchSyncError={null} missingCount={4} aiReadyCount={0}
    phase={() => "ready"} assetSelected={true} onSelect={vi.fn()} onResumeLive={vi.fn()}
    onGenerateAi={vi.fn()} onGenerateAll={vi.fn()} onRefreshBatch={vi.fn()} onRetry={vi.fn()}
    onReviewFacing={review} facingReviews={actions.map((action) => ({ ...candidate, action,
      animation_id: action, delivery_approved: action === "idle", required: action !== "idle" }))} />));
  for (const label of ["待机", "行走", "奔跑", "跳跃"]) {
    expect(container.querySelector(`[aria-label="人工核验${label}"]`)).not.toBeNull();
  }
  expect(container.querySelectorAll("button button")).toHaveLength(0);
  expect(review).not.toHaveBeenCalled();
});
