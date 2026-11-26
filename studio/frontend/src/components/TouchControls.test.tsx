import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { TouchButton, TouchJoystick } from "./TouchControls";

let host: HTMLDivElement;
let root: Root;
beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});
function pointer(target: Element, type: string, id = 1, x = 95, y = 50) {
  const event = new Event(type, { bubbles: true, cancelable: true });
  Object.assign(event, { pointerId: id, clientX: x, clientY: y });
  act(() => target.dispatchEvent(event));
}
it("releases a held action once on blur and ignores a second finger on the same button", () => {
  const press = vi.fn();
  const release = vi.fn();
  act(() => root.render(<TouchButton label="奔跑" onPress={press} onRelease={release} />));
  const button = host.querySelector("button")!;
  button.setPointerCapture = vi.fn();
  pointer(button, "pointerdown");
  pointer(button, "pointerdown", 2);
  expect(press).toHaveBeenCalledTimes(1);
  act(() => window.dispatchEvent(new Event("blur")));
  pointer(button, "pointerup");
  expect(release).toHaveBeenCalledTimes(1);
});
it("releases joystick directions when capture is lost", () => {
  const direction = vi.fn();
  act(() => root.render(<TouchJoystick onDirection={direction} />));
  const stick = host.querySelector('[role="group"]') as HTMLDivElement;
  stick.setPointerCapture = vi.fn();
  vi.spyOn(stick, "getBoundingClientRect").mockReturnValue({
    left: 0,
    top: 0,
    width: 100,
    height: 100,
  } as DOMRect);
  pointer(stick, "pointerdown");
  expect(direction).toHaveBeenCalledWith("right", true);
  pointer(stick, "lostpointercapture");
  expect(direction).toHaveBeenCalledWith("right", false);
});
it("releases held actions when the page becomes hidden", () => {
  const release = vi.fn();
  act(() => root.render(<TouchButton label="跳跃" onPress={() => {}} onRelease={release} />));
  const button = host.querySelector("button")!;
  button.setPointerCapture = vi.fn();
  pointer(button, "pointerdown");
  vi.spyOn(document, "hidden", "get").mockReturnValue(true);
  act(() => document.dispatchEvent(new Event("visibilitychange")));
  expect(release).toHaveBeenCalledTimes(1);
});
