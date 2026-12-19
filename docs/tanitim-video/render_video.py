#!/usr/bin/env python3
"""
Deterministic frame-by-frame HTML5/CSS/SVG/Canvas -> MP4 renderer
using system Google Chrome (CDP) + FFmpeg.
"""
import argparse
import asyncio
import base64
import functools
import http.server
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import websockets

CHROME_PATH = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
FFMPEG_PATH = "/opt/homebrew/bin/ffmpeg"


def find_free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


def start_http_server(directory: str):
    port = find_free_port()
    handler = functools.partial(QuietHandler, directory=directory)
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, port


class CDPClient:
    def __init__(self, ws):
        self.ws = ws
        self._id = 0

    async def send(self, method: str, params: dict | None = None):
        self._id += 1
        msg_id = self._id
        payload = {"id": msg_id, "method": method}
        if params:
            payload["params"] = params
        await self.ws.send(json.dumps(payload))
        while True:
            raw = await self.ws.recv()
            data = json.loads(raw)
            if data.get("id") == msg_id:
                if "error" in data:
                    raise RuntimeError(f"CDP error in {method}: {data['error']}")
                return data.get("result", {})


async def render(args):
    root_dir = os.path.abspath(args.root_dir)
    httpd, http_port = start_http_server(root_dir)
    cdp_port = find_free_port()
    user_data_dir = tempfile.mkdtemp(prefix="chrome_render_")

    chrome_cmd = [
        CHROME_PATH,
        "--headless=new",
        f"--remote-debugging-port={cdp_port}",
        f"--user-data-dir={user_data_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-gpu-sandbox",
        "--hide-scrollbars",
        "--mute-audio",
        f"--window-size={args.width},{args.height}",
        "about:blank",
    ]
    chrome_proc = subprocess.Popen(
        chrome_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )

    ws_url = None
    for _ in range(50):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{cdp_port}/json", timeout=1) as resp:
                targets = json.loads(resp.read().decode())
                for t in targets:
                    if t.get("type") == "page" and "webSocketDebuggerUrl" in t:
                        ws_url = t["webSocketDebuggerUrl"]
                        break
                if ws_url:
                    break
        except Exception:
            await asyncio.sleep(0.15)

    if not ws_url:
        chrome_proc.terminate()
        raise RuntimeError("Could not connect to Chrome DevTools Protocol")

    try:
        async with websockets.connect(ws_url, max_size=50 * 1024 * 1024) as ws:
            cdp = CDPClient(ws)
            await cdp.send("Page.enable")
            await cdp.send("Runtime.enable")
            await cdp.send(
                "Emulation.setDeviceMetricsOverride",
                {
                    "width": args.width,
                    "height": args.height,
                    "deviceScaleFactor": 1,
                    "mobile": False,
                },
            )

            url = f"http://127.0.0.1:{http_port}/{args.html}"
            await cdp.send("Page.navigate", {"url": url})

            # Wait until fonts & images & window.READY are loaded
            for _ in range(100):
                res = await cdp.send(
                    "Runtime.evaluate",
                    {
                        "expression": "Boolean(window.__PROMO_READY__)",
                        "returnByValue": True,
                    },
                )
                if res.get("result", {}).get("value") is True:
                    break
                await asyncio.sleep(0.1)
            else:
                raise RuntimeError("Timed out waiting for window.__PROMO_READY__")

            # Preview mode: render specific timestamps to PNG files
            if args.preview_times:
                os.makedirs(args.output, exist_ok=True)
                times = [float(x) for x in args.preview_times.split(",")]
                for idx, t in enumerate(times):
                    await cdp.send(
                        "Runtime.evaluate",
                        {"expression": f"window.renderFrame({t:.6f})", "returnByValue": True},
                    )
                    # Wait one animation frame to ensure repaint
                    await cdp.send(
                        "Runtime.evaluate",
                        {
                            "expression": "new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))",
                            "awaitPromise": True,
                        },
                    )
                    shot = await cdp.send(
                        "Page.captureScreenshot",
                        {"format": "png", "fromSurface": True},
                    )
                    out_path = os.path.join(args.output, f"preview_{idx:02d}_t{t:.1f}s.png")
                    with open(out_path, "wb") as f:
                        f.write(base64.b64decode(shot["data"]))
                    print(f"Saved {out_path}", flush=True)
                return

            # Full video render mode
            total_frames = int(round(args.duration * args.fps))
            ffmpeg_cmd = [
                FFMPEG_PATH,
                "-y",
                "-f", "image2pipe",
                "-vcodec", "png",
                "-r", str(args.fps),
                "-i", "-",
            ]
            if args.audio:
                ffmpeg_cmd += ["-i", args.audio]

            ffmpeg_cmd += [
                "-c:v", "libx264",
                "-pix_fmt", "yuv420p",
                "-crf", "17",
                "-preset", "medium",
                "-movflags", "+faststart",
            ]
            if args.audio:
                ffmpeg_cmd += ["-c:a", "aac", "-b:a", "192k", "-shortest"]

            ffmpeg_cmd.append(args.output)
            ff = subprocess.Popen(
                ffmpeg_cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )

            t0 = time.time()
            for frame_idx in range(total_frames):
                t = frame_idx / args.fps
                await cdp.send(
                    "Runtime.evaluate",
                    {"expression": f"window.renderFrame({t:.6f})", "returnByValue": True},
                )
                shot = await cdp.send(
                    "Page.captureScreenshot",
                    {"format": "png", "fromSurface": True},
                )
                ff.stdin.write(base64.b64decode(shot["data"]))
                if frame_idx % 60 == 0 or frame_idx == total_frames - 1:
                    elapsed = time.time() - t0
                    pct = (frame_idx + 1) / total_frames * 100
                    print(
                        f"[{args.width}x{args.height}] frame {frame_idx+1}/{total_frames} ({pct:.1f}%) — {elapsed:.1f}s",
                        flush=True,
                    )

            ff.stdin.close()
            ret = ff.wait()
            if ret != 0:
                err = ff.stderr.read().decode(errors="replace")
                raise RuntimeError(f"FFmpeg failed (code {ret}):\n{err}")
            print(f"DONE -> {args.output} ({time.time()-t0:.1f}s)", flush=True)
    finally:
        chrome_proc.terminate()
        try:
            chrome_proc.wait(timeout=3)
        except Exception:
            chrome_proc.kill()
        httpd.shutdown()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root-dir", required=True)
    p.add_argument("--html", required=True)
    p.add_argument("--width", type=int, default=1920)
    p.add_argument("--height", type=int, default=1080)
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--duration", type=float, default=34.0)
    p.add_argument("--audio", default="")
    p.add_argument("--output", required=True)
    p.add_argument("--preview-times", default="")
    args = p.parse_args()
    asyncio.run(render(args))


if __name__ == "__main__":
    main()
