# Junkers EMS for Home Assistant

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/rolhan95/junkers-ems-homeassistant/main/custom_components/junkers_ems/brand/dark_logo.png">
    <img src="https://raw.githubusercontent.com/rolhan95/junkers-ems-homeassistant/main/custom_components/junkers_ems/brand/logo.png" alt="Junkers EMS" height="64">
  </picture>
</p>

[Deutsch](README.de.md)

[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=rolhan95&repository=junkers-ems-homeassistant&category=integration)

Junkers EMS connects a Junkers gas boiler to Home Assistant through an
[EMS-ESP](https://emsesp.org) gateway. It reads the boiler and the heating
controller over the REST API of the gateway and adds figures that show how the
burner behaves. If you want, it releases or locks the boiler, for example when
the boiler works as a peak-load generator next to a heat pump.

The integration is set up entirely in the Home Assistant user interface. It
needs no YAML and no MQTT.

## Screenshots

All pictures show simulated devices and example values. Select a picture to enlarge it.

<a href="https://raw.githubusercontent.com/rolhan95/junkers-ems-homeassistant/main/docs/images/dashboard.en.png"><img src="https://raw.githubusercontent.com/rolhan95/junkers-ems-homeassistant/main/docs/images/dashboard.en.png" alt="Dashboard with flow and return temperature, burner, gas release, controller and gas consumption" width="860"></a>

| Setup | Device | Options |
| :---: | :---: | :---: |
| <a href="https://raw.githubusercontent.com/rolhan95/junkers-ems-homeassistant/main/docs/images/setup.en.png"><img src="https://raw.githubusercontent.com/rolhan95/junkers-ems-homeassistant/main/docs/images/setup.en.png" alt="Setup dialog with gateway address, access token, polling interval and write access" width="270"></a> | <a href="https://raw.githubusercontent.com/rolhan95/junkers-ems-homeassistant/main/docs/images/device.en.png"><img src="https://raw.githubusercontent.com/rolhan95/junkers-ems-homeassistant/main/docs/images/device.en.png" alt="Device page of the gas boiler with its settings and sensors" width="270"></a> | <a href="https://raw.githubusercontent.com/rolhan95/junkers-ems-homeassistant/main/docs/images/options.en.png"><img src="https://raw.githubusercontent.com/rolhan95/junkers-ems-homeassistant/main/docs/images/options.en.png" alt="Options with gas meter, calorific value, heat of the heat pump and minimum runtime" width="270"></a> |

## Features

- **Reads only unless you allow more.** Without write access the integration
  sends read requests exclusively, has no switching entities and cannot change
  anything on the heating system.
- **Gas release** (with write access): a switch releases the boiler for
  heating or locks it. A minimum runtime after a release and a minimum lock
  time after a lock prevent frequent switching.
- **Legionella release** (with write access): an action releases the boiler
  once for a chosen time, for example for the weekly hot water disinfection.
- **Flow temperature limit** (with write access): the highest flow
  temperature of the boiler can be set between 30 and 75 °C.
- **Operating mode of the controller** (with write access): frost protection,
  eco, heat or auto.
- **Three devices** in Home Assistant: the EMS-ESP gateway, the gas boiler and
  the heating controller.
- **Boiler values:** flow and return temperature, flow setpoint, flow
  temperature limit, burner power, burner starts, burner runtime, system
  pressure, hot water temperature and setpoint, error and service codes, and
  the states of heating, hot water, burner, pump and gas lock.
- **Controller values:** operating mode, current level, room setpoint and room
  temperature, flow setpoint of the heating circuit, minimum and maximum flow
  temperature, design temperature, summer switchover and error code.
- **Gateway values:** firmware version, bus protocol, receive and transmit
  quality, connection to the EMS bus, and whether the read-only mode of
  EMS-ESP is active or sending is paused.
- **Burner cycling:** burner starts in the last hour, burner starts today and
  the mean burner runtime per start.
- **Gas consumption and gas share** (optional): with a gas meter the
  integration shows the gas consumption of the day. With the heat counter of a
  heat pump it also shows which share of today's heat came from gas.
- **Only what the system reports.** Entities are created for the values the
  gateway actually delivers. Values that show up later are added on their own.
  Less common values are available but disabled by default.
- **Robust:** if the gateway cannot be reached, the entities become
  unavailable and the integration retries with growing pauses of up to five
  minutes. After a restart it shows the state it reads from the gateway.
- **Diagnostics:** the download contains the raw answers of the gateway.
  Addresses and the access token are removed.
- German and English user interface.

## Requirements

- Home Assistant 2026.12 or newer
- An EMS-ESP gateway that Home Assistant can reach in the network
- A boiler on the EMS bus that EMS-ESP recognises. A heating controller is
  optional.

## Installation

**The quickest way is to use the two buttons** (HACS has to be installed):

1. Open the repository in HACS, choose **Download** and restart Home Assistant:

   [![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=rolhan95&repository=junkers-ems-homeassistant&category=integration)

2. After the restart, start the setup:

   [![Set up the integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=junkers_ems)

The first time, the "My Home Assistant" page asks for the address of your Home Assistant.

To do it by hand:

1. Open HACS in Home Assistant.
2. Add `https://github.com/rolhan95/junkers-ems-homeassistant` as a custom
   repository of the type "Integration".
3. Install "Junkers EMS" and restart Home Assistant.

## Setup

Go to **Settings > Devices & services > Add integration** and choose
**Junkers EMS**. A gateway that announces itself in the network with a host
name starting with `ems-esp` is offered automatically. Its name and address
come from the device itself, so check the address shown before you continue.

| Field | Meaning |
| --- | --- |
| Address of the gateway | Host name or IP address, for example `ems-esp.local`. With `https://` in front the gateway is requested encrypted, if it can be reached at such an address. |
| Access token | Needed for write access: token of an admin user from EMS-ESP. Up to EMS-ESP 3.9 reading needs no token. From EMS-ESP 3.10 the gateway asks for an API key for reading as well. The token is only sent when the gateway asks for it. Without `https://` in the address it crosses your network unencrypted. |
| Polling interval | How often the values are read, in seconds (default 30) |
| Allow write access | Off by default. Only when you turn it on, the gas release, the flow temperature limit and the operating mode exist as settings. |

The connection is tested before the entry is saved. Address, token and write
permission can be changed later with **Reconfigure**.

### Meters

Under **Configure** you can change the polling interval and select meters:

| Field | Meaning |
| --- | --- |
| Gas meter | Sensor with the running reading of the gas meter |
| Unit of the gas meter | Cubic metres or kilowatt hours |
| Calorific value | Energy per cubic metre of gas, only needed for a meter in cubic metres |
| Heat of the heat pump | Sensor with the running heat counter of the heat pump |

The gas share is calculated per day:

```
gas share = gas energy / (gas energy + heat of the heat pump)
```

The meters are read even while the gateway cannot be reached. A single
reading below the previous one is ignored. Only after three such readings in a
row the integration assumes a new or reset meter and goes on counting from
there.

## Controlling the boiler

The following functions only exist if **Allow write access** is turned on and
an access token is entered. If write access is turned off later, they
disappear again.

### Gas release

The switch **Gas release** controls the setting EMS-ESP uses to keep the
heating of the boiler off:

- **On:** the boiler is released and heats when the heating controller asks
  for heat.
- **Off:** the boiler is locked for heating.

To keep the boiler from cycling, two times apply. Both can be set under
**Configure**:

| Field | Meaning |
| --- | --- |
| Minimum runtime after release | The boiler stays released at least this long after a release (default 120 minutes) |
| Minimum lock time after lock | The boiler stays locked at least this long after a lock (default 30 minutes) |

Switching too early is refused with a message that names the time from which
it is possible. The sensor **Gas release switchable from** shows that time as
well. The times also apply when the lock was changed in EMS-ESP itself, and
they survive a restart of Home Assistant.

This is how the integration treats the boiler:

- Before every write it reads the current values. If the state is already
  right, it writes nothing.
- After every write it reads the value back. If the gateway still reports the
  old value, an error message appears.
- After a restart of Home Assistant it takes over the state the gateway
  reports. It sets nothing on its own.
- If the gateway cannot be reached, it changes nothing. The boiler then keeps
  running on the heating controller.
- If the read-only mode of EMS-ESP is active or sending is paused, it writes
  nothing and names the reason.

The lock lives in the gateway. After a restart of the gateway its own setting
applies, and the integration shows the state the gateway then reports.

The sensor **Gas lock without effect** reports a problem if the boiler has
been locked for more than five minutes and the burner still runs for heating.

### Legionella release

The action **Start legionella release** (`junkers_ems.legionella_boost`)
releases the boiler once for the chosen time. Its target is the switch **Gas
release**. The action can be used in an automation, for example once a week
before the hot water disinfection.

- The release lasts at least 15 minutes.
- The release also works while the minimum lock time after a lock by hand is
  running. After a legionella release has locked the boiler again, the minimum
  lock time also applies to the next legionella release.
- If the boiler was locked before, it is locked again when the time is over.
  If it was already released, it stays released.
- While the release is running, the boiler cannot be locked. Calling the
  action again replaces the running release with the new time.
- If Home Assistant is restarted during the release, the boiler stays
  released.

### Flow temperature limit

The setting **Flow temperature limit** defines the highest flow temperature of
the boiler, in whole degrees between 30 and 75 °C. It is written at most every
15 minutes and only if the value changes by at least 1 K. The flow setpoint
itself still comes from the heating controller. The integration never writes
it.

### Operating mode

The selection **Operating mode** on the heating controller sets frost
protection, eco, heat or auto.

## How the burner figures are calculated

The integration stores the burner start counter and the burner runtime of the
boiler whenever they change. From this history it derives:

- **Burner starts in the last hour:** difference of the start counter over the
  last 60 minutes
- **Burner starts today:** difference since midnight
- **Mean burner runtime per start:** burner minutes divided by burner starts
  over the last 24 hours

The history is kept across restarts of Home Assistant. If the boiler could
not be read for more than 15 minutes and burner starts happened in that time,
the figures whose period begins in that gap are shown as unknown, because the
moment of these starts is not known.

## Notes

This project is not affiliated with Junkers, Bosch or the EMS-ESP project.
All product names belong to their owners.

## License

[MIT](LICENSE)
