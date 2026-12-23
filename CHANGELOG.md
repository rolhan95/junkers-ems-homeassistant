# Changelog

## 0.1.1 - 2026-12-23

- Logo of the integration for light and dark themes, next to the icon
- Requires Home Assistant 2026.12 or newer. The tests now run against Home
  Assistant 2026.12.3
- No change to the functions of the integration

## 0.1.0 - 2026-12-20

First release.

- Setup in the user interface with connection test, discovery in the network,
  reconfiguration and renewal of the access token
- Devices for the EMS-ESP gateway, the gas boiler and the heating controller
- Sensors and binary sensors for the values the gateway reports, including the
  read-only mode of EMS-ESP
- Burner starts in the last hour and today, mean burner runtime per start
- Optional gas consumption of the day and gas share of the heat, based on a
  gas meter and the heat counter of a heat pump
- Write access, off by default. Without it the integration only reads and has
  no switching entities
- With write access: switch "Gas release" with minimum runtime and minimum
  lock time, action `junkers_ems.legionella_boost`, setting "Flow temperature
  limit" (30 to 75 °C, at most every 15 minutes, change of 1 K or more) and
  selection "Operating mode" of the controller
- Every write is read back. After a restart the state of the gateway is taken
  over, and nothing is changed while the gateway cannot be reached
- Diagnostics download with the raw answers of the gateway
- Hardened after a security review before the first release: encrypted
  connection with an `https://` address, the access token is only sent when
  the gateway asks for it, answers of the gateway are limited in size and
  cleaned, redirects are not followed, a discovered gateway is confirmed with
  its address, nothing is written once write access is withdrawn, and the
  legionella release cannot switch the boiler in quick succession
- German and English user interface
