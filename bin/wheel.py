#!/usr/bin/python3
import argparse
import errno
import sys
import time

import evdev
from evdev import UInput
from evdev import ecodes as e

# Unique phys so we can tell our own uinput device apart from real mice.  The
# device name and IDs are copied from the source device so compositors such as
# KWin keep applying the user's per-device pointer settings to it.
VIRTUAL_PHYS = "wheel-remap/virtual"

# Keys we synthesize on top of whatever the physical device supports.
SYNTHESIZED_KEYS = (
    e.KEY_PAGEUP,
    e.KEY_PAGEDOWN,
    e.KEY_LEFTCTRL,
    e.KEY_W,
)

HI_RES_PER_DETENT = 120

# Buttons that can be held to scroll by moving the device, named after the
# ``--drag-scroll`` argument.
DRAG_SCROLL_BUTTONS = {
    "none": (),
    "middle": (e.BTN_MIDDLE,),
    "right": (e.BTN_RIGHT,),
    "both": (e.BTN_MIDDLE, e.BTN_RIGHT),
}

# Axis moved while a drag-scroll button is held, and the wheel codes it drives:
# (coarse code, hi-res code, sign). The kernel reports motion and horizontal
# wheel movement in the same direction, but positive REL_Y is down while
# positive REL_WHEEL is up, so vertical needs its sign flipped.
DRAG_SCROLL_AXES = {
    e.REL_X: (e.REL_HWHEEL, e.REL_HWHEEL_HI_RES, 1),
    e.REL_Y: (e.REL_WHEEL, e.REL_WHEEL_HI_RES, -1),
}

# Movement below this many pixels is treated as jitter from pressing the
# button, so it neither scrolls nor turns the click into a scroll.
DRAG_SCROLL_DEADZONE = 3.0

# Axes we may synthesize on the virtual device even if the physical one lacks
# them.  The kernel drops any event code a device does not advertise.
SYNTHESIZED_REL = (e.REL_HWHEEL, e.REL_WHEEL)


def get_mice():
    mice = []
    for path in evdev.list_devices():
        try:
            dev = evdev.InputDevice(path)
        except (evdev.EvdevError, OSError):
            continue
        if is_virtual(dev):
            dev.close()
            continue
        rel = set(dev.capabilities().get(e.EV_REL, ()))
        if e.REL_WHEEL in rel or e.REL_WHEEL_HI_RES in rel:
            mice.append(dev)
        else:
            dev.close()
    return mice


def is_virtual(dev):
    return dev.phys == VIRTUAL_PHYS


def has_hi_res(dev):
    return e.REL_WHEEL_HI_RES in dev.capabilities().get(e.EV_REL, ())


def select_mouse(mice, arg):
    if not mice:
        raise LookupError("No mouse wheels found!")
    if arg is None:
        if len(mice) == 1:
            return mice[0]
        raise LookupError("Multiple mice found; specify one")
    if arg.isnumeric():
        index = int(arg)
        if not 1 <= index <= len(mice):
            raise LookupError(f"No mouse {index}; found {len(mice)}")
        return mice[index - 1]
    matches = [dev for dev in mice if arg in dev.name]
    if not matches:
        raise LookupError(f"No mouse matching {arg!r}")
    return matches[0]


def uinput_capabilities(dev):
    """Capabilities for the virtual device, preserving the source device's.

    The kernel drops any event code a device does not advertise, so every key
    and relative axis the physical mouse reports must be declared here or it
    would be lost.
    """
    caps = {
        event_type: tuple(codes)
        for event_type, codes in dev.capabilities(absinfo=True).items()
        if event_type not in (e.EV_SYN, e.EV_FF)
    }
    caps[e.EV_KEY] = tuple(sorted(set(caps.get(e.EV_KEY, ())) | set(SYNTHESIZED_KEYS)))
    caps[e.EV_REL] = tuple(sorted(set(caps.get(e.EV_REL, ())) | set(SYNTHESIZED_REL)))
    return caps


def create_uinput(dev):
    info = dev.info
    return UInput(
        uinput_capabilities(dev),
        name=dev.name,
        phys=VIRTUAL_PHYS,
        vendor=info.vendor,
        product=info.product,
        bustype=info.bustype,
        version=info.version,
    )


class WheelRemapper:
    """Turn a mouse event stream into remapped events on ``sink``.

    ``EV_SYN`` frames from the device are forwarded as they arrive, so
    synthesized events are flushed by the following SYN.  Clicks are the
    exception: libinput drops a button press and release that arrive in the
    same frame, so a click is split across two frames with ``sink.syn()``.

    With ``drag_buttons`` set, holding one of those buttons turns movement
    into scrolling instead of pointer motion, and a press without movement
    still becomes an ordinary click on release.
    """

    def __init__(
        self,
        sink,
        remap_sides=False,
        has_hi_res=False,
        drag_buttons=(),
        drag_pixels_per_detent=40,
        rel_caps=(),
    ):
        self.sink = sink
        self.remap_sides = remap_sides
        self.has_hi_res = has_hi_res
        self.drag_buttons = frozenset(drag_buttons)
        self.drag_pixels_per_detent = drag_pixels_per_detent
        self.rel_caps = frozenset(rel_caps)
        self.right_pressed = False
        self.pressed_action = False
        self.swallowed_middle = False
        self.hi_res_accum = 0
        self.drag_button = None
        self.drag_moved = False
        self.drag_acc = {}

    def feed(self, event):
        if event.type == e.EV_KEY:
            self._key(event)
        elif event.type == e.EV_REL:
            self._rel(event)
        else:
            self.sink.write(event.type, event.code, event.value)

    def _key(self, event):
        code, value = event.code, event.value

        if code == e.BTN_RIGHT:
            if value == 1:
                self.right_pressed = True
                self.pressed_action = False
                self.hi_res_accum = 0
                if code in self.drag_buttons:
                    self._start_drag(code)
            elif value == 0:
                if not self.pressed_action and not self._drag_scrolled(code):
                    # Right button pressed and released without another action:
                    # emit a plain right click, in two frames.
                    self._click(code)
                self.right_pressed = False
                self.hi_res_accum = 0
                self._finish_drag(code)
            return

        if code == e.BTN_MIDDLE:
            if self.swallowed_middle:
                if value == 0:
                    self.swallowed_middle = False
                return
            if value == 1 and self.right_pressed:
                self._tap_ctrl_w()
                self.pressed_action = True
                self.swallowed_middle = True
                return
            if code in self.drag_buttons:
                if value == 1:
                    self._start_drag(code)
                else:
                    if not self._drag_scrolled(code):
                        self._click(code)
                    self._finish_drag(code)
                return
            self.sink.write(event.type, code, value)
            return

        if self.remap_sides and code == e.BTN_EXTRA:
            self.sink.write(e.EV_KEY, e.KEY_PAGEUP, value)
            return

        if self.remap_sides and code == e.BTN_SIDE:
            self.sink.write(e.EV_KEY, e.KEY_PAGEDOWN, value)
            return

        self.sink.write(event.type, code, value)

    def _rel(self, event):
        code, value = event.code, event.value

        if self.drag_button is not None and code in DRAG_SCROLL_AXES:
            self._drag_motion(code, value)
            return

        if code in (e.REL_WHEEL, e.REL_WHEEL_HI_RES) and self.right_pressed:
            if code == e.REL_WHEEL_HI_RES:
                self._page_hi_res(value)
            elif not self.has_hi_res:
                self._page_presses(value)
            self.pressed_action = True
            return

        self.sink.write(event.type, code, value)

    def _start_drag(self, code):
        if self.drag_button is not None:
            return
        self.drag_button = code
        self.drag_moved = False
        self.drag_acc = {axis: 0.0 for axis in DRAG_SCROLL_AXES}

    def _finish_drag(self, code):
        if self.drag_button != code:
            return
        self.drag_button = None
        self.drag_moved = False

    def _drag_scrolled(self, code):
        return self.drag_button == code and self.drag_moved

    def _drag_motion(self, axis, value):
        self.drag_acc[axis] += value
        if not self.drag_moved:
            travel = max(abs(moved) for moved in self.drag_acc.values())
            if travel < DRAG_SCROLL_DEADZONE:
                return
            self.drag_moved = True

        wheel_code, hi_res_code, sign = DRAG_SCROLL_AXES[axis]
        if hi_res_code in self.rel_caps:
            # libinput ignores the coarse wheel codes on a device that
            # advertises the hi-res versions, so synthesize those instead.
            units = int(
                self.drag_acc[axis] * HI_RES_PER_DETENT / self.drag_pixels_per_detent
            )
            if units == 0:
                return
            self.drag_acc[axis] -= (
                units * self.drag_pixels_per_detent / HI_RES_PER_DETENT
            )
            self.sink.write(e.EV_REL, hi_res_code, units * sign)
            return

        detents = int(self.drag_acc[axis] / self.drag_pixels_per_detent)
        if detents == 0:
            return
        self.drag_acc[axis] -= detents * self.drag_pixels_per_detent
        self.sink.write(e.EV_REL, wheel_code, detents * sign)

    def _click(self, code):
        self.sink.write(e.EV_KEY, code, 1)
        self.sink.syn()
        self.sink.write(e.EV_KEY, code, 0)

    def _tap_ctrl_w(self):
        self.sink.write(e.EV_KEY, e.KEY_LEFTCTRL, 1)
        self.sink.write(e.EV_KEY, e.KEY_W, 1)
        self.sink.write(e.EV_KEY, e.KEY_W, 0)
        self.sink.write(e.EV_KEY, e.KEY_LEFTCTRL, 0)

    def _page_presses(self, count):
        code = e.KEY_PAGEUP if count > 0 else e.KEY_PAGEDOWN
        for _ in range(abs(count)):
            self.sink.write(e.EV_KEY, code, 1)
            self.sink.write(e.EV_KEY, code, 0)

    def _page_hi_res(self, value):
        self.hi_res_accum += value
        while self.hi_res_accum >= HI_RES_PER_DETENT:
            self.sink.write(e.EV_KEY, e.KEY_PAGEUP, 1)
            self.sink.write(e.EV_KEY, e.KEY_PAGEUP, 0)
            self.hi_res_accum -= HI_RES_PER_DETENT
        while self.hi_res_accum <= -HI_RES_PER_DETENT:
            self.sink.write(e.EV_KEY, e.KEY_PAGEDOWN, 1)
            self.sink.write(e.EV_KEY, e.KEY_PAGEDOWN, 0)
            self.hi_res_accum += HI_RES_PER_DETENT


def wait_for_device(old, delay=1.0):
    """Wait for a disconnected device to come back (same path or phys)."""
    while True:
        time.sleep(delay)
        found = None
        for dev in get_mice():
            if found is None and (dev.path == old.path or (old.phys and dev.phys == old.phys)):
                found = dev
            else:
                dev.close()
        if found is not None:
            return found


def run(device, remap_sides, drag_buttons=(), drag_pixels_per_detent=40):
    while True:
        try:
            ui = create_uinput(device)
        except (OSError, evdev.UInputError) as exc:
            print(
                f"Cannot create virtual input device: {exc}\n"
                "Check that /dev/uinput is writable (input group or udev rule).",
                file=sys.stderr,
            )
            return 1

        with ui:
            remapper = WheelRemapper(
                ui,
                remap_sides=remap_sides,
                has_hi_res=has_hi_res(device),
                drag_buttons=drag_buttons,
                drag_pixels_per_detent=drag_pixels_per_detent,
                rel_caps=device.capabilities().get(e.EV_REL, ()),
            )
            try:
                with device.grab_context():  # get exclusive access
                    for event in device.read_loop():
                        remapper.feed(event)
            except OSError as exc:
                if exc.errno == errno.EBUSY:
                    print(f"Could not grab {device.name}: {exc}", file=sys.stderr)
                    return 1
                print(f"{device.name} disconnected ({exc}); waiting for it to return", file=sys.stderr, flush=True)

        try:
            device.close()
        except OSError:
            pass
        device = wait_for_device(device)
        print(f"Reconnected to {device.name} ({device.path})", flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Select a mouse device with a scroll wheel.")
    parser.add_argument("device", nargs="?", help="Path to the device (e.g., /dev/input/eventX).")
    parser.add_argument("--remap-sides", action="store_true", help="Enable remapping of side buttons to PageUp/PageDown.")
    parser.add_argument(
        "--drag-scroll",
        choices=tuple(DRAG_SCROLL_BUTTONS),
        default="middle",
        help="Button to hold while moving the device to scroll by movement (default: middle).",
    )
    parser.add_argument(
        "--drag-scroll-pixels",
        type=int,
        default=40,
        metavar="PIXELS",
        help="Device movement in pixels per scroll notch while drag scrolling (default: 40).",
    )
    args = parser.parse_args(argv)

    if args.drag_scroll_pixels < 1:
        parser.error("--drag-scroll-pixels must be at least 1")

    mice = get_mice()

    if not args.device:
        if not mice:
            print("No mouse wheels found!", file=sys.stderr)
            return 1
        print("Available mice:")
        for i, dev in enumerate(mice):
            print(f"{i + 1}: {dev.name} (path: {dev.path})")
        return 0

    try:
        device = evdev.InputDevice(args.device)
    except (evdev.EvdevError, OSError):
        try:
            device = select_mouse(mice, args.device)
        except LookupError as exc:
            print(exc, file=sys.stderr)
            return 1

    print(f"Listening for events on {device.name} ({device.path})", flush=True)

    try:
        return run(
            device,
            args.remap_sides,
            drag_buttons=DRAG_SCROLL_BUTTONS[args.drag_scroll],
            drag_pixels_per_detent=args.drag_scroll_pixels,
        )
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
