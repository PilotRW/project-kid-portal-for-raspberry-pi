import base64
import io
import json
import os
import sys
import subprocess
import tempfile
import time
import wave
from pathlib import Path

from websockets.sync.client import connect


extension = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "deploy/chromium/media-guard"

with tempfile.TemporaryDirectory(prefix="kid-media-test-") as profile:
    proc = subprocess.Popen([
        os.environ.get("CHROMIUM_BINARY", "/usr/bin/chromium"), "--headless=new", "--no-first-run",
        "--no-default-browser-check", "--remote-debugging-port=0",
        "--remote-debugging-address=127.0.0.1", f"--user-data-dir={profile}",
        f"--disable-extensions-except={extension}",
        f"--load-extension={extension}",
        "--autoplay-policy=no-user-gesture-required", "about:blank",
    ], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        port_file = Path(profile) / "DevToolsActivePort"
        for _ in range(100):
            if port_file.exists():
                break
            time.sleep(0.1)
        if not port_file.exists():
            proc.terminate()
            print(proc.communicate(timeout=10)[1].decode()[-4000:])
            raise RuntimeError("No isolated test debugging endpoint")
        port, ws_path = port_file.read_text().splitlines()[:2]
        with connect(f"ws://127.0.0.1:{port}{ws_path}", max_size=8_000_000) as ws:
            serial = 0
            events = []

            def call(method, params=None, session=None):
                global serial
                serial += 1
                ident = serial
                msg = {"id": ident, "method": method, "params": params or {}}
                if session:
                    msg["sessionId"] = session
                ws.send(json.dumps(msg))
                while True:
                    reply = json.loads(ws.recv(timeout=15))
                    if reply.get("method") == "Fetch.requestPaused":
                        request = reply["params"]
                        url = request["request"]["url"]
                        if "parent-fixture" in url:
                            html = '<title>Parent fixture</title><iframe src="http://127.0.0.1:8080/media-fixture"></iframe>'
                        else:
                            html = fixture if "media-fixture" in url else "<title>Home fixture</title>Home"
                        serial += 1
                        ws.send(json.dumps({"id": serial, "sessionId": reply["sessionId"],
                            "method": "Fetch.fulfillRequest", "params": {
                                "requestId": request["requestId"], "responseCode": 200,
                                "responseHeaders": [{"name": "Content-Type", "value": "text/html"}],
                                "body": base64.b64encode(html.encode()).decode(),
                            }}))
                    elif reply.get("id") == ident:
                        if "error" in reply:
                            raise RuntimeError(reply["error"])
                        return reply.get("result", {})
                    else:
                        events.append(reply)

            audio = io.BytesIO()
            with wave.open(audio, "wb") as wav:
                wav.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
                wav.writeframes(b"\x00\x10\x00\xf0" * 8000)
            src = "data:audio/wav;base64," + base64.b64encode(audio.getvalue()).decode()
            fixture = f'''<title>Media fixture</title><audio id="a" src="{src}" loop autoplay></audio>
                <script>window.addEventListener('message',e=>{{if(e.data==='snapshot') parent.postMessage({{paused:a.paused,src:a.getAttribute('src')}},'*')}})</script>'''

            def new_page(url):
                target = call("Target.createTarget", {"url": "about:blank"})["targetId"]
                session = call("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
                call("Page.enable", session=session)
                call("Runtime.enable", session=session)
                call("Fetch.enable", {"patterns": [{"urlPattern": "*", "resourceType": "Document"}]}, session)
                call("Page.navigate", {"url": url}, session)
                for _ in range(20):
                    result = call("Runtime.evaluate", {"expression": "document.readyState"}, session)
                    if result.get("result", {}).get("value") == "complete":
                        break
                    time.sleep(0.1)
                return target, session

            def evaluate(session, expression):
                return call("Runtime.evaluate", {"expression": expression, "returnByValue": True}, session).get("result", {}).get("value")

            target, session = new_page("http://127.0.0.1:8080/media-fixture")
            for _ in range(20):
                if evaluate(session, "!a.paused"):
                    break
                time.sleep(0.1)
            assert evaluate(session, "!a.paused"), "Audio did not start"
            spare, _ = new_page("http://127.0.0.1:8080/visibility-fixture")
            call("Target.activateTarget", {"targetId": spare})
            for _ in range(20):
                if evaluate(session, "document.hidden"):
                    break
                time.sleep(0.1)
            assert evaluate(session, "document.hidden"), "Visibility transition did not occur"
            assert evaluate(session, "!a.paused"), "Temporary visibility change paused media"
            call("Target.activateTarget", {"targetId": target})
            call("Target.closeTarget", {"targetId": spare})
            print("PASS: temporary visibility changes do not force a pause")
            # The isolated-world handler must pause media even when the site overrides pause().
            evaluate(session, "HTMLMediaElement.prototype.pause=()=>{}; window.dispatchEvent(new PageTransitionEvent('pagehide'))")
            assert evaluate(session, "a.paused && !a.getAttribute('src')"), "pagehide did not release audio"
            print("PASS: navigation releases media despite site pause override")

            fixture = f'<title>Media fixture</title><audio id="a" src="{src}" loop autoplay></audio>'
            call("Page.navigate", {"url": "http://127.0.0.1:8080/parent-fixture"}, session)
            for _ in range(30):
                if evaluate(session, "!!document.querySelector('iframe')?.contentDocument?.querySelector('audio') && !document.querySelector('iframe').contentDocument.querySelector('audio').paused"):
                    break
                time.sleep(0.1)
            assert evaluate(session, "!document.querySelector('iframe').contentDocument.querySelector('audio').paused"), "Frame audio did not start"
            evaluate(session, "window.oldMedia = document.querySelector('iframe').contentDocument.querySelector('audio'); document.querySelector('iframe').remove()")
            assert evaluate(session, "oldMedia.paused && !oldMedia.getAttribute('src')"), "Detached frame retained audio"
            print("PASS: detached iframe releases its audio source")

            other, _ = new_page("http://127.0.0.1:8080/media-fixture")
            call("Target.activateTarget", {"targetId": target})
            call("Page.navigate", {"url": "http://127.0.0.1:8080/"}, session)
            for _ in range(30):
                tabs = call("Target.getTargets")["targetInfos"]
                if not any(t["targetId"] == other for t in tabs):
                    break
                time.sleep(0.1)
            assert not any(t["targetId"] == other for t in tabs), "Home left background tab open"
            print("PASS: Home closes background tabs")
            print("Extension workers:", [t["url"] for t in tabs if t["type"] == "service_worker"])
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
