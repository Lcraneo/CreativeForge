import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import { AssetImagePreview } from "./AssetImagePreview";

it("opens image details, zooms, resets and closes without leaving the asset", () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  try {
    act(() => root.render(<AssetImagePreview src="/test.png" alt="角色" />));
    const dialog = host.querySelector("dialog")!;
    const show = vi.fn();
    const close = vi.fn();
    Object.defineProperty(dialog, "showModal", { value: show });
    Object.defineProperty(dialog, "close", { value: close });
    act(() => host.querySelector<HTMLButtonElement>('[aria-label="放大查看角色"]')!.click());
    expect(show).toHaveBeenCalledTimes(1);
    act(() => host.querySelector<HTMLButtonElement>('[aria-label="放大原画"]')!.click());
    expect(host.querySelector("output")!.textContent).toBe("150%");
    act(() =>
      Array.from(dialog.querySelectorAll("button"))
        .find((b) => b.textContent === "复位")!
        .click(),
    );
    expect(host.querySelector("output")!.textContent).toBe("100%");
    act(() =>
      Array.from(dialog.querySelectorAll("button"))
        .find((b) => b.textContent === "关闭")!
        .click(),
    );
    expect(close).toHaveBeenCalledTimes(1);
  } finally {
    act(() => root.unmount());
    host.remove();
    vi.unstubAllGlobals();
  }
});
