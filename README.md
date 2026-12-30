# Green Mountain Grills for Home Assistant

[![HACS Default](https://img.shields.io/badge/HACS-Default-41BDF5.svg)](https://hacs.xyz)
[![validate](https://github.com/y3klab/gmg-ha/actions/workflows/validate.yml/badge.svg)](https://github.com/y3klab/gmg-ha/actions/workflows/validate.yml)

Control and monitor a **Green Mountain Grills** Wi-Fi pellet grill from Home Assistant, over
your own network. No cloud account, no vendor API, no internet needed after setup - just delicious data.

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=y3klab&repository=gmg-ha&category=integration)

The code that talks to the grill over the network lives in
[**gmg-local**](https://pypi.org/project/gmg-local/), a standalone library; this repository
is the Home Assistant integration.

## Features

- **Full climate control from Home Assistant.** The pit and both probes are climate
  entities - set the pit temperature and probe done-targets from any dashboard or
  automation. An automation sees an error when a target is refused because the grill is
  off (or, for the pit, not yet up to about 150 °F), when a command fails, when the grill
  does not respond to the status read after a change, or when that read shows a probe
  target was not accepted. Pit temperature and power changes are not compared.
- **The whole cook, on the record.** Temperatures, fire state, ignition progress,
  warnings, and power state land in the recorder every
  10 seconds while the grill is on - every cook becomes a chart in your Home Assistant
  history.
- **Automate the smoke.** Everything is an entity: text yourself when the ribs hit
  195 °F, when the fire state turns Running, or when the grill raises a warning.
- **Watch ignition happen.** The fire state progress sensor tracks the grill
  establishing its fire in real time - the whole sequence is documented in
  [The 0-1-2-3 startup cycle](docs/startup-cycle.md).
- **Run a cook profile.** Start a multi-step cook profile from an automation or script and
  stop it again, see whether a profile is running, which step it is on, and how long that
  step has left, and get an event when the profile is no longer running. See
  [Actions](#actions).
- **Local and self-sufficient.** Discovered by UDP broadcast on your LAN (or direct IP
  across VLANs). No account to create; works when the internet doesn't.

## Engineering

- **Full-width decoding:** the grill sends each temperature as two bytes; reading only
  one truncates the value and wraps every reading above 255 - a 350 °F pit reads as
  94 °F. Both bytes are read, verified against a real grill.
- **Request coalescing:** the grill answers one client at a time, so the eighteen
  entities never poll it separately - every update coalesces into one shared request
  per cycle.
- **Strict parsing:** a status reply parses whole or not at all. A healthy reply is
  52 bytes; one too short to hold the fields read from it is retried, never parsed -
  so no field is ever invented.
- **Read-back verification:** the grill's status is read again after every change, and a
  probe target or a cook profile start or stop is compared with what the grill reports.
  Pit temperature and power changes are not compared.
- **Adaptive polling:** about every 10 seconds while the grill is on, every 60 while
  it's off - responsive during a cook, quiet overnight.
- **No sentinel values:** an unplugged probe reads `unknown`, not 607 °F - the
  grill's in-band placeholder for "nothing connected."

## Requirements

- A **Green Mountain Grills Wi-Fi pellet grill** on your network - one per Home
  Assistant, as the integration is single-instance. Developed against a Jim Bowie model;
  the protocol references credited below cover GMG's other Wi-Fi models.
- **WiFi Mode, if the grill isn't found.** The integration talks to the grill directly on
  your network. On older GMG controllers, Server Mode stops the grill answering locally, so
  switch it to WiFi Mode in the **Green Mountain Grills** app. Prime 2.0 grills work in
  Server Mode. If a Prime grill isn't found, set it up in WiFi Mode with the older
  **Green Mountain Grills** app (the **GMG Prime** app has no WiFi Mode). The trade-off: in
  WiFi Mode the GMG app reaches the grill only while your phone is on your home Wi-Fi.
- **Home Assistant 2026.5+.**
- **UDP port 8080** allowed between Home Assistant and the grill - the port the grill
  listens on. Only a concern across VLANs or firewalls; on a typical home network with no
  VLANs there is nothing to configure.
- **PyPI reachable on first start** after installing or upgrading - the
  [`gmg-local`](https://pypi.org/project/gmg-local/) dependency installs automatically.

## Install

1. **Check the grill's Wi-Fi mode.** On older GMG controllers, Server Mode stops the grill
   answering locally, so switch it to WiFi Mode first. Prime 2.0 grills work in Server Mode, so
   leave yours as it is; if it isn't found, see [Requirements](#requirements).
2. **Install the integration** - pick **one** way:
   - **Marketplace** (Home Assistant 2026.11+): Settings → Marketplace → search for
     **Green Mountain Grills** → Install.
   - **HACS** (Home Assistant 2026.10 and older): search HACS for **Green Mountain
     Grills** → Download → restart Home Assistant.

     Or open it directly in either one:

     [![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=y3klab&repository=gmg-ha&category=integration)
   - **Manual:** copy `custom_components/gmg/` into your `config/custom_components/` and
     restart.

   Don't add a manual copy to a Marketplace or HACS install: Home Assistant loads the
   hand-placed copy instead, and Marketplace or HACS updates stop taking effect.
3. **Add it:** Settings → Devices & Services → Add Integration → **Green Mountain Grills**. It
   discovers by UDP broadcast; if the grill is on a different VLAN, supply its IP address and
   the integration will contact it directly.

## If the grill isn't found

1. Try **WiFi Mode instead of Server Mode** - the most likely cause on older controllers.
   See [Requirements](#requirements) for how to switch, including on Prime grills.
2. Close the GMG app on every phone - the grill answers one client at a time.
3. Still nothing? Run [`tools/gmg-probe.py`](tools/gmg-probe.py) from a computer on the
   grill's network and paste its report into an
   [issue](https://github.com/y3klab/gmg-ha/issues). It only reads from the grill, never
   changes anything, and masks the serial number.

## Entities

18 for a grill with two probes, all served by one shared poller:

| entity | type | what it holds |
|---|---|---|
| **Grill** | `climate` | the pit: current temperature and its target |
| **Probe 1** / **Probe 2** | `climate` | the meat probes: current temperature and a done-target |
| **Temperature** | `sensor` | pit temperature on its own, for easy graphing |
| **Probe 1 temperature** / **Probe 2 temperature** | `sensor` | probe readings; `unknown` when unplugged |
| **Fire state** | `sensor` | Off / Startup / Running / Cool Down / Fail |
| **Fire state progress** | `sensor` | how established the fire is: 0 → 100 in 25% steps as it lights, reaching 100 when the pit reaches 150 °F - the moment the fire state turns Running - then descending through Cool Down. Not the 0-1-2-3 count the grill's panel shows during startup, and not a pellet level |
| **Power state** | `sensor` | Off / On / Fan (Fan is the cool-down blower) |
| **Warning** | `sensor` | the grill's own warning report: None or Low Pellet. Any other code shows as `unknown`, because no other code has been observed and named yet |
| **Warning code** | `sensor` | the raw warning number the grill sent: 0 for none, 128 for low pellet. If **Warning** ever shows `unknown`, this is the number to report in an [issue](https://github.com/y3klab/gmg-ha/issues) |
| **Probe 1 connection** / **Probe 2 connection** | `binary_sensor` | whether a probe is physically plugged in |
| **Low pellet** | `binary_sensor` | on when the grill raises its low pellet alarm; the one to automate and notify on |
| **Profile running** | `binary_sensor` | on while the grill runs a cook profile. To be alerted when it ends, use **Profile** below |
| **Profile step** | `sensor` | the step the profile is on, counting from 1; `unknown` when no profile is running, and always on Prime firmware |
| **Step time remaining** | `sensor` | seconds left on the current step, not the whole profile; `unknown` when no profile is running, and until the grill reaches the step's temperature and its timer starts |
| **Profile** | `event` | fires `finished` when a cook profile is no longer running. See [Profile finished](#profile-finished) |

### Profile finished

The **Profile** event entity fires `finished` when the grill goes from running a cook
profile to not running one. **It means only that the profile is no longer running.** The
grill does not say why, so a profile that ran to completion looks the same as one stopped
early or ended by turning the grill off.

- The event carries `profile_id` (the grill's own number for the profile) and
  `profile_step` (the last step seen running, counting from 1). Prime firmware sends
  neither in a form this integration reads, so they are left out there.
- It never fires when Home Assistant starts or because the grill missed a poll. If the
  profile ends while the grill is not answering, the event fires on the next good reply.
  A profile that ends while Home Assistant is stopped is not reported.

The entity's state is the time it last fired. Home Assistant restores that time after a
restart, so a state trigger should ignore changes to and from `unavailable`:

```yaml
triggers:
  - trigger: state
    entity_id: event.green_mountain_grill_profile
    not_from: unavailable
    not_to: [unavailable, unknown]
```

## Actions

Two actions start and stop a cook profile. Each takes the grill's device, which the
automation editor offers as a picker; in YAML it is the device ID.

### `gmg.start_profile`

Sends a cook profile to the grill and starts it. The grill runs it from there, the same way
it runs one started from the GMG app.

| field | |
|---|---|
| `device_id` | the grill |
| `steps` | 1 to 6 steps, run in order. Each has `grill_temp` (150 °F up to the grill's ceiling: 550 on the grill types GMG's own app allows it for, 500 on the rest) and exactly one of `minutes` (0-1499) or `food_temp` (100-250 °F, ends the step when the food probe reaches it) |
| `end_mode` | what the grill does after the last step: `keep_warm` (default) or `turn_off` |
| `profile_id` | optional, 0-99, default 0: the number the grill reports the running profile under, shown as `profile_id` on the [Profile finished](#profile-finished) event |

The grill must already be on. The action fails with an error, and nothing is sent, when
the grill is off or fan-only, when a step is out of range, or when the grill cannot be
reached.
Profiles saved in the GMG app cannot be read from here, so the action carries the steps
itself. Starting and stopping were tested on a Jim Bowie.

```yaml
actions:
  - action: gmg.start_profile
    data:
      device_id: 0123456789abcdef0123456789abcdef  # your grill's device ID
      end_mode: keep_warm
      steps:
        - grill_temp: 225
          minutes: 180
        - grill_temp: 250
          food_temp: 203
```

### `gmg.stop_profile`

Stops the profile the grill is running. The grill stays lit.

```yaml
actions:
  - action: gmg.stop_profile
    data:
      device_id: 0123456789abcdef0123456789abcdef
```

After either action the integration reads the grill's status again, and **Profile
running** shows the result. The action fails if that read gets no answer, or if it does
not show a profile running after a start, or none running after a stop. Starting a profile
while another is running cannot be checked this way, since the status shows a profile
running either way; stop the first one before starting the next.

## Diagnostics

To attach details to an [issue](https://github.com/y3klab/gmg-ha/issues): Settings →
Devices & Services → Green Mountain Grills → ⋮ → **Download diagnostics**. The file holds
the integration's settings, the latest decoded status, the firmware version, and the raw
bytes of the grill's last status reply. The grill's IP address is redacted and its serial
number is not included. Downloading it sends nothing to the grill.

## Credits

**Inspired by [@jwhitby91](https://github.com/jwhitby91)'s
[`gmg_home_assistant`](https://github.com/jwhitby91/gmg_home_assistant) integration**,
which powered my GMG+HA dashboard for years. 🙏 This integration is a from-scratch
rewrite, with the protocol in [`gmg-local`](https://pypi.org/project/gmg-local/).

Protocol reference cross-checked against
[`brandenco/green-mountain-grill`](https://github.com/brandenco/green-mountain-grill) (Go) and
`gmg` on PyPI by **Christopher McKay**.

Thanks also to the **GMG Support team**, who took the time to answer one owner's
unusually detailed questions about what the grill is doing and when.

<img alt="JoPº GRILL+CODE" src="docs/jop0-grill-code-sticker.svg" width="180">

Cooked up by the **JoPº GRILL+CODE** team - part of the [Y3K Lab](https://y3klab.com)
brand family.

## License

MIT - see [LICENSE](LICENSE). *The JoPº logo is original artwork and is not covered by
the MIT license.*

*Not affiliated with or endorsed by Green Mountain Grills.*
