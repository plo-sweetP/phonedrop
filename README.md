# PhoneDrop

Send photos and videos from an iPhone to a Windows PC over Wi-Fi, a homemade AirDrop.
HEIC photos are converted to JPG automatically. Videos are saved as-is (MOV/MP4).
Files already on the PC are detected and skipped, so sending the same photo twice is harmless.

Files are saved to `Pictures\iPhone Drop` (change `save_folder` in `config.json`).

---

## 1. PC setup (once)

1. Install the requirements:
   ```powershell
   python -m pip install -r requirements.txt
   ```
2. Double-click **`start.bat`**. A browser tab opens with the QR code and a live feed of incoming photos.
3. When Windows Firewall asks, click **Allow access**.
4. Make sure your Wi-Fi is set to **Private**: *Settings → Network & Internet → Wi-Fi → (your network) → Private*.
   On a *Public* network, Windows blocks the iPhone from connecting.

**Optional: start automatically at login**, with no window:
```powershell
powershell -ExecutionPolicy Bypass -File install_startup.ps1
```
After that, open <http://localhost:8765/pair> any time to see the QR code. Undo it with `install_startup.ps1 -Remove`.

## 2. iPhone pairing (once)

1. Open the **Camera**, point it at the QR code, and tap the link.
2. The "Send to PC" page opens. Tap **Choose photos & videos** to send right away.
3. Tap **Share → Add to Home Screen** to get a PhoneDrop app icon.

The page also shows your **Upload URL** and **Token**. You need them for the Shortcuts below.

---

## 3. Shortcut: "Send to PC" from the share sheet

This adds **Send to PC** to the share menu in Photos, the same place AirDrop appears.

Open the **Shortcuts** app → **+** → name it **Send to PC**, then add:

1. Tap the **ⓘ** (details) → turn on **Show in Share Sheet**. Set the share sheet types to **Images** and **Media**.
2. Add **Repeat with Each** and set it to repeat with **Shortcut Input**.
3. Inside the repeat, add **Get Contents of URL**:
   - URL: your **Upload URL**, e.g. `http://10.0.0.55:8765/upload`
   - Tap **Show More**: Method **POST**
   - Headers:
     - `X-Token` = your **Token**
     - `X-Filename` = **Repeat Item** (tap the variable and choose **Name**)
   - Request Body: **File** → **Repeat Item**
4. After **End Repeat**, add **Show Notification** with the text `Sent to PC ✅`.

To use it: in Photos, select pictures → **Share** → **Send to PC**.

## 4. Shortcut: "Sync to PC" (everything new since last time)

One tap sends every photo and video added since the last sync.

New shortcut, named **Sync to PC**:

1. **Get Contents of URL**: `http://10.0.0.55:8765/last-sync?k=YOUR_TOKEN` (method GET)
2. **Get Dates from Input**, with **Contents of URL** as input
3. **Find Photos**:
   - Add filter **Date Added** · **is after** · **Dates** (the variable from step 2)
   - Sort by **Date Added**, **Oldest First**
4. **Repeat with Each** over the **Photos**, containing the same **Get Contents of URL** upload action as in Section 3.
5. After **End Repeat**: **Get Contents of URL** `http://10.0.0.55:8765/sync-done`, method **POST**, header `X-Token` = your token
6. **Show Notification**: `Sync to PC done ✅`

The first run sends your **whole library**. That can take a long time over Wi-Fi, so keep the phone unlocked and plugged in.
For a very large library, a faster first copy is a USB cable plus the Windows **Photos** app's *Import*. After that, use Sync to PC.

If Shortcuts won't let you put a variable into the date filter, use **Date Added · is in the last · 30 days** instead.
The PC skips anything it already has.

Tip: make Sync run by itself with **Shortcuts → Automation → Time of Day** (for example nightly while charging) or **When connecting to Wi-Fi** (your home network).

---

## Troubleshooting

| Problem | Fix |
|---|---|
| iPhone page won't load | Same Wi-Fi on both? PC network set to **Private**? Is PhoneDrop running? |
| Worked before, now fails | Your PC's IP address may have changed. Rescan the QR code and update the URL in the Shortcuts. To stop it changing, reserve the IP for your PC in your router settings. |
| "bad token" | Rescan the QR code. The token is stored in `config.json`. Delete that file to create a new one. |
| HEIC stays HEIC | Conversion failed for that file. The original is kept. Check the PhoneDrop window for the error. |
