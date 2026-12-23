"""A private Android emulator with WebLibre and the current Slon build in it.

Everything is prepared from scratch the first time and kept as a snapshot, one
per Slon build. Other emulators and devices are left alone.
"""
import hashlib, os, platform, re, shutil, signal, socket, struct, subprocess, sys, time, urllib.request
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".android"
AVD = "slon-test"
APP = "eu.weblibre.gecko"
API = 35

# Pinned: the setup below follows this version's screens.
WEBLIBRE = "0.40.0"
APKS = {
    "x86_64": "bba57f394caab28e5729646dcac86e849d8ae1c2f613da6497ff6a5b7f1d393f",
    "arm64-v8a": "09bfcb02edce544890d7344c9af83ca8f81d1ac816fe7dcfe9527bef7f98cbdb",
}
# An emulator only runs well on a host with the same kind of processor.
ABI = "arm64-v8a" if platform.machine().lower() in ("arm64", "aarch64") else "x86_64"
IMAGE = f"system-images;android-{API};default;{ABI}"


def until(check, seconds, what):
    deadline = time.monotonic() + seconds
    while True:
        value = check()
        if value:
            return value
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for: {what}")
        time.sleep(0.3)


def find_sdk():
    places = [os.environ.get("ANDROID_HOME"), os.environ.get("ANDROID_SDK_ROOT"),
              Path.home() / "Android/Sdk", Path.home() / "Library/Android/sdk"]
    for place in filter(None, places):
        if (Path(place) / "cmdline-tools/latest/bin/sdkmanager").exists():
            return Path(place)
    sys.exit("Android SDK not found. Install Android Studio with its \"Android SDK Command-line Tools (latest)\",\n"
             "or unpack https://developer.android.com/studio#command-line-tools-only to <sdk>/cmdline-tools/latest,\n"
             "and set ANDROID_HOME to <sdk>.")


def download_weblibre():
    apk = CACHE / f"weblibre-{WEBLIBRE}-{ABI}.apk"
    if not apk.exists():
        url = f"https://github.com/FaFre/WebLibre/releases/download/v{WEBLIBRE}/app-stable-{ABI}-release.apk"
        print(f"downloading {url}", flush=True)
        part = apk.with_suffix(".part")
        with urllib.request.urlopen(url, timeout=60) as response, open(part, "wb") as file:
            shutil.copyfileobj(response, file)
        with open(part, "rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != APKS[ABI]:
                sys.exit(f"{part} does not have the expected checksum")
        part.rename(apk)
    return apk


def build_id():
    """Names the snapshot after everything that goes into it."""
    digest = hashlib.sha256(f"{WEBLIBRE} {IMAGE}".encode() + Path(__file__).read_bytes())
    for file in sorted((ROOT / "dist/extension").iterdir()):
        digest.update(file.name.encode() + b"\0" + file.read_bytes())
    return f"slon-{digest.hexdigest()[:12]}"


class Emulator:
    def __init__(self, show=False):
        self.sdk, self.show, self.process = find_sdk(), show, None
        self.log = CACHE / "emulator.log"

    # --- Lifecycle --------------------------------------------------------

    def __enter__(self):
        CACHE.mkdir(exist_ok=True)
        # Being told to stop must not leave the emulator running.
        signal.signal(signal.SIGTERM, lambda *_: sys.exit("stopped"))
        try:
            self._install_packages()
            self._create_avd()
            snapshot, snapshots = build_id(), self._avd_folder() / "snapshots"
            if (snapshots / snapshot).exists():
                self._start("-snapshot", snapshot)
            else:
                print("preparing the emulator, which takes a few minutes the first time and after each change", flush=True)
                apk = download_weblibre()
                for outdated in snapshots.glob("slon-*"):
                    shutil.rmtree(outdated)
                self._start("-wipe-data", "-no-snapshot-load")
                self._set_up(apk)
                if "OK" not in self.adb("emu", "avd", "snapshot", "save", snapshot):
                    raise AssertionError("could not save the emulator snapshot")
            return self
        except BaseException:
            self.__exit__()
            raise

    def __exit__(self, *_):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(20)
            except subprocess.TimeoutExpired:
                self.process.kill()

    def _run(self, tool, *args, **options):
        return subprocess.run([self.sdk / tool, *args], capture_output=True, text=True, **options).stdout

    def _install_packages(self):
        wanted = {"platform-tools": "platform-tools/adb", "emulator": "emulator/emulator",
                  IMAGE: IMAGE.replace(";", "/") + "/system.img"}
        missing = [package for package, file in wanted.items() if not (self.sdk / file).exists()]
        if missing:
            # Not captured: sdkmanager asks the person to accept Google's licenses.
            print("installing", *missing, flush=True)
            subprocess.run([self.sdk / "cmdline-tools/latest/bin/sdkmanager", *missing])
            if not all((self.sdk / wanted[package]).exists() for package in missing):
                sys.exit("sdkmanager did not install everything, see above")

    def _create_avd(self):
        if AVD not in self._run("emulator/emulator", "-list-avds").split():
            self._run("cmdline-tools/latest/bin/avdmanager", "create", "avd", "-n", AVD, "-k", IMAGE, "-d", "pixel_6", input="no\n")
            if AVD not in self._run("emulator/emulator", "-list-avds").split():
                sys.exit(f"could not create the emulator {AVD}")

    def _avd_folder(self):
        listing = self._run("cmdline-tools/latest/bin/avdmanager", "list", "avd")
        return Path(re.search(rf"Name: {AVD}\n(?:.*\n)*?\s*Path: (.+)", listing)[1])

    def _start(self, *args):
        def is_free(port):
            with socket.socket() as probe:
                return probe.connect_ex(("127.0.0.1", port)) != 0

        # An emulator takes an even port and the one after it.
        port = next(port for port in range(5580, 5680, 2) if is_free(port) and is_free(port + 1))
        self.serial = f"emulator-{port}"
        window = [] if self.show else ["-no-window"]
        with open(self.log, "w") as log:
            self.process = subprocess.Popen(
                [self.sdk / "emulator/emulator", "-avd", AVD, "-port", str(port), "-no-audio", "-no-boot-anim",
                 "-no-snapshot-save", "-gpu", "swiftshader_indirect", *window, *args], stdout=log, stderr=subprocess.STDOUT)

        def booted():
            if self.process.poll() is not None:
                raise AssertionError(f"the emulator stopped:\n{self.log.read_text()[-1500:]}")
            return self.shell("getprop sys.boot_completed") == "1"

        until(booted, 240, "Android to start")

    # --- Control ----------------------------------------------------------

    def adb(self, *args, binary=False, timeout=60):
        output = subprocess.run([self.sdk / "platform-tools/adb", "-s", self.serial, *args],
                                capture_output=True, timeout=timeout).stdout
        return output if binary else output.decode(errors="replace").strip()

    def shell(self, command):
        return self.adb("shell", command)

    def launch(self):
        # From the icon, not with a link: Android would replay the link after a kill, in an extra tab.
        self.shell(f"am start -a android.intent.action.MAIN -c android.intent.category.LAUNCHER -n {APP}/.MainActivity")

    def share_of(self, color):
        """How much of the screen has this color, from 0 to 1."""
        # A busy emulator sometimes returns nothing.
        raw = until(lambda: self.adb("exec-out", "screencap", binary=True), 10, "a screenshot")
        width, height = struct.unpack("<II", raw[:8])
        pixels = raw[-width * height * 4:]
        sample = range(0, len(pixels), 4 * 97)
        return sum(all(abs(pixels[i + c] - color[c]) <= 6 for c in range(3)) for i in sample) / len(sample)

    def screenshot(self, name):
        path = CACHE / name
        path.write_bytes(self.adb("exec-out", "screencap", "-p", binary=True))
        return path

    def elements(self):
        """(label, clickable, (left, top, right, bottom)) of everything on screen."""
        dump = "/data/local/tmp/slon-ui.xml"
        self.shell(f"rm -f {dump}; uiautomator dump {dump}")
        try:
            nodes = ElementTree.fromstring(self.shell(f"cat {dump}")).iter("node")
        except ElementTree.ParseError:
            return []  # no dump while the screen is still moving
        return [(node.get("text") or node.get("content-desc"), node.get("clickable") == "true",
                 tuple(map(int, re.findall(r"\d+", node.get("bounds"))))) for node in nodes]

    def tap(self, label, seconds=30, scroll=False):
        """Taps the element whose label matches this pattern, waiting for it to appear."""
        def find():
            for text, _, box in reversed(self.elements()):
                # Taller than a sliver, or it is mostly scrolled off the screen.
                if re.search(label, text) and box[3] - box[1] > 30:
                    return box
            if scroll:
                self.shell("input swipe 540 1700 540 900 400")
            return None

        self._tap(until(find, seconds, f'"{label}" on screen'))

    def tap_corner(self, edge):
        """Taps the rightmost button of the top or bottom bar; WebLibre's menu buttons have no label."""
        def find():
            elements = self.elements()
            height = max((box[3] for *_, box in elements), default=0)
            bar = [box for _, clickable, box in elements if clickable and box[2] - box[0] < 200
                   and (box[1] > height * 0.85 if edge == "bottom" else box[3] < height * 0.15)]
            return max(bar, key=lambda box: box[2], default=None)

        self._tap(until(find, 20, f"the button in the {edge} corner"))

    def _tap(self, box):
        left, top, right, bottom = box
        self.shell(f"input tap {(left + right) // 2} {(top + bottom) // 2}")
        time.sleep(1.5)

    # --- First-time setup -------------------------------------------------

    def _set_up(self, apk):
        if "Success" not in self.adb("install", "-g", str(apk), timeout=180):
            raise AssertionError("could not install WebLibre")
        self.adb("push", str(ROOT / "dist/slon.xpi"), "/sdcard/Download/slon.xpi")
        try:
            self.launch()
            self._finish_welcome()
            self._install_slon()
        except AssertionError as error:
            raise AssertionError(f"setup: {error} (see {self.screenshot('setup-failure.png')})") from None
        # Start tests from a stopped app and the launcher.
        self.shell("input keyevent HOME")
        time.sleep(5)  # lets WebLibre write its state
        self.shell(f"am force-stop {APP}")

    def _finish_welcome(self):
        self.tap("^Quick Start", 60)
        # The row's text links to the documents; the box itself is at its left edge.
        left, top, _, bottom = until(lambda: next((box for text, _, box in self.elements() if "EULA" in text), None), 10, "the EULA box")
        self.shell(f"input tap {left + 42} {(top + bottom) // 2}")
        time.sleep(1)
        while not any(text == "Done" for text, *_ in self.elements()):
            self.tap("^Next$")
        self.tap("^Done$")
        until(lambda: any("uBlock Origin" in text for text, *_ in self.elements()), 60, "the uBlock Origin offer")
        self.tap("^Cancel$")
        self.tap("^Dismiss$")  # the supporter card, which pushes "Resume last tab" off the screen

    def _install_slon(self):
        self.tap_corner("bottom")
        self.tap("^Settings$")
        self.tap("^Extensions\n", scroll=True)
        self.tap("^Allow unsigned extensions")
        self.tap("^Allow$")  # enabled after a countdown, which is part of the label until then
        self.tap("^Manage Extensions")
        self.tap_corner("top")
        self.tap("^Install from file")
        self.tap("^Select XPI File")
        self.tap("^Show roots")
        self.tap("^Downloads$")
        self.tap("^slon.xpi$")
        self.tap("^Install$")
        self.tap("^Add$")
        until(lambda: any("Slon - offline copies" in text for text, *_ in self.elements()), 30, "Slon to be installed")
