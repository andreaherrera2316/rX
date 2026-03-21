# Setting Up Maxine
### From blank SD card to MaxNet

---

## Step 1: Flash the SD Card

Download **Raspberry Pi Imager** and flash a 256GB Kingston micro SD card.

**OS:** Raspberry Pi OS Lite (64-bit) — no desktop, headless server
**Storage:** the Kingston card (showed up as "Maxine" / ExFAT, 250GB)

**Customisation settings before writing:**

| Setting | Value |
|---|---|
| Hostname | `maxine` |
| Username | `andy` |
| SSH | enabled, key-based auth |
| WiFi | Ninja (open network) |

**SSH key** — generated on Mac and pasted into Imager:
```bash
ssh-keygen -t ed25519 -C "mac"
cat ~/.ssh/id_ed25519.pub
```
Key lives at `~/.ssh/id_ed25519` (private) and `~/.ssh/id_ed25519.pub` (public). Never moves, never regenerated.

---

## Step 2: Enable USB Gadget Mode

After flashing, the SD card mounts as `bootfs` (renamed to `MAXINE`). Two files edited before first boot:

**`/Volumes/MAXINE/config.txt`** — add at the bottom under `[all]`:
```
dtoverlay=dwc2
```

**`/Volumes/MAXINE/cmdline.txt`** — add after `rootwait` (same line, no newline):
```
modules-load=dwc2,g_ether
```

> **Why:** The Pi's USB-C port can act as a virtual ethernet adapter. This lets you SSH over a USB cable with no WiFi needed. `dwc2` is the USB controller driver, `g_ether` creates the virtual ethernet device.

---

## Step 3: Boot and Connect

1. Eject SD card safely, insert into Pi
2. Power on Pi
3. Turn on **Ninja** hotspot on phone
4. Connect Mac to **Ninja**
5. Wait ~90 seconds

```bash
ping maxine.local        # verify Pi is on network
ssh andy@maxine.local    # get in
```

Pi got IP `10.176.13.11` from the phone hotspot DHCP.

> **Why it works:** Both Mac and Pi joined Ninja. mDNS (the `.local` magic) lets devices find each other by name instead of IP on a local network. Avahi daemon on the Pi handles this.

---

## Step 4: Update the System

```bash
sudo apt update && sudo apt upgrade -y
```

Takes ~5 minutes. Updates all OS packages to latest versions.

---

## Step 5: Set Up MaxNet

MaxNet is the Pi's own WiFi network. Instead of joining someone else's network, the Pi **becomes** the network.

```bash
sudo nmcli connection add \
    type wifi \
    ifname wlan0 \
    con-name MaxNet \
    autoconnect yes \
    ssid MaxNet \
    mode ap \
    ipv4.method shared \
    ipv4.addresses 192.168.4.1/24 \
    wifi-sec.key-mgmt wpa-psk \
    wifi-sec.psk "unlock@maxine" \
    wifi.band bg \
    wifi.channel 6

sudo nmcli connection up MaxNet
```

**What each flag does:**

| Flag | Meaning |
|---|---|
| `mode ap` | Access Point — broadcast a network instead of joining one |
| `ipv4.method shared` | Act as router + DHCP server for connected devices |
| `ipv4.addresses 192.168.4.1/24` | Pi's permanent fixed IP on MaxNet |
| `wifi-sec.key-mgmt wpa-psk` | WPA2 password protection |
| `autoconnect yes` | Starts automatically on every reboot |
| `wifi.channel 6` | 2.4GHz channel 6 — good range, compatible with everything |

SSH drops when MaxNet activates — expected. The Pi switched roles from WiFi client to WiFi router.

---

## Step 6: Connect via MaxNet — Permanently

On Mac: join **MaxNet** WiFi, password `unlock@maxine`

```bash
ssh andy@192.168.4.1
```

Pi is always at `192.168.4.1`. Fixed. Forever. No phone hotspot, no external network dependency.

---

## The Network Stack — What's Actually Happening

```
Before MaxNet:
  Phone (Ninja hotspot)
    └── Pi joins as client → gets IP 10.176.13.11
    └── Mac joins as client → gets IP 10.176.13.249
          └── both on same LAN → can find each other

After MaxNet:
  Pi broadcasts MaxNet
    └── Mac joins MaxNet → gets IP 192.168.4.x
          └── Pi is the router at 192.168.4.1
                └── no upstream internet (yet)
```

**LAN vs WAN:**
- **LAN** (Local Area Network) — devices talking to each other directly. MaxNet is a LAN.
- **WAN** (Wide Area Network) — the internet. The Pi has no WAN connection yet.

**NAT** (how internet sharing works when ethernet is plugged in):
- Mac on MaxNet has private IP `192.168.4.50`
- Pi rewrites outgoing packets: "this came from me"
- Internet sends answer back to Pi
- Pi forwards to Mac
- This is how every home router works

---

## Current State

| Thing | Status |
|---|---|
| OS installed | ✅ |
| SSH working | ✅ key-based, no password |
| MaxNet broadcasting | ✅ survives reboots |
| Pi reachable | ✅ always at `192.168.4.1` |
| Internet on Pi | ⏳ needs ethernet cable or SIM HAT |
| Ollama installed | ⏳ needs internet |
| Piper TTS installed | ⏳ needs internet |
| Brain code deployed | ⏳ next step |
| Tailscale (remote access) | ⏳ needs internet |

---

## Next: Get Internet on the Pi

**Option A — Ethernet cable** (immediate)
Plug Pi into any office switch or router. Done.

**Option B — Phone USB tethering** (if no cable)
Plug phone into Pi via USB. Enable Personal Hotspot over USB on iPhone. Pi sees phone as wired ethernet.

**Option C — SIM HAT** (permanent, best)
Waveshare SIM7600 or Sixfab 4G HAT + data SIM. Pi has its own mobile internet. MaxNet gets internet. Pi reachable from anywhere via Tailscale.
