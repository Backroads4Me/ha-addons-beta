# Micro-Air Fan Mode Overhaul — Change Summary & Test Plan

Date: 2026-07-05
Spec: `~/src/librecoach/ha-easytouch-wifi/docs/LIBRECOACH_MICROAIR_FAN_MODE_SPEC.md`
Origin: protocol behavior confirmed in `ha-easytouch-wifi` commit `d5f9fee`
(Add Cycled Low/High fan modes; drop FA bitmask logic).

## What Changed

Fan modes are no longer inferred from observed max fan speed or the `FA`
capability array. Home Assistant shows these protocol fan values:

| Value | HA fan mode   | Meaning                                    |
|------:|---------------|--------------------------------------------|
| `0`   | `off`         | Off (fan-only and gas/furnace heat)        |
| `1`   | `low`         | Manual low, continuous                     |
| `2`   | `high`        | Manual high, continuous (**was `medium`**) |
| `3`   | `high`        | Top speed on some 3-speed units            |
| `65`  | `Cycled Low`  | Fan runs only during active cycle, low     |
| `66`  | `Cycled High` | Fan runs only during active cycle, high    |
| `128` | `auto`        | Auto (every mode except fan-only)          |

### BLE add-on (this repo)

`librecoach/librecoach_ble/devices/microair.py`

- `FAN_MODE_MAP` matches the map above except that it labels `0` as `auto`.
  Node-RED recomputes the label from `fan_mode_num`, so Home Assistant shows
  `off` for `0`.
- Dropped the unused `FA` fan array from the retained per-zone capability
  record published on `librecoach/ble/microair/{mac}/zone/{zone}/config`.
  Nothing consumed it; the Wi-Fi integration confirmed it does not reflect
  real fan capabilities.

### Node-RED (`~/src/librecoach/librecoach-node-red`)

- `microair_create_climate.js` - climate discovery advertises the fixed list
  `["auto", "off", "low", "high", "Cycled Low", "Cycled High"]` in every HVAC
  mode. `microair_encode_command.js` rejects values that the current mode does
  not support.
- `microair_decode_status.js` — recomputes `fan_mode` from the canonical map.
  The entire observed-max-fan-speed machinery was removed: the `_maxfan`
  file-context cache is no longer read or written, and `max_fan_speed` /
  `max_fan_changed` were dropped from the internal standardized message.
- `microair_encode_command.js` - encodes `auto`/`off`/`low`/`high`/`Cycled Low`/
  `Cycled High` as `128`/`0`/`1`/`2`/`65`/`66`. Gas/furnace heat modes
  (mode_num 3, 4, 13) send all six values in `gasFan`, including `off` (`0`)
  and `auto` (`128`). Fan-only mode rejects `auto`, and every mode other than
  fan-only and gas/furnace heat rejects `off`. A rejected value sends no
  command to the thermostat, and the display reverts to the cached state.
- `microair_optimistic_update.js` — uses the same canonical map so the HA UI
  shows `Cycled Low`/`Cycled High` immediately after a command.
- `microair_unique.js` — removed the dead `max_fan_changed` rediscovery
  trigger.

Entity IDs, MQTT topics, and raw numeric fan fields
(`fan_mode_num`, `cool_fan_mode_num`, etc.) are unchanged.

Note: separately from this change, capability persistence requirements are
documented in the Wi-Fi repo at
`docs/LIBRECOACH_MICROAIR_CAPABILITY_PERSISTENCE.md` — not implemented yet.

## How to Test

Verification already done: BLE add-on test suite passes (25/25); the five
Node-RED function bodies syntax-check clean; wiring maps regenerated.

Deployment:

1. Rebuild/reinstall the `librecoach` add-on from this repo so the updated
   `microair.py` is running.
2. Restart the Node-RED add-on — the flow-splitter
   (`restoreFunctionsTemplates: true`) restores the updated function code from
   `src/` during startup.
3. In HA, the Micro-Air climate entity should be rediscovered automatically;
   if the fan list looks stale, delete the retained
   `homeassistant/climate/microair_*_zone_*/config` message or restart the
   MQTT discovery by redeploying.

Then check, per spec acceptance criteria:

- [ ] HA fan dropdown shows exactly `auto`, `off`, `low`, `high`,
      `Cycled Low`, `Cycled High`.
- [ ] With the thermostat's fan set to manual high on the device itself,
      HA shows `high` (previously showed `medium` on some units).
- [ ] Set fan to `Cycled Low` from HA → device enters cycled low; MQTT
      command on `librecoach/ble/microair/{mac}/set` carries fan value `65`
      (watch with `mosquitto_sub` or the HA MQTT debug page). Same for
      `Cycled High` → `66`, `high` → `2`.
- [ ] The HA UI updates to the selected cycled mode immediately (optimistic),
      and stays there after the next BLE poll (~device state confirms).
- [ ] Set the device to a cycled mode from its own faceplate → HA state
      shows `Cycled Low`/`Cycled High`, not `auto`.
- [ ] While heat source is gas/furnace: each fan selection publishes its
      value in `gasFan`, including `off` → `0` and `auto` → `128`.
- [ ] In fan-only mode: `off` publishes `fanOnly: 0`. Selecting `auto`
      publishes no command, and the display reverts to the previous fan mode.
- [ ] Cool/electric-heat/auto modes: fan commands land in `coolFan` /
      `eleFan` / `autoFan` respectively. Selecting `off` publishes no command,
      and the display reverts to the previous fan mode.

## Fan-Only Mode Rejects Auto

`microair_encode_command.js` never sends `fanOnly: 128`. Selecting `auto` in
fan-only mode sends no command to the thermostat, and
`microair_optimistic_update.js` republishes the cached state so that the
display reverts. Fan-only mode sends `off`, `low`, `high`, `Cycled Low`, and
`Cycled High` in `fanOnly` as `0`, `1`, `2`, `65`, and `66`.
