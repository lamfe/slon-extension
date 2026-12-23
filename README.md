# Slon

Slon is a browser extension for Firefox and browsers based on it, mainly
[WebLibre](https://github.com/FaFre/WebLibre) on Android. It keeps the web pages
you have opened readable without internet: on a plane, on the underground,
abroad without data, or wherever the signal drops.

Phones close browsers in the background to free memory. When you come back, the
tabs have to load again, and without a connection you only get an error page.
Slon saves pages as you visit them and shows the saved copy instead. Pages are
saved with [SingleFile](https://github.com/gildas-lormeau/SingleFile)'s engine.

It needs Firefox 128 or newer, or a browser based on it. Chrome and other
Chromium browsers are not supported.

Status: prototype. Tested in desktop Firefox and in WebLibre 0.40.0 on an
Android 15 emulator.

## Before a flight

1. While online, open what you want to read, each page in its own tab.
2. Let each page finish loading, and scroll through it so that its images load too.
   If you scrolled, tap "Save this page now" in Slon's popup.
3. On the plane, open your tabs as usual. A blue bar marks a saved copy and
   shows when it was saved. "Retry" loads the live page once you are back online.

It suits articles, documentation, guides and saved tickets or bookings. It does
not help with pages you have not opened, with videos, or with sites that need
their scripts or a server to work, such as maps and web apps.

## Install

Slon is not in Mozilla's add-on store and is not signed, so it is installed from
a file. Build `dist/slon.xpi` first, with [Node.js](https://nodejs.org) installed:

    npm install
    npm run build

### WebLibre (Android)

1. Copy `slon.xpi` to the phone, for example to Downloads.
2. In WebLibre, open the menu, then Settings > Extensions, and turn on
   "Allow unsigned extensions". This applies to every extension, so only
   install files you trust.
3. Tap "Manage Extensions", then the menu in the top corner, then "Install from file".
4. Select `slon.xpi`, then tap "Install" and "Add".

### Firefox (desktop)

- **To try it, in any edition:** open `about:debugging`, choose "This Firefox",
  then "Load Temporary Add-on", and select `slon.xpi`. Firefox removes it when it restarts.
- **To keep it, in Developer Edition, Nightly or ESR only:** set
  `xpinstall.signatures.required` to `false` in `about:config`, then use
  "Install Add-on From File" in the gear menu of `about:addons`. The regular
  Firefox release does not accept unsigned extensions.

Firefox for Android has not been tested.

### Update

Install the new file over the old version. Do not remove the old one first:
that deletes the saved pages.

## Build and test

    npm install
    npm run build          # dist/slon.xpi (unsigned)
    npm test               # unit tests
    npm run test:browser   # end to end, needs firefox, python3 and openssl
    npm run test:android   # the killed-app test in WebLibre, see below

### The Android test

`npm run test:android` sets everything up itself: it creates an emulator named
`slon-test`, downloads WebLibre, goes through its welcome screens and installs
the current build. The result is kept as a snapshot until Slon changes. Your
own emulators and devices are not touched.

You need:

- Linux or macOS with hardware virtualization (KVM on Linux), Python 3.11 or newer
  and Java 17 or newer
- the Android SDK with its command-line tools, and `ANDROID_HOME` pointing to it
- about 10 GB of disk space, and 4 GB of free memory

Missing SDK packages are installed on the first run, which asks you to accept
Google's licenses. The setup also accepts WebLibre's
[EULA and privacy policy](https://github.com/FaFre/WebLibre/tree/v0.40.0/apps/weblibre/assets/legal) for you, so read them first.

To watch it: `npm run test:android -- --show`. After a failure, look at the
screenshots and `emulator.log` in `.android/`. To remove everything, delete
that folder and run `avdmanager delete avd -n slon-test`.

The test is tied to one WebLibre version, because it follows its screens. To
move to another, change `WEBLIBRE` and `APKS` in `test/android_emulator.py`.

## What it does

- Saves each page 1.5 s after it has loaded, and again after in-page navigation.
- Shows the copy for connection errors only (offline, DNS, refused, reset,
  timeout, proxy down). Certificate and Safe Browsing errors are never covered.
- At startup it looks for tabs that failed before the extension was running,
  but only while the browser reports being offline.
- Copies run no scripts and make no requests.
- Keeps 1024 MiB for up to 30 days, at most 15 MiB a page (`LIMITS` in `src/policy.js`).
- Its settings page shows the space used and lists the saved pages by site. You
  can search them, open them, and delete a page, a site or everything.

Never saved automatically: private tabs, pages showing a password or card
field, HTTP errors, and sites you exclude in the popup.

## Known limits

- **WebLibre containers.** Upstream GeckoView does not tell extensions which
  container a tab is in, so the same address open in two containers shares one
  copy, and isolated tabs may be saved like regular ones.
- Copies are plain, unencrypted files in the browser profile. "Delete browsing
  data" does not remove them; Slon's settings do.
- Everything except the exclusions above is saved, including logged-in pages.
- Images not yet scrolled into view, embedded frames, video and audio are missing.
- The address bar shows the extension's address, and Back goes through the failed page.
- After a redirect only the final address is saved.
- On Wi-Fi without internet, a tab that failed before startup needs a manual reload.

## License

AGPL-3.0-or-later, as required by single-file-core.
