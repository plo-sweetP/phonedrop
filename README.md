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

## iPhone Shortcuts

The PhoneDrop page on your iPhone shows your **PhoneDrop address** (for example `http://phonedrop-my-pc.local:8765/s/AbC123…`) with a Copy button.
That address is the only thing the Shortcuts need, and it doesn't change.

### Send to PC via PhoneDrop (Photos share menu)

Open the **Shortcuts** app → **+**. Name it **Send to PC via PhoneDrop**.

1. Add a **Text** action and paste your PhoneDrop address into it.
2. Add **Repeat with Each** and set it to repeat with **Shortcut Input**.
3. Inside the repeat, add **Get Contents of URL**:
   - URL: the **Text** variable, followed by `/upload`
   - **Show More** → Method: **POST**
   - Headers: `X-Filename` = **Repeat Item** (tap the variable and choose **Name**)
   - Request Body: **File** → **Repeat Item**
4. After **End Repeat**: **Show Notification** `Sent to your PC ✅`
5. Tap **ⓘ** (details):
   - Turn on **Show in Share Sheet** and set the types to **Images** and **Media**.
   - Set **If there's no input** to **Ask For Photos**, so running it from the Home Screen lets you pick photos.

Use it: in **Photos**, select items → **Share** → **Send to PC via PhoneDrop**.

### Sync to PC (one-tap button)

New shortcut, named **Sync to PC**:

1. **Text**: your PhoneDrop address
2. **Get Contents of URL**: **Text** + `/last-sync`
3. **Get Dates from Input**: input is **Contents of URL**
4. **Find Photos**: filter **Date Added** · **is after** · **Dates**. Sort by **Date Added**, **Oldest First**.
5. **Repeat with Each** over **Photos**, containing the same **Get Contents of URL** upload action as above.
6. After **End Repeat**: **Get Contents of URL** **Text** + `/sync-done`, Method **POST**
7. **Show Notification**: `Sync done ✅`

Then press and hold **Sync to PC** → **Share** → **Add to Home Screen** to get a one-tap Sync icon.

The first sync sends your whole library, which can take a while; keep the phone unlocked and plugged in.
If Shortcuts won't accept a variable in the date filter, use **is in the last 30 days**; the PC skips anything it already has.

### Sharing the Shortcuts with friends (one-time, optional)

Build each Shortcut once, then make it shareable:

1. In the shortcut's **ⓘ** → **Setup** tab → **Add Question**. Pick the **Text** action and write the question:
   *"Paste your PhoneDrop address (shown on the PhoneDrop page on your iPhone)"*.
2. Replace your own address in the Text action with `paste-your-address-here`, so you don't share yours.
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
