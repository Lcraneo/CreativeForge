import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { PveEnemyForge } from "./PveStage";
import { api } from "../api/client";

let root: Root;
let container: HTMLDivElement;
beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div"); document.body.append(container); root = createRoot(container);
  vi.spyOn(api, "getModelSettings").mockResolvedValue({local_image_model: "sdxl-turbo", model: "qwen-image"} as never);
  vi.spyOn(api, "generatePveEnemy").mockResolvedValue({id: "test", status: "analyzing"} as never);
});
afterEach(async () => { await act(async () => root.unmount()); container.remove(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });
function button(text: string) { return [...container.querySelectorAll("button")].find(b => b.textContent?.trim() === text)!; }
async function render() {
  const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
  await act(async () => root.render(<QueryClientProvider client={client}><PveEnemyForge profiles={[]}
    loading={false} difficulty="normal" onRefresh={vi.fn()} /></QueryClientProvider>));
  const textarea = container.querySelector("textarea")!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(textarea, "淡蓝球形史莱姆");
    textarea.dispatchEvent(new Event("input", {bubbles: true}));
  });
}
it("uses explicit local selection for a minion and explains what the choice controls", async () => {
  await render();
  expect(container.querySelector('[aria-label="敌人原画模型"]')).not.toBeNull();
  expect(container.textContent).toContain("三视图与 AI 动作仍使用云端服务");
  await act(async () => button("生成自定义小怪").click());
  expect(api.generatePveEnemy).toHaveBeenCalledWith("淡蓝球形史莱姆", "minion", "normal", "local");
});
it("passes cloud selection for a boss without changing the global model settings", async () => {
  await render();
  await act(async () => button("Boss").click());
  const cloud = [...container.querySelectorAll('[aria-label="敌人原画模型"] button')].find(b => b.textContent?.startsWith("云端模型")) as HTMLButtonElement;
  await act(async () => cloud.click());
  expect(cloud.getAttribute("aria-pressed")).toBe("true");
  await act(async () => button("生成自定义 Boss").click());
  expect(api.generatePveEnemy).toHaveBeenCalledWith("淡蓝球形史莱姆", "boss", "normal", "cloud");
});
