"""Project-local adb/CDP probe. Does not install packages or submit model tasks."""

import argparse
import asyncio
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import urllib.request
import xml.etree.ElementTree as ET

import websockets
from PIL import Image

ROOT = Path(__file__).resolve().parent
_ADB_CANDIDATES = [ROOT / ".toolchain/sdk/platform-tools/adb.exe"]
for variable in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
    if os.environ.get(variable):
        _ADB_CANDIDATES.append(Path(os.environ[variable]) / "platform-tools/adb.exe")
if os.environ.get("LOCALAPPDATA"):
    _ADB_CANDIDATES.append(Path(os.environ["LOCALAPPDATA"]) / "Android/Sdk/platform-tools/adb.exe")
ADB = next((path for path in _ADB_CANDIDATES if path.is_file()), None)
discovered_adb = shutil.which("adb")
if ADB is None and discovered_adb:
    ADB = Path(discovered_adb)
if ADB is None:
    raise RuntimeError("adb was not found in the project toolchain or Android SDK")
EVIDENCE = ROOT / "artifacts/h32-selftest"
if hasattr(sys.stdout, "reconfigure"):
    getattr(sys.stdout, "reconfigure")(encoding="utf-8")


def _serial():
    configured = os.environ.get("CREATIVEFORGE_ADB_SERIAL", "").strip()
    if configured:
        return configured
    output = subprocess.check_output([str(ADB), "devices"], timeout=25).decode(errors="replace")
    devices = [line.split()[0] for line in output.splitlines()[1:] if "\tdevice" in line]
    if len(devices) != 1:
        raise RuntimeError("set CREATIVEFORGE_ADB_SERIAL when there is not exactly one online device")
    return devices[0]


def adb(*args):
    return subprocess.check_output([str(ADB), "-s", _serial(), *args], timeout=25)


def targets():
    sockets = adb("shell", "cat", "/proc/net/unix").decode()
    pid = adb("shell", "pidof", "com.creativeforge.studio").decode().strip()
    name = f"webview_devtools_remote_{pid}"
    if name not in sockets:
        raise RuntimeError("WebView debugging socket is not ready")
    adb("forward", "tcp:9222", f"localabstract:{name}")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open("http://127.0.0.1:9222/json/list", timeout=10) as response:
        return json.load(response)


async def evaluate(expression):
    page = next((t for t in targets() if t.get("url")), None)
    if not page:
        raise RuntimeError("No loaded WebView; use native controls to open the saved connection")
    async with websockets.connect(page["webSocketDebuggerUrl"], max_size=32 * 1024 * 1024) as socket:
        await socket.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {
            "expression": expression, "returnByValue": True, "awaitPromise": True,
            "userGesture": True,
        }}))
        while True:
            message = json.loads(await asyncio.wait_for(socket.recv(), timeout=35))
            if message.get("id") == 1:
                result = message.get("result", {})
                if "exceptionDetails" in result:
                    raise RuntimeError(json.dumps(result["exceptionDetails"], ensure_ascii=False))
                return result.get("result", {}).get("value", result)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["native", "shot", "eval", "probe", "click", "aria", "asset", "tap"])
    parser.add_argument("value", nargs="?", default="current")
    args = parser.parse_args()
    EVIDENCE.mkdir(exist_ok=True, parents=True)
    if args.action == "native":
        adb("shell", "uiautomator", "dump", "/sdcard/cf-check.xml")
        xml = adb("shell", "cat", "/sdcard/cf-check.xml")
        (EVIDENCE / "native-current.xml").write_bytes(xml)
        for node in ET.fromstring(xml).iter("node"):
            if node.get("text") or node.get("content-desc") or "EditText" in node.get("class", ""):
                print(node.get("class"), node.get("text"), node.get("content-desc"), node.get("bounds"))
    elif args.action == "shot":
        path = EVIDENCE / f"{args.value}.png"
        path.write_bytes(adb("exec-out", "screencap", "-p"))
        with Image.open(path) as image:
            image.thumbnail((1440, 1440))
            image.save(EVIDENCE / f"{args.value}-view.png")
        print(path)
    elif args.action == "probe":
        expression = """JSON.stringify({
          url: location.href,
          title: document.title,
          body: document.body.innerText.slice(0, 1400),
           fields: [...document.querySelectorAll('input,textarea')].map((e) => ({tag:e.tagName, value:e.type === 'password' ? '[REDACTED]' : e.value, placeholder:e.type === 'password' ? '[REDACTED]' : e.placeholder})),
          tasks: performance.getEntriesByType('resource').filter((e) => e.name.includes('/api/tasks')).map((e) => e.name),
          pageState: {scrollX, scrollY, width: innerWidth, height: innerHeight}
        })"""
        print(json.dumps(json.loads(asyncio.run(evaluate(expression))), ensure_ascii=False, indent=2))
    elif args.action == "asset":
        asset_id = json.dumps(args.value)
        expression = f"location.href = '/asset?asset=' + {asset_id}; 'navigating'"
        print(json.dumps(asyncio.run(evaluate(expression)), ensure_ascii=False, indent=2))
    elif args.action == "click":
        expression = """(() => {
          const wanted = %s;
          const element = [...document.querySelectorAll('button,a,[role="button"]')]
            .find((e) => (e.innerText || e.textContent || '').trim().includes(wanted));
          if (!element) return {clicked: false, wanted};
          element.click();
          return {clicked: true, text: (element.innerText || element.textContent || '').trim()};
        })()""" % json.dumps(args.value, ensure_ascii=False)
        print(json.dumps(asyncio.run(evaluate(expression)), ensure_ascii=False, indent=2))
    elif args.action == "aria":
        wanted = json.dumps(args.value, ensure_ascii=False)
        expression = """(() => {
          const wanted = %s;
          const element = [...document.querySelectorAll('[aria-label]')]
            .find((e) => e.getAttribute('aria-label') === wanted);
          if (!element) return {clicked: false, wanted};
          element.click();
          return {clicked: true, label: element.getAttribute('aria-label')};
        })()""" % wanted
        print(json.dumps(asyncio.run(evaluate(expression)), ensure_ascii=False, indent=2))
    else:
        expression = args.value
        if args.action == "tap":
            # CDP touch coordinates are CSS pixels, independent of device rotation.
            expression = "JSON.stringify([...document.querySelectorAll('button,a,input,textarea')].filter(e=>e.innerText?.trim()===" + json.dumps(args.value) + ").map(e=>{const r=e.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2,text:e.innerText}}))"
        print(json.dumps(asyncio.run(evaluate(expression)), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
