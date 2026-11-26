import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import Workspace from "./Workspace";
import { api, ApiError } from "../api/client";
import { useAgentStore } from "../stores/agentStore";

let root: Root;
let container: HTMLDivElement;
let client: QueryClient;
beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("matchMedia", () => ({matches: false, addListener() {}, removeListener() {}}));
  useAgentStore.getState().reset();
  container = document.createElement("div"); document.body.append(container); root = createRoot(container);
  client = new QueryClient({defaultOptions: {queries: {retry: false}}});
  vi.spyOn(api, "getModelSettings").mockResolvedValue({image_backend_effective: "local", local_image_ready: true} as never);
  vi.spyOn(api, "localAIStatus").mockResolvedValue({mode: "hybrid", image_generation: {ready: true}, text_enhancement: {ready: true}} as never);
  vi.spyOn(api, "createTask").mockResolvedValue({task_id: "test"} as never);
  vi.spyOn(api, "enhancePrompt").mockResolvedValue({prompt: "跑酷少年", applied: false, prompt_zh: "穿短夹克的跑酷少年", prompt_en: "a young parkour runner wearing a short jacket"} as never);
});
afterEach(async () => { await act(async () => root.unmount()); client.clear(); container.remove(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });
function button(text: string) { return [...container.querySelectorAll("button")].find(b => b.textContent?.trim() === text)!; }
async function input(text: string) {
  const textarea = container.querySelector("textarea")!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(textarea, text);
    textarea.dispatchEvent(new Event("input", {bubbles: true}));
  });
}
async function render() {
  await act(async () => root.render(<QueryClientProvider client={client}><MemoryRouter><Workspace /></MemoryRouter></QueryClientProvider>));
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 10)); });
  await input("跑酷少年");
}
it("submits the original without requesting or authorizing enhancement", async () => {
  await render();
  await act(async () => button("生成资产").click());
  expect(api.enhancePrompt).not.toHaveBeenCalled();
  expect(api.createTask).toHaveBeenCalledWith("跑酷少年，并导入Unity", {});
});
it("requires explicit bilingual confirmation before passing an English candidate", async () => {
  await render();
  await act(async () => button("增强提示词").click());
  expect(container.querySelector("textarea")?.value).toBe("跑酷少年");
  expect(container.querySelector('[aria-label="英文候选提示词"]')?.textContent).toContain("parkour runner");
  await act(async () => button("采用此提示词").click());
  await act(async () => button("生成资产").click());
  expect(api.createTask).toHaveBeenCalledWith("穿短夹克的跑酷少年，并导入Unity", {
    _prompt_zh: "穿短夹克的跑酷少年", _prompt_en: "a young parkour runner wearing a short jacket", _prompt_confirmed: true,
  });
});
it("discards the confirmed English pair when the user edits the description", async () => {
  await render();
  await act(async () => button("增强提示词").click());
  await act(async () => button("采用此提示词").click());
  await input("白裙少女");
  await act(async () => button("生成资产").click());
  expect(api.createTask).toHaveBeenCalledWith("白裙少女，并导入Unity", {});
});

it("keeps an unsupported description in the workspace and shows the original fragment", async () => {
  await render();
  await input("女法师，琉璃翼");
  vi.mocked(api.createTask).mockRejectedValueOnce(new ApiError(422, JSON.stringify({
    detail: { code: "local-character-prompt", message: "请核对原文", untranslated: ["琉璃翼"] },
  })));
  await act(async () => button("生成资产").click());
  expect(container.querySelector('[role="alert"]')?.textContent).toBe("请核对原文");
  expect(container.textContent).toContain("待核对的原文片段：琉璃翼");
  expect(container.querySelector("textarea")?.value).toBe("女法师，琉璃翼");
  expect(useAgentStore.getState().taskId).toBeNull();
  await input("女法师，白色斗篷");
  expect(container.querySelector('[role="alert"]')).toBeNull();
});

it("requires the user to adopt the displayed compact prompt before starting", async () => {
  await render();
  const preview = "unarmed male teenage parkour runner, solo full-body, one head";
  vi.mocked(api.createTask).mockRejectedValueOnce(new ApiError(422, JSON.stringify({
    detail: { code: "local-character-prompt", message: "描述超出长度", preview, omitted: ["soft rim light"] },
  })));
  await act(async () => button("生成资产").click());
  expect(container.textContent).toContain(preview);
  expect(container.textContent).toContain("soft rim light");
  expect(useAgentStore.getState().taskId).toBeNull();
  await act(async () => button("采用精简版并生成").click());
  expect(api.createTask).toHaveBeenLastCalledWith("跑酷少年，并导入Unity", { _compacted_prompt: preview });
});
