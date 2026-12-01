# PhoneDrop

Send photos and videos from an iPhone to a Windows PC over Wi-Fi, a homemade AirDrop.

![PhoneDrop on Windows and iPhone](docs/hero.png)

- HEIC photos are converted to JPG automatically. Videos are saved as-is (MOV/MP4).
- Files the PC already has are skipped, so sending something twice is harmless.
- Works from Safari, from the **Photos share menu**, or with a **one-tap Sync** button.

**[⬇ Download the Windows installer](https://github.com/plo-sweetP/phonedrop/releases/latest)**

## Screenshots

**On your PC:** scan the QR code to pair, then watch photos arrive live. Change the save folder any time.

![PhoneDrop on Windows](docs/pc.png)

**On your iPhone:** tap to send, watch each photo get a ✓, and add PhoneDrop to your Home Screen.

![PhoneDrop on iPhone](docs/phone.png)

---

## Install on Windows

1. Go to **[Releases](https://github.com/plo-sweetP/phonedrop/releases/latest)** and download `PhoneDrop-Setup-x.y.z.exe`.
2. Run it. If Windows shows *"Windows protected your PC"*, click **More info → Run anyway**.
   This appears because the installer isn't code-signed.
3. Keep the default options:
   - **Start PhoneDrop automatically when I sign in**
   - **Also allow on Wi-Fi networks set to Public**: this lets your iPhone connect even if Windows marked your home Wi-Fi as Public.
4. PhoneDrop opens with a QR code and sits in the **system tray** (bottom-right, near the clock).
   Click the tray icon to show the QR code again. Right-click it for *Open photos folder* or *Quit*.

Photos are saved to `Pictures\iPhone Drop`. Click **Change…** on the PhoneDrop page to pick another folder.
Uninstall from *Settings → Apps* like any other app.

### Updates

PhoneDrop checks for new versions on its own (from version 1.3 on).
When there's an update, it asks *"Install it now?"*. Click **Yes**, then **Yes** again if Windows asks for permission.
It downloads, checks the file against GitHub's checksum, installs, and restarts by itself. Your settings and pairing are kept.

To update later instead, use the **Update now** banner on the PhoneDrop page, or right-click the tray icon → **Check for updates**.

## Connect your iPhone

1. Make sure the iPhone is on the **same Wi-Fi** as the PC.
2. Open the **Camera**, point it at the QR code, and tap the link.
3. Tap the big button to send photos and videos.
4. Tap **Show me** on the bar at the bottom to add PhoneDrop to your Home Screen, so it opens like an app.

---

### A permanent address

PhoneDrop announces a fixed name on your Wi-Fi, the same way AirPrint printers are found, for example `phonedrop-my-pc.local`.
When you scan the QR code, the iPhone page switches to that name automatically, so your Home Screen icon and Shortcuts keep working even if the router gives your PC a new number address.
The page shows a green **✓ Permanent address** note when this is working.

If it shows an orange warning instead, your network blocks device names. This is common on guest networks and some mesh routers.
Everything still works, but the address can change. To prevent that, reserve an IP for your PC in your router's settings, often called *DHCP reservation*.

### Sending hundreds of photos

The **Tap to send** button is best for up to about 50 at a time. After you tap ✓, iPhone prepares every picked file before handing them to the page, and that can stall with hundreds.

For big batches, use **Send a big batch (100+)** on the iPhone page. It runs **Share with PC via PhoneDrop** in the Shortcuts app, lets you pick any number of photos and videos, and sends them **one at a time** as originals, so there's no limit. It brings you back to PhoneDrop when it's done.

One-time setup: in Shortcuts, tap **•••** on **Share with PC via PhoneDrop**. In the gray **Receive** block, set *If there's no input* to **Ask For Photos**.

## Send from your PC to your iPhone

1. On the PhoneDrop page on your PC, click the pink **Send to iPhone** tab, then drop photos and videos in.
   Or right-click files in File Explorer → **Send to** → **iPhone (PhoneDrop)**.
2. On your iPhone, open PhoneDrop. A pink banner says *"3 photos waiting from your PC"*. Tap it.
3. Tap **Save all to Photos**. Everything goes into your Photos library at full quality, byte-for-byte as it was on the PC.

**Save all to Photos** uses a small one-time Shortcut called **Get from PC**. The pink page walks you through it in about a minute.
Without it, you can still save items one at a time: tap a photo → press and hold → *Save to Photos*, or tap a video → Share → *Save Video*.

The PC shows each file as *Waiting* until it's on the iPhone, then as *On iPhone ✓*.
Types the Photos app can't open, like MKV or WebM, are marked; they can still be downloaded on the phone.

### Secure mode (optional): save without opening Shortcuts

Normally, **Save all to Photos** briefly opens the Shortcuts app.
Turn on **secure mode** once, and saving happens right in PhoneDrop: the iPhone share sheet opens, you tap **Save N Items**, and you're done.

On the iPhone, open **Get from PC** → **Enable secure mode (https)** and follow the 4 steps:

1. **Download profile** → **Allow** → **Close**.
2. **Settings** → **Profile Downloaded** → **Install**, enter your passcode, then **Install**. iOS says "Not Verified" because the certificate was made by your own PC; that's expected.
3. **Settings** → **General** → **About** → **Certificate Trust Settings** → turn on **PhoneDrop on <your PC>**.
4. Back in PhoneDrop, tap **Turn on secure mode**.

The certificate is created by PhoneDrop on your PC and is only valid for your PC on your Wi-Fi.
You can turn secure mode off again on the same page.
To remove it completely, delete the profile in **Settings → General → VPN & Device Management**.

## iPhone Shortcuts: quick setup

The PhoneDrop page on your iPhone has **Get** buttons for both Shortcuts, so there's nothing to build:

- **Share with PC via PhoneDrop** (send from the Photos Share menu): tap **Get** → **Add Shortcut**.
  Then copy your upload link (Copy button on the page). In Shortcuts, tap **•••** on the shortcut, replace `paste-your-upload-link-here` with your link, and tap **Done**.
- **Get from PC** (save photos from your PC into Photos): tap **Get** → **Add Shortcut**. That's it.
  PhoneDrop hands it your link when you tap **Save all to Photos**.

Prefer to build them yourself? The steps are below and on the iPhone page.

## iPhone Shortcuts

**The easiest way: follow the step-by-step guide on the PhoneDrop page on your iPhone.**
It has **Copy** buttons for the exact links to paste. The same steps are below.

Your links look like `http://phonedrop-my-pc.local:8765/s/AbC123…/upload`. They never change.

### Share with PC via PhoneDrop (Photos share menu)

1. On the PhoneDrop page, tap **Copy** next to your **upload link**.
2. Open the **Shortcuts** app and tap **+** in the top-right corner.
3. Tap the name at the top (*New Shortcut*), choose **Rename**, and type **Share with PC via PhoneDrop**.
4. Tap **ⓘ** at the bottom (or tap the name at the top → **Details**), turn on **Show in Share Sheet**, then tap **Done**.
   Check: a gray **Receive … input from Share Sheet** block now appears at the top. *Shortcut Input* only exists once it's there.
5. In the search bar at the bottom, type **Repeat with Each** and tap it. It should read *Repeat with each item in **Shortcut Input***.
   If it says *Items*, tap **Items** once (don't type) and pick **Shortcut Input** from the menu.
   If you see a list like *Run Shortcut, Create Shortcut…*, that's the action search: close it, delete the Repeat step, and add it again.
6. Search for **Get Contents of URL** and tap it. **Drag it up** so it sits between *Repeat with Each* and *End Repeat*.
7. Shortcuts fills the URL slot with **Repeat Item** on its own. Tap that blue **Repeat Item** right after *Get contents of*, press **⌫** to remove it, then tap the empty slot → **Paste** your upload link.
8. Tap the small arrow **›** on the action:
   - **Method** → **POST**
   - **Request Body** → change **JSON** to **File**
   - Tap the new **File** row → choose **Repeat Item**
   - Leave **Headers** alone.

When it's done, the shortcut looks like this:

```
Receive … input from Share Sheet
Repeat with each item in  Shortcut Input
    Get contents of  http://phonedrop-…/upload
        Method: POST · Request Body: File → Repeat Item
End Repeat
```
9. Tap **Done**.

Use it: in **Photos**, select items → **Share** → scroll down → **Share with PC via PhoneDrop**.
Photos are named by the date they were taken, for example `IMG_20260704_183015.jpg`.

### Sync to PC (one-tap button)

You'll paste three links from the PhoneDrop page: the **check link**, the **upload link**, and the **done link**.

1. In **Shortcuts**, tap **+**, then tap the name → **Rename** → **Sync to PC**.
2. Add **Get Contents of URL**, tap **URL**, and paste the **check link**.
3. Add **Get Dates from Input**.
4. Add **Find Photos**:
   - **Add Filter** → **Date Added** · **is after** → tap the date and choose the **Dates** variable.
   - **Sort by** → **Date Added**, **Order** → **Oldest First**.
5. Add **Repeat with Each** (it repeats over **Photos**).
6. Add **Get Contents of URL**, drag it inside the repeat, and paste the **upload link**.
   Then **›** → Method **POST** → Request Body **File** → **Repeat Item**.
7. Add one more **Get Contents of URL** at the very bottom (after *End Repeat*) and paste the **done link**.
8. Tap **Done**. Press and hold **Sync to PC** → **Share** → **Add to Home Screen**.

The first sync sends your whole library, which can take a while; keep the phone unlocked and plugged in.
If Shortcuts won't accept a variable in the date filter, use **is in the last 30 days**; the PC skips anything it already has.

### Sharing the Shortcuts with friends (one-time, optional)

Build each Shortcut once, then make it shareable:

1. In the shortcut's **ⓘ** → **Setup** tab → **Add Question** for each **Get Contents of URL** action's URL.
   For example: *"Paste your upload link (from the PhoneDrop page on your iPhone)"*.
2. Replace your own links with `paste-your-link-here`, so you don't share yours.
3. **Share** → **Copy iCloud Link**.
4. Put the links in `SEND_SHORTCUT_LINK` / `SYNC_SHORTCUT_LINK` at the top of `phonedrop.py`.
   The iPhone page then shows **Get shortcut** buttons, and friends never have to build anything.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| iPhone page won't load | Same Wi-Fi on both? Is PhoneDrop in the tray? If you installed without the *Public networks* option, set your Wi-Fi to **Private** in *Settings → Network & Internet*. |
| Worked before, now fails | If your address is a number (not `.local`), your PC's IP address probably changed. Rescan the QR code and update the address in your Shortcuts. See *A permanent address* above. |
| "This link has expired" / "bad token" | Rescan the QR code. |
| HEIC stays HEIC | Conversion failed for that file, so the original was kept. |

**Do I need to set my network to Private?** Not if you used the installer with the *Public networks* option, which is on by default.
Windows Firewall blocks incoming connections on Public networks unless an app has a rule, and the installer adds that rule for PhoneDrop only.
Uploads always require your private token, and the QR page and photo previews only open on the PC itself.

---

## For developers

Run from source (Python 3.7+):

```powershell
.\start.bat
```

Build the installer locally (needs [Inno Setup](https://jrsoftware.org/isinfo.php): `winget install JRSoftware.InnoSetup`):

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1
```

Publish a release: bump `VERSION` in `phonedrop.py`, then push a tag. GitHub Actions builds the installer and attaches it to the release.

```powershell
git tag v1.0.1; git push origin v1.0.1
```
