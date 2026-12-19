# The iPhone and Android app

The phone app is a Capacitor shell around the live platform. It opens the platform's website
inside a real app, so **every change to the website shows in the app straight away**, with no
new store release. A new store release is needed only when something in this `mobile/` folder
changes (the name, the icon, the web address, or a new phone feature).

| Setting | Where | Now |
|---|---|---|
| App name on the phone | `capacitor.config.json` → `appName` | OneNetSolution |
| App ID (cannot change once it is in a store) | `capacitor.config.json` → `appId` | com.onenetsolution.app |
| The platform's web address | `capacitor.config.json` → `server.url`, **and** `ios/App/App/Info.plist` → `WKAppBoundDomains` | between-the-buns-ruddy.vercel.app |
| Icon and splash screen | `assets/` (then run the assets step below) | The platform's blue icon |

When the platform moves to its own address (for example app.onenetsolution.com), change the
address in both places, then run `npx cap sync` and make a new store release.

## What works in the app
- Sign-in, every module, and each brand's own logo and colours after sign-in.
- **Offline:** the same as the website. Checklists, Emergency Contacts, saved manuals and the
  shift log keep working with no internet. If the app is opened for the very first time with no
  internet, a "No internet" screen shows with **Try again**.
- **Photos:** the camera and photo library open from every photo button.
- **Downloads** (Excel, CSV, PDF, packing slips): the phone's Share sheet opens, to save the file,
  open it, print it, email it or AirDrop it (`static/native.js`).

**Not yet:** phone push notifications (alerts still come in the app, by email and by text), and
the Print button in the Manuals Library (use Download, then print from the Share sheet).

## Android test app (no computer needed)
Every push that changes `mobile/` builds an Android test app on GitHub: **GitHub → Actions →
Android test app → the latest run → Artifacts → android-test-app**. Unzip it and open
`app-debug.apk` on an Android phone (allow "Install unknown apps" when asked). To build it
without a change, press **Run workflow** on that page.

## Building for the stores
You need Node 24 or later. Once:
```bash
cd mobile
npm install
```
After any change in this folder:
```bash
npx cap sync
```

**Android (Google Play):** install Android Studio, run `npx cap open android`, then
**Build → Generate Signed App Bundle** and upload the `.aab` in the Play Console. Keep the signing
key file and its password safe: every later update must be signed with the same key.

**iPhone (App Store):** this needs a Mac with Xcode (or a cloud build service). Run
`npx cap open ios`, choose your Apple Developer team under **Signing & Capabilities**, then
**Product → Archive → Distribute App**, and finish the listing in App Store Connect.

New icon or splash: replace the files in `assets/` (icon 1024 × 1024, splash 2732 × 2732), then
`npx capacitor-assets generate --ios --android`.

## For the store listings
- Sign up as the **company** with Apple and Google, so the store shows the business name.
  Apple asks for a D-U-N-S number for a company.
- Keep subscriptions and sign-up on the website; the app is for signing in and doing the work.
- Apple reviewers need a **demo sign-in** (a demo brand with a few locations and sample data).
- Both stores ask for a **privacy policy** web address.
