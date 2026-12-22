"""The killed-app test, on an Android emulator with WebLibre and Slon installed.

Opens a no-store page, goes offline, kills WebLibre, reopens it and resumes the
tab. Only Slon can show the page then. See the README for the emulator setup.

Loads the emulator's "ready" snapshot before and after: other changes on the
emulator are lost. Refuses to run on anything but an emulator.
"""
import re, struct, subprocess, sys, time

from browser_test import Server, png, until

APP = "eu.weblibre.gecko"
SNAPSHOT = "ready"
BAR = (0x3B, 0x6E, 0xA5)  # the viewer's header, see src/ui.css
PAGE = (0xFF, 0xE9, 0xA8)
HTML = """<!DOCTYPE html><meta name="viewport" content="width=device-width"><title>Slon test</title>
<body style="background:#ffe9a8"><h1>Saved page</h1><img src="/pic.png" width="200"></body>"""


def adb(*args, binary=False):
    output = subprocess.run(["adb", "-e", *args], capture_output=True, timeout=30).stdout
    return output if binary else output.decode(errors="replace").strip()


def shell(command):
    return adb("shell", command)


def share_of(color):
    """How much of the screen has this color, from 0 to 1."""
    # A busy emulator sometimes returns nothing.
    raw = until(lambda: adb("exec-out", "screencap", binary=True), 10, "a screenshot")
    width, height = struct.unpack("<II", raw[:8])
    pixels = raw[-width * height * 4:]
    sample = range(0, len(pixels), 4 * 97)
    near = sum(all(abs(pixels[i + c] - color[c]) <= 6 for c in range(3)) for i in sample)
    return near / len(sample)


def load_snapshot():
    if "OK" not in adb("emu", "avd", "snapshot", "load", SNAPSHOT):
        sys.exit(f'cannot load the emulator snapshot "{SNAPSHOT}"')
    adb("wait-for-device")
    time.sleep(3)


def launch():
    # From the icon, not with the link: Android would replay the link after the kill, in an extra tab.
    shell(f"am start -a android.intent.action.MAIN -c android.intent.category.LAUNCHER -n {APP}/.MainActivity")


def find(text):
    """The center of the element with this label, or None."""
    shell("uiautomator dump /data/local/tmp/slon-ui.xml")
    for node in re.findall(r"<node [^>]*>", shell("cat /data/local/tmp/slon-ui.xml")):
        bounds = re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', node)
        if text in node and bounds:
            left, top, right, bottom = map(int, bounds.groups())
            return (left + right) // 2, (top + bottom) // 2
    return None


def check(name, condition):
    if not condition:
        with open("dist/android-failure.png", "wb") as file:
            file.write(adb("exec-out", "screencap", "-p", binary=True))
        raise AssertionError(f"{name} (see dist/android-failure.png)")
    print("ok  ", name, flush=True)


def main():
    if shell("getprop ro.kernel.qemu") != "1":
        sys.exit("no running emulator found")
    load_snapshot()
    site = Server({"/a": (200, "text/html", HTML), "/pic.png": (200, "image/png", png())})
    try:
        launch()
        time.sleep(10)
        shell(f"am start -a android.intent.action.VIEW -d http://10.0.2.2:{site.port}/a {APP}")
        until(lambda: share_of(PAGE) > 0.3, 20, "the live page")
        # The page fetches its image once; the second request is Slon saving it.
        until(lambda: site.hits.count("/pic.png") >= 2, 20, "Slon to save the page")
        time.sleep(3)
        check("the live page has no bar", share_of(BAR) < 0.01)

        shell("cmd connectivity airplane-mode enable")
        shell("input keyevent HOME")
        time.sleep(4)
        shell(f"am kill {APP}")
        until(lambda: not shell(f"pidof {APP}"), 5, "WebLibre to be killed")
        site.hits.clear()

        launch()
        shell("input tap %d %d" % until(lambda: find("Resume last tab"), 30, "the home screen"))
        until(lambda: share_of(BAR) > 0.02 and share_of(PAGE) > 0.3, 20, "the offline copy")
        check("the restored tab shows the offline copy", True)
        check("nothing reached the server", site.hits == [])
    finally:
        shell("cmd connectivity airplane-mode disable")
        load_snapshot()
        site.stop()
    print("passed")


if __name__ == "__main__":
    main()
