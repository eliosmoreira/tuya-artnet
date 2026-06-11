"""
E27A60.py — Device wrapper for E27A60 RGBW Tuya bulbs (protocol 3.5).

DMX Channel Profile (6 channels per fixture):
  CH 0: Dimmer    (0-255)  RGB intensity. 0=OFF, 1-255=ON
  CH 1: Red       (0-255)  Red
  CH 2: Green     (0-255)  Green
  CH 3: Blue      (0-255)  Blue
  CH 4: White     (0-255)  White brightness (white mode only)
  CH 5: Color Temp(0-255)  Color temperature warm->cool (white mode only)

DPS Mapping:
  20: switch_led      (Boolean)         On/Off
  21: work_mode       ("white"/"colour") Mode selection
  22: bright_value_v2 (10-1000)         Brightness (white mode)
  23: temp_value_v2   (0-1000)          Color temperature (white mode)
  24: colour_data_v2  (HHHHSSSSVVVV)    HSV colour hex (colour mode)
"""

import colorsys
import tinytuya


class E27A60:
    CHANNELS = 6

    def __init__(self, device_id, ip, local_key, version=3.5):
        self.device_id = device_id
        self.bulb = tinytuya.BulbDevice(device_id, ip, local_key)
        self.bulb.set_version(version)
        self.bulb.set_socketPersistent(True)
        self._is_on = False
        # Last value we sent for each DP. We only push DPs whose value
        # actually changed, so a constantly-moving channel doesn't drag the
        # unchanged DPs (mode, the other-mode brightness/CT) along with it.
        self._last_dps = {}

    def _apply(self, dps):
        """Send only the DPS whose value changed since the last send.

        Returns True if anything was actually transmitted, False if every
        DP already matched what the bulb last received.
        """
        changed = {k: v for k, v in dps.items() if self._last_dps.get(k) != v}
        if not changed:
            return False
        self.bulb.set_multiple_values(changed)
        self._last_dps.update(changed)
        return True

    def turn_on(self):
        sent = self._apply({"20": True})
        self._is_on = True
        return sent

    def turn_off(self):
        sent = self._apply({"20": False})
        self._is_on = False
        return sent

    def set_colour(self, r, g, b, dimmer):
        """Set colour mode from RGB (0-255) with dimmer scaling.

        R/G/B/dimmer collapse into the single HSV datapoint 24; the mode
        DP 21 is only sent the first time (or after a mode switch).
        """
        h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
        h_deg = h * 360.0
        s_tuya = int(s * 1000)
        v_tuya = int(v * (dimmer / 255.0) * 1000)
        v_tuya = max(1, min(1000, v_tuya))
        hsv_hex = f"{int(h_deg) % 360:04x}{s_tuya:04x}{v_tuya:04x}"
        return self._apply({"21": "colour", "24": hsv_hex})

    def set_white(self, w, ct, dimmer):
        """Set white mode with brightness and color temperature.

        Brightness (22) and colour-temp (23) are independent DPs, so a frame
        that only moves brightness sends only DP 22.
        """
        brightness = int((w / 255.0) * (dimmer / 255.0) * 990 + 10)
        brightness = max(10, min(1000, brightness))
        color_temp = int((ct / 255.0) * 1000)
        color_temp = max(0, min(1000, color_temp))
        return self._apply({
            "21": "white",
            "22": brightness,
            "23": color_temp,
        })

    def update_from_dmx(self, channels):
        """Update lamp from 6 DMX channel values [dimmer, r, g, b, w, ct].

        Returns True if a command was sent, False if skipped.
        """
        dimmer = channels[0]
        r = channels[1]
        g = channels[2]
        b = channels[3]
        w = channels[4]
        ct = channels[5]

        has_colour = dimmer > 0 or r > 0 or g > 0 or b > 0
        has_white = w > 0 or ct > 0

        if not has_colour and not has_white:
            if self._is_on:
                return self.turn_off()
            return False

        sent = False
        if not self._is_on:
            sent |= self.turn_on()

        if has_colour:
            sent |= self.set_colour(r, g, b, dimmer)
        else:
            sent |= self.set_white(w, ct, dimmer)

        return sent
