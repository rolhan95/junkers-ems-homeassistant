# Junkers EMS for Home Assistant

[Deutsch](README.de.md)

Junkers EMS connects a Junkers gas boiler to Home Assistant through an
[EMS-ESP](https://emsesp.org) gateway. It reads the boiler and the heating
controller over the REST API of the gateway and adds figures that show how the
burner behaves, for example when the boiler works as a peak-load generator
next to a heat pump.

The integration is set up entirely in the Home Assistant user interface. It
needs no YAML and no MQTT.

## Features

- **Reads only.** This version never writes to the gateway. It sends GET
  requests exclusively, so it cannot change anything on the heating system.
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

- Home Assistant 2026.10 or newer
- An EMS-ESP gateway that Home Assistant can reach in the network
- A boiler on the EMS bus that EMS-ESP recognises. A heating controller is
  optional.

## Installation

1. Open HACS in Home Assistant.
2. Add `https://github.com/rolhan95/junkers-ems-homeassistant` as a custom
   repository of the type "Integration".
3. Install "Junkers EMS" and restart Home Assistant.

## Setup

Go to **Settings > Devices & services > Add integration** and choose
**Junkers EMS**. A gateway that announces itself in the network with a host
name starting with `ems-esp` is offered automatically.

| Field | Meaning |
| --- | --- |
| Address of the gateway | Host name or IP address, for example `ems-esp.local` |
| Access token | Optional. Up to EMS-ESP 3.9 reading needs no token. From EMS-ESP 3.10 the gateway asks for an API key for reading as well. |
| Polling interval | How often the values are read, in seconds (default 30) |
| Allow write access | Stored for the writing functions of a later version. This version only reads. |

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
