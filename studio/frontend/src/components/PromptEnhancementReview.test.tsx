import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { PromptEnhancementReview } from "./PromptEnhancementReview";

let root: Root;
let container: HTMLDivElement;
beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
});
afterEach(async () => { await act(async () => root.unmount()); container.remove(); vi.unstubAllGlobals(); });

it("shows the rejected candidate without automatically changing the original", async () => {
  const apply = vi.fn();
  const dismiss = vi.fn();
  await act(async () => root.render(<PromptEnhancementReview review={{ original: "戴眼镜的女生", candidate: "A young woman", reason: "改写可能遗漏细节" }} onApply={apply} onDismiss={dismiss} />));
  expect(container.textContent).toContain("尚未替换输入内容");
  expect(container.querySelector("textarea")?.value).toBe("A young woman");
  expect(apply).not.toHaveBeenCalled();
  await act(async () => (container.querySelector("button") as HTMLButtonElement).click());
  expect(apply).toHaveBeenCalledWith("A young woman");
});

it("can retain the original and cannot apply an unchanged candidate", async () => {
  const apply = vi.fn();
  const dismiss = vi.fn();
  await act(async () => root.render(<PromptEnhancementReview review={{ original: "红色法师", candidate: "红色法师", reason: "没有变化" }} onApply={apply} onDismiss={dismiss} />));
  expect(container.querySelector("button")?.disabled).toBe(true);
  await act(async () => (container.querySelectorAll("button")[1] as HTMLButtonElement).click());
  expect(dismiss).toHaveBeenCalledOnce();
  expect(apply).not.toHaveBeenCalled();
});

it("shows the English image input for explicit approval even when Chinese stays the same", async () => {
  const apply = vi.fn();
  await act(async () => root.render(<PromptEnhancementReview review={{ original: "跑酷少年", candidate: "跑酷少年", english: "a teenage parkour runner wearing a short jacket", reason: "请核对双语候选" }} onApply={apply} onDismiss={vi.fn()} />));
  expect(container.querySelector('[aria-label="英文候选提示词"]')?.textContent).toContain("parkour runner");
  expect(apply).not.toHaveBeenCalled();
  expect(container.querySelector("button")?.disabled).toBe(false);
  await act(async () => (container.querySelector("button") as HTMLButtonElement).click());
  expect(apply).toHaveBeenCalledWith("跑酷少年");
});
