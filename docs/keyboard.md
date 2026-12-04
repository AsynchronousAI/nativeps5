# Keyboard and mouse

You can play without a pad. The keyboard works as a pad, and the mouse can act as the right stick
or as the touch pad. A connected pad keeps working alongside them.

## Default keys

| Pad | Key |
|---|---|
| Left stick | W A S D |
| Right stick | T (up), F (left), G (down), H (right) |
| Cross / Circle / Square / Triangle | J / L / K / I |
| D-pad | arrow keys |
| L1 / R1 | Q / E |
| L2 / R2 | Z / C (a key press counts as a full trigger pull) |
| L3 / R3 (stick click) | Left Shift / Left Ctrl |
| Options | Return |
| Touch pad click | Backspace |
| Touch pad, right side | Tab |

To change the keys: Kyty reads a keymap from its configuration, which the Kyty launcher's input-mapping
dialog writes. `nps5 run` has no keymap option yet, so without the launcher the keys above apply.

## Extra keys

| Key | What it does |
|---|---|
| F7 | Mouse as right stick, on or off. |
| F8 | Moves the keyboard to the next player. By default the keyboard and player 1's pad share player 1. |
| F6 | Emulated touch-pad mode, on or off. |
| 1 / 2 / 3 | Cycle speaker volume, vibration strength and trigger-effect strength. |

The window keys (F11 fullscreen, F2 performance overlay, Cmd+Q quit and more) are listed in
[the ASTRO BOT EU 01.019 note](astrobot-eu-01019.md#keys); they work the same for every title.

## Mouse as touch pad

Hold the left mouse button and drag in the game window: that is one finger on the touch pad. A short
click is a short touch, not a touch-pad click; the touch-pad click stays on Backspace.

The setting is `NPS5_MOUSE_TOUCHPAD`. Unset or `1`: on, unless your pad has its own touch pad (the
pad's touch pad then wins). `0`: off. `force`: on even with a touch-pad pad.

## Limits

- **Motion controls** (gyro, tilt) have no default key. Gyro emulation can be toggled from a key
  or pad button that you map in the Kyty launcher (the "Gyro emulation toggle" row); on a pad it
  defaults to the Back / Share button.
- **Pressure:** sticks and triggers from keys are all-or-nothing, with no half tilt or half pull.
- **Window focus:** keys only reach the game while its window has focus. Click into the window once
  if keys do nothing.
