"""The killed-app test, in WebLibre on an Android emulator that it sets up itself.

Opens a no-store page, goes offline, kills WebLibre, reopens it and resumes the
tab. Only Slon can show the page then. Pass --show to watch.
"""
import sys, time

from android_emulator import APP, Emulator, until
from browser_test import Server, png

BAR = (0x3B, 0x6E, 0xA5)  # the viewer's header, see src/ui.css
PAGE = (0xFF, 0xE9, 0xA8)
HTML = """<!DOCTYPE html><meta name="viewport" content="width=device-width"><title>Slon test</title>
<body style="background:#ffe9a8"><h1>Saved page</h1><img src="/pic.png" width="200"></body>"""


def killed_app(phone, site):
    def check(name, condition):
        if not condition:
            raise AssertionError(name)
        print("ok  ", name, flush=True)

    phone.launch()
    time.sleep(10)
    phone.shell(f"am start -a android.intent.action.VIEW -d http://10.0.2.2:{site.port}/a {APP}")
    phone.tap("^Open in new tab")
    until(lambda: phone.share_of(PAGE) > 0.3, 20, "the live page")
    # The page fetches its image once; the second request is Slon saving it.
    until(lambda: site.hits.count("/pic.png") >= 2, 20, "Slon to save the page")
    time.sleep(3)
    check("the live page has no bar", phone.share_of(BAR) < 0.01)

    phone.shell("cmd connectivity airplane-mode enable")
    phone.shell("input keyevent HOME")
    time.sleep(4)
    phone.shell(f"am kill {APP}")
    until(lambda: not phone.shell(f"pidof {APP}"), 5, "WebLibre to be killed")
    site.hits.clear()

    phone.launch()
    phone.tap("^Resume last tab")
    until(lambda: phone.share_of(BAR) > 0.02 and phone.share_of(PAGE) > 0.3, 20, "the offline copy")
    check("the restored tab shows the offline copy", True)
    check("nothing reached the server", site.hits == [])


def main():
    site = Server({"/a": (200, "text/html", HTML), "/pic.png": (200, "image/png", png())})
    try:
        with Emulator(show="--show" in sys.argv[1:]) as phone:
            try:
                killed_app(phone, site)
            except AssertionError as error:
                sys.exit(f"FAIL {error} (see {phone.screenshot('failure.png')})")
    except AssertionError as error:
        sys.exit(f"FAIL {error}")
    finally:
        site.stop()
    print("passed")


if __name__ == "__main__":
    main()
