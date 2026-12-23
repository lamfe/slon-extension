"""End-to-end test: drives a real, headless Firefox over Marionette.

Uses its own throwaway profile and local servers; needs firefox and openssl.
"""
import base64, json, os, shutil, signal, socket, ssl, struct, subprocess, sys, tempfile, threading, time, zlib
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ADDON_ID = "slon-offline-copies@slon.invalid"
UUID = "11111111-2222-4333-8444-555555555555"
EXT = f"moz-extension://{UUID}/"


def png():
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    raw = b"".join(b"\0" + b"\xc8\x32\x32" * 40 for _ in range(40))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 40, 40, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


class Server:
    """A local site that can be switched off and on again on the same port."""

    def __init__(self, pages, cert=None):
        self.pages, self.cert, self.hits, self.httpd = pages, cert, [], None
        self.port = 0
        self.start()

    def start(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.hits.append(self.path)
                status, mime, body = outer.pages.get(self.path.split("?")[0], (404, "text/html", "<p>missing"))
                body = body.encode() if isinstance(body, str) else body
                self.send_response(status)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        if self.cert:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(self.cert)
            self.httpd.socket = context.wrap_socket(self.httpd.socket, server_side=True)
        threading.Thread(target=self.httpd.serve_forever, args=(0.05,), daemon=True).start()

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def url(self, path):
        return f"{'https' if self.cert else 'http'}://127.0.0.1:{self.port}{path}"


class Firefox:
    def __init__(self, profile):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        prefs = {
            "marionette.port": port,
            "extensions.webextensions.uuids": json.dumps({ADDON_ID: UUID}),
            "network.disable-localhost-when-offline": True,
            "network.captive-portal-service.enabled": False,
            "network.connectivity-service.enabled": False,
            "browser.shell.checkDefaultBrowser": False,
            "datareporting.policy.dataSubmissionEnabled": False,
            "browser.aboutwelcome.enabled": False,
            "app.update.enabled": False,
        }
        (profile / "user.js").write_text("".join(f"user_pref({json.dumps(k)}, {json.dumps(v)});\n" for k, v in prefs.items()))
        self.process = subprocess.Popen(
            ["firefox", "--headless", "--marionette", "--no-remote", "--profile", str(profile)],
            stdout=open(profile / "firefox.log", "w"), stderr=subprocess.STDOUT, start_new_session=True,
            env={**os.environ, "MOZ_REMOTE_ALLOW_SYSTEM_ACCESS": "1"})
        self.count = 0
        self.socket = until(lambda: self._connect(port), 30, "Marionette")
        self._receive()
        self.call("WebDriver:NewSession", {"acceptInsecureCerts": True})
        self.call("WebDriver:SetTimeouts", {"script": 30000, "pageLoad": 15000})

    @staticmethod
    def _connect(port):
        try:
            return socket.create_connection(("127.0.0.1", port), 60)
        except OSError:
            return None

    def _receive(self):
        size = b""
        while not size.endswith(b":"):
            size += self.socket.recv(1)
        data, left = b"", int(size[:-1])
        while len(data) < left:
            data += self.socket.recv(left - len(data))
        return json.loads(data)

    def call(self, command, params=None):
        self.count += 1
        message = json.dumps([0, self.count, command, params or {}]).encode()
        self.socket.sendall(b"%d:%s" % (len(message), message))
        _, _, error, result = self._receive()
        if error:
            raise RuntimeError(f"{command}: {error['error']}: {error['message']}")
        return result

    def run(self, script, *args, chrome=False):
        """Runs the body of an async function in the page, or in the browser itself."""
        self.call("Marionette:SetContext", {"value": "chrome" if chrome else "content"})
        wrapped = ("const done = arguments[arguments.length - 1]; const args = [...arguments].slice(0, -1);"
                   f"(async () => {{ {script} }})().then(v => done({{v}}), e => done({{e: String(e)}}));")
        value = self.call("WebDriver:ExecuteAsyncScript", {"script": wrapped, "args": list(args), "newSandbox": True})["value"]
        if value is None:  # the page was replaced while the script ran
            return None
        if "e" in value:
            raise RuntimeError(value["e"])
        return value.get("v")

    def load(self, url):
        """Starts a load like a user would; a failing one is not an error here."""
        self.run("gBrowser.selectedBrowser.fixupAndLoadURIString(args[0], "
                 "{triggeringPrincipal: Services.scriptSecurityManager.getSystemPrincipal()});", url, chrome=True)

    def address(self):
        return self.run("return gBrowser.selectedBrowser.currentURI.spec", chrome=True)

    def is_error_page(self):
        return self.run("return /^about:(neterror|certerror)/.test(gBrowser.selectedBrowser.documentURI?.spec)", chrome=True)

    def offline(self, value):
        self.run("Services.io.offline = args[0]", value, chrome=True)

    def addon(self, method):
        self.run("const {AddonManager} = ChromeUtils.importESModule('resource://gre/modules/AddonManager.sys.mjs');"
                 "await (await AddonManager.getAddonByID(args[0]))[args[1]]()", ADDON_ID, method, chrome=True)

    def open_control_tab(self):
        """Keeps the popup page open in a second tab, to talk to the extension through."""
        self.page = self.call("WebDriver:GetWindowHandle")["value"]
        self.control = self.call("WebDriver:NewWindow", {"type": "tab", "focus": False})["handle"]
        self.run("gBrowser.tabs.at(-1).linkedBrowser.fixupAndLoadURIString(args[0], "
                 "{triggeringPrincipal: Services.scriptSecurityManager.getSystemPrincipal()});", EXT + "popup.html", chrome=True)
        until(lambda: self.run("const b = gBrowser.tabs.at(-1).linkedBrowser; return !b.webProgress.isLoadingDocument"
                               " && b.currentURI.spec === args[0]", EXT + "popup.html", chrome=True), 10, "the popup page")
        self.switch(self.page)

    def switch(self, handle):
        self.call("WebDriver:SwitchToWindow", {"handle": handle, "focus": False})

    def send(self, type, **args):
        self.switch(self.control)
        try:
            return self.run("const page = window.wrappedJSObject ?? window; return JSON.stringify("
                            "await page.browser.runtime.sendMessage(page.JSON.parse(args[0])) ?? null)", json.dumps({"type": type, **args}))
        finally:
            self.switch(self.page)

    def saved(self):
        return {copy["url"]: copy for copy in json.loads(self.send("state"))["copies"]}

    def screenshot(self, path):
        self.call("Marionette:SetContext", {"value": "content"})
        path.write_bytes(base64.b64decode(self.call("WebDriver:TakeScreenshot", {"full": False})["value"]))

    def close(self):
        os.killpg(self.process.pid, signal.SIGKILL)
        self.process.wait()


def until(check, seconds, what):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.1)
    raise AssertionError(f"timed out waiting for: {what}")


ARTICLE = """<!DOCTYPE html><html><head><title>Slony v Africe</title><link rel="stylesheet" href="/style.css"></head>
<body><h1 id="top">Elephants</h1><p class="x">Remember everything.</p>
<img id="cdn" src="{cdn}/pic.png"><a id="jump" href="#end">end</a> <a id="next" href="/next">next</a>
<script>document.body.dataset.script = 1 + Number(document.body.dataset.script ?? 0)</script>
<img src="data:,x" onerror="document.body.dataset.handler = 1 + Number(document.body.dataset.handler ?? 0)">
<div style="height:3000px"></div><p id="end">end</p></body></html>"""


class Scenario:
    """One Firefox with the extension, and its own servers, so scenarios can run side by side."""

    def __init__(self, name):
        self.name, self.passed = name, 0
        self.work = Path(tempfile.mkdtemp(prefix=f"slon-{name}-"))
        profile = self.work / "profile"
        profile.mkdir()
        page = lambda body: (200, "text/html", f"<!DOCTYPE html><title>t</title>{body}")
        self.cdn = Server({"/pic.png": (200, "image/png", png())})  # another origin, without CORS headers
        self.site = Server({
            "/article": (200, "text/html", ARTICLE.replace("{cdn}", self.cdn.url(""))),
            "/style.css": (200, "text/css", ".x{color:rgb(1,2,3)}"),
            "/next": page("next"), "/spa": page("app"), "/login": page('<input type="password">'),
        })
        self.firefox = Firefox(profile)
        self.firefox.call("Addon:Install", {"path": str(ROOT / "dist/slon.xpi"), "temporary": True})
        self.firefox.open_control_tab()

    def check(self, name, condition):
        if not condition:
            self.firefox.screenshot(self.work / "failure.png")
            raise AssertionError(f"{name} (address: {self.firefox.address()}, see {self.work})")
        self.passed += 1
        print(f"ok   {self.name}: {name}", flush=True)

    def save(self, url):
        self.firefox.load(url)
        until(lambda: url in self.firefox.saved(), 20, f"{url} to be saved")

    def in_viewer(self):
        return self.firefox.address().startswith(EXT + "viewer.html")

    def in_copy(self, script):
        """Runs inside the frame that holds the copy."""
        self.firefox.call("Marionette:SetContext", {"value": "content"})
        self.firefox.call("WebDriver:SwitchToFrame", {"id": 0})
        try:
            return self.firefox.run(script)
        finally:
            self.firefox.call("WebDriver:SwitchToFrame", {"id": None})


def saving(t):
    firefox, site = t.firefox, t.site
    t.save(site.url("/article"))
    t.check("a no-store page is saved by itself", True)
    t.check("the live page stays", firefox.address() == site.url("/article"))
    for path in ("/login", "/missing"):
        firefox.load(site.url(path))
        time.sleep(4)
        t.check(f"{path} is not saved", site.url(path) not in firefox.saved())
    t.save(site.url("/spa"))
    firefox.run("(window.wrappedJSObject ?? window).history.pushState(null, '', '/spa/route')")
    until(lambda: site.url("/spa/route") in firefox.saved(), 20, "the pushState address")
    t.check("a pushState address is saved", True)


def showing(t):
    firefox, site, cdn = t.firefox, t.site, t.cdn
    t.save(site.url("/article"))
    # The site goes down while the image host stays up, so any leak is visible.
    site.stop()
    cdn.hits.clear()
    firefox.load(site.url("/article"))
    until(t.in_viewer, 10, "the viewer")
    until(lambda: t.in_copy("return !!document.getElementById('cdn')?.complete"), 10, "the copy")
    t.check("a failed load shows the copy", t.in_copy("return document.querySelector('h1').textContent") == "Elephants")
    t.check("styles are kept", t.in_copy("return getComputedStyle(document.querySelector('.x')).color") == "rgb(1, 2, 3)")
    t.check("cross-origin images are kept", t.in_copy("return document.getElementById('cdn').naturalWidth") == 40)
    # Each ran once on the live page, which the copy preserves; a second run would count up.
    t.check("scripts do not run", t.in_copy("return JSON.stringify(document.body.dataset)") == '{"script":"1","handler":"1"}')
    t.in_copy("const i = document.createElement('img'); i.src = '%s'; document.body.append(i);"
              "await new Promise(r => setTimeout(r, 500));" % cdn.url("/pic.png?leak"))
    t.check("the copy cannot reach the network", cdn.hits == [])
    firefox.screenshot(ROOT / "dist/viewer.png")
    t.in_copy("document.getElementById('jump').click(); await new Promise(r => setTimeout(r, 300));")
    t.check("links within the page work", t.in_viewer() and t.in_copy("return scrollY") > 1000)

    firefox.load(site.url("/next"))
    until(firefox.is_error_page, 10, "the error page")
    time.sleep(1)
    t.check("without a copy the browser's error page stays", firefox.is_error_page())

    firefox.load(site.url("/article"))
    until(t.in_viewer, 10, "the viewer")
    until(lambda: firefox.run("return !!document.getElementById('detail')?.textContent"), 10, "the viewer to be ready")
    site.start()
    firefox.run("document.getElementById('retry').click()")
    until(lambda: firefox.address() == site.url("/article"), 10, "the live page")
    t.check("Retry returns to the live page", True)


def startup(t):
    firefox, site = t.firefox, t.site
    t.save(site.url("/article"))
    # What a restored tab looks like: it failed before the extension was running.
    firefox.addon("disable")
    firefox.offline(True)
    firefox.load(site.url("/article"))
    until(firefox.is_error_page, 10, "the offline error page")
    firefox.addon("enable")
    until(t.in_viewer, 15, "the rescue at startup")
    t.check("a tab that failed before startup is rescued", True)


def safety(t):
    firefox, site = t.firefox, t.site
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=slon.test",
                    "-keyout", t.work / "key.pem", "-out", t.work / "crt.pem"], check=True, capture_output=True)
    cert = t.work / "cert.pem"
    cert.write_text((t.work / "key.pem").read_text() + (t.work / "crt.pem").read_text())
    secure = Server({"/s": (200, "text/html", "<!DOCTYPE html><title>s</title>secure page")}, cert)
    t.save(secure.url("/s"))
    # The session accepted the bad certificate so far; from here on it is an error.
    firefox.run("Cc['@mozilla.org/security/certoverride;1'].getService(Ci.nsICertOverrideService)"
                ".setDisableAllSecurityChecksAndLetAttackersInterceptMyData(false);"
                "Services.obs.notifyObservers(null, 'net:cancel-all-connections');", chrome=True)
    firefox.load(secure.url("/s"))
    until(firefox.is_error_page, 10, "the certificate error")
    time.sleep(2)
    t.check("a certificate error is never covered", firefox.is_error_page())

    t.save(site.url("/next"))
    firefox.send("exclude", host="127.0.0.1")
    t.check("excluding a site deletes its copies", firefox.saved() == {})
    firefox.load(site.url("/article"))
    time.sleep(4)
    t.check("an excluded site is not saved", firefox.saved() == {})


def settings(t):
    firefox, site = t.firefox, t.site
    t.save(site.url("/article"))
    t.save(site.url("/next"))
    firefox.load(EXT + "options.html")
    text = lambda: firefox.run("return document.body?.innerText") or ""  # nothing while it loads
    until(lambda: "used by 2 pages" in text(), 10, "the settings page")
    t.check("usage is shown", "of 1024 MB used by 2 pages" in text())
    t.check("pages are grouped by site", firefox.run("return document.querySelectorAll('details').length") == 1)
    firefox.run("document.querySelector('summary').click()")
    until(lambda: "Slony v Africe" in text(), 5, "the site's pages")
    t.check("a site lists its pages", firefox.run("return document.querySelectorAll('.copy').length") == 2)
    firefox.screenshot(ROOT / "dist/settings.png")

    search = "const f = document.getElementById('filter'); f.value = args[0]; f.dispatchEvent(new Event('input'));"
    firefox.run(search, "slony")
    t.check("search narrows the list", firefox.run("return document.querySelectorAll('.copy').length") == 1)
    firefox.run(search, "")
    firefox.run("document.querySelector('[aria-label=\"Delete Slony v Africe\"]').click()")
    until(lambda: "used by 1 page" in text() and "used by 1 pages" not in text(), 5, "the page to be deleted")
    t.check("one page can be deleted", list(firefox.saved()) == [site.url("/next")])

    clear = "document.getElementById('clear').click()"
    firefox.run(clear)
    time.sleep(0.5)
    t.check("one tap does not delete everything", len(firefox.saved()) == 1)
    firefox.run(clear)
    until(lambda: "Nothing saved yet" in text(), 5, "the list to be empty")
    t.check("a second tap deletes everything", firefox.saved() == {} and "0 MB of" in text())

    firefox.send("exclude", host="bank.test")
    firefox.load(EXT + "options.html?again")
    until(lambda: "bank.test" in text(), 10, "the excluded site")
    firefox.run("document.querySelector('#hosts button').click()")
    until(lambda: "bank.test" not in text(), 5, "the site to be allowed")
    t.check("an excluded site can be allowed again", json.loads(firefox.send("state"))["excludedHosts"] == [])


def run(scenario):
    t = Scenario(scenario.__name__)
    try:
        scenario(t)
    except Exception as error:
        print(f"FAIL {t.name}: {error!r}", flush=True)
        return None  # keeps t.work for a look at the log
    finally:
        t.firefox.close()
    shutil.rmtree(t.work)
    return t.passed


if __name__ == "__main__":
    chosen = [f for f in (saving, showing, startup, safety, settings) if not sys.argv[1:] or f.__name__ in sys.argv[1:]]
    with ThreadPoolExecutor(5) as pool:
        results = list(pool.map(run, chosen))
    print(f"{sum(r or 0 for r in results)} checks passed, {results.count(None)} of {len(results)} scenarios failed")
    sys.exit(None in results)
