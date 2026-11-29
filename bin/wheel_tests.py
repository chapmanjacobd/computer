#!/usr/bin/env pytest
"""Tests for wheel.py."""

import errno
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest
from evdev import ecodes as e

MODULE_PATH = Path(__file__).with_name("wheel.py")
spec = importlib.util.spec_from_file_location("wheel", MODULE_PATH)
wheel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wheel)


class FakeSink:
    def __init__(self):
        self.events = []

    def write(self, type, code, value):
        self.events.append((type, code, value))

    def syn(self):
        self.events.append(("syn",))


class FakeDevice:
    def __init__(
        self,
        name="Fake Mouse",
        phys="usb-fake/input0",
        path="/dev/input/event99",
        caps=None,
    ):
        self.name = name
        self.phys = phys
        self.path = path
        self.info = SimpleNamespace(
            vendor=0x1234, product=0x5678, bustype=0x3, version=0x111
        )
        self._caps = caps if caps is not None else {}

    def capabilities(self, absinfo=False):
        return self._caps


def ev(type, code, value):
    return wheel.evdev.InputEvent(0, 0, type, code, value)


def make(
    remap_sides=False,
    has_hi_res=False,
    drag_buttons=(),
    drag_pixels=40,
    rel_caps=(),
):
    sink = FakeSink()
    return wheel.WheelRemapper(
        sink,
        remap_sides=remap_sides,
        has_hi_res=has_hi_res,
        drag_buttons=drag_buttons,
        drag_pixels_per_detent=drag_pixels,
        rel_caps=rel_caps,
    ), sink


def keys(sink):
    return [event for event in sink.events if event[0] == e.EV_KEY]


def rels(sink):
    return [event for event in sink.events if event[0] == e.EV_REL]


def test_right_click_without_action_is_click():
    remapper, sink = make()
    remapper.feed(ev(e.EV_KEY, e.BTN_RIGHT, 1))
    remapper.feed(ev(e.EV_KEY, e.BTN_RIGHT, 0))

    assert keys(sink) == [
        (e.EV_KEY, e.BTN_RIGHT, 1),
        (e.EV_KEY, e.BTN_RIGHT, 0),
    ]


def test_right_click_splits_press_and_release_across_frames():
    # libinput drops a button click whose press and release share a frame.
    remapper, sink = make()
    remapper.feed(ev(e.EV_KEY, e.BTN_RIGHT, 1))
    remapper.feed(ev(e.EV_KEY, e.BTN_RIGHT, 0))

    assert sink.events == [
        (e.EV_KEY, e.BTN_RIGHT, 1),
        ("syn",),
        (e.EV_KEY, e.BTN_RIGHT, 0),
    ]


def test_right_click_with_action_is_suppressed():
    remapper, sink = make()
    remapper.feed(ev(e.EV_KEY, e.BTN_RIGHT, 1))
    remapper.feed(ev(e.EV_KEY, e.BTN_MIDDLE, 1))
    remapper.feed(ev(e.EV_KEY, e.BTN_RIGHT, 0))

    assert (e.EV_KEY, e.BTN_RIGHT, 1) not in sink.events
    assert (e.EV_KEY, e.BTN_RIGHT, 0) not in sink.events


def test_right_middle_sends_ctrl_w():
    remapper, sink = make()
    remapper.feed(ev(e.EV_KEY, e.BTN_RIGHT, 1))
    remapper.feed(ev(e.EV_KEY, e.BTN_MIDDLE, 1))

    assert keys(sink) == [
        (e.EV_KEY, e.KEY_LEFTCTRL, 1),
        (e.EV_KEY, e.KEY_W, 1),
        (e.EV_KEY, e.KEY_W, 0),
        (e.EV_KEY, e.KEY_LEFTCTRL, 0),
    ]


def test_middle_release_after_chord_is_swallowed():
    remapper, sink = make()
    remapper.feed(ev(e.EV_KEY, e.BTN_RIGHT, 1))
    remapper.feed(ev(e.EV_KEY, e.BTN_MIDDLE, 1))
    remapper.feed(ev(e.EV_KEY, e.BTN_MIDDLE, 0))

    assert (e.EV_KEY, e.BTN_MIDDLE, 0) not in sink.events
    assert (e.EV_KEY, e.BTN_MIDDLE, 1) not in sink.events


def test_plain_middle_click_is_forwarded():
    remapper, sink = make()
    remapper.feed(ev(e.EV_KEY, e.BTN_MIDDLE, 1))
    remapper.feed(ev(e.EV_KEY, e.BTN_MIDDLE, 0))

    assert keys(sink) == [
        (e.EV_KEY, e.BTN_MIDDLE, 1),
        (e.EV_KEY, e.BTN_MIDDLE, 0),
    ]


def test_middle_drag_scrolls_horizontally():
    remapper, sink = make(drag_buttons=(e.BTN_MIDDLE,))
    remapper.feed(ev(e.EV_KEY, e.BTN_MIDDLE, 1))
    remapper.feed(ev(e.EV_REL, e.REL_X, 40))

    assert rels(sink) == [(e.EV_REL, e.REL_HWHEEL, 1)]
    assert keys(sink) == []


def test_middle_drag_scrolls_vertically():
    remapper, sink = make(drag_buttons=(e.BTN_MIDDLE,))
    remapper.feed(ev(e.EV_KEY, e.BTN_MIDDLE, 1))
    remapper.feed(ev(e.EV_REL, e.REL_Y, -40))

    assert rels(sink) == [(e.EV_REL, e.REL_WHEEL, 1)]


def test_middle_drag_scrolls_vertically_downwards():
    remapper, sink = make(drag_buttons=(e.BTN_MIDDLE,))
    remapper.feed(ev(e.EV_KEY, e.BTN_MIDDLE, 1))
    remapper.feed(ev(e.EV_REL, e.REL_Y, 40))

    assert rels(sink) == [(e.EV_REL, e.REL_WHEEL, -1)]


def test_drag_scroll_prefers_hi_res_codes():
    # libinput ignores coarse wheel codes on devices that advertise hi-res.
    remapper, sink = make(
        drag_buttons=(e.BTN_MIDDLE,),
        rel_caps=[e.REL_WHEEL, e.REL_WHEEL_HI_RES, e.REL_HWHEEL_HI_RES],
    )
    remapper.feed(ev(e.EV_KEY, e.BTN_MIDDLE, 1))
    remapper.feed(ev(e.EV_REL, e.REL_X, 40))
    remapper.feed(ev(e.EV_REL, e.REL_Y, 40))

    assert rels(sink) == [
        (e.EV_REL, e.REL_HWHEEL_HI_RES, 120),
        (e.EV_REL, e.REL_WHEEL_HI_RES, -120),
    ]


def test_drag_scroll_hi_res_scales_with_movement():
    remapper, sink = make(
        drag_buttons=(e.BTN_MIDDLE,), rel_caps=[e.REL_HWHEEL_HI_RES]
    )
    remapper.feed(ev(e.EV_KEY, e.BTN_MIDDLE, 1))
    remapper.feed(ev(e.EV_REL, e.REL_X, 10))

    assert rels(sink) == [(e.EV_REL, e.REL_HWHEEL_HI_RES, 30)]


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ([-40], [(e.EV_REL, e.REL_HWHEEL, -1)]),
        ([30, 30, 20], [(e.EV_REL, e.REL_HWHEEL, 1), (e.EV_REL, e.REL_HWHEEL, 1)]),
        ([30], []),
    ],
)
def test_middle_drag_accumulates_movement_into_notches(values, expected):
    remapper, sink = make(drag_buttons=(e.BTN_MIDDLE,))
    remapper.feed(ev(e.EV_KEY, e.BTN_MIDDLE, 1))
    for value in values:
        remapper.feed(ev(e.EV_REL, e.REL_X, value))

    assert rels(sink) == expected


def test_middle_click_without_movement_is_click_when_dragging():
    remapper, sink = make(drag_buttons=(e.BTN_MIDDLE,))
    remapper.feed(ev(e.EV_KEY, e.BTN_MIDDLE, 1))
    remapper.feed(ev(e.EV_KEY, e.BTN_MIDDLE, 0))

    assert sink.events == [
        (e.EV_KEY, e.BTN_MIDDLE, 1),
        ("syn",),
        (e.EV_KEY, e.BTN_MIDDLE, 0),
    ]


def test_middle_click_with_jitter_is_click_when_dragging():
    remapper, sink = make(drag_buttons=(e.BTN_MIDDLE,))
    remapper.feed(ev(e.EV_KEY, e.BTN_MIDDLE, 1))
    remapper.feed(ev(e.EV_REL, e.REL_X, 2))
    remapper.feed(ev(e.EV_KEY, e.BTN_MIDDLE, 0))

    assert rels(sink) == []
    assert keys(sink) == [
        (e.EV_KEY, e.BTN_MIDDLE, 1),
        (e.EV_KEY, e.BTN_MIDDLE, 0),
    ]


def test_middle_click_after_drag_is_suppressed():
    remapper, sink = make(drag_buttons=(e.BTN_MIDDLE,))
    remapper.feed(ev(e.EV_KEY, e.BTN_MIDDLE, 1))
    remapper.feed(ev(e.EV_REL, e.REL_X, 120))
    remapper.feed(ev(e.EV_KEY, e.BTN_MIDDLE, 0))

    assert keys(sink) == []
    assert rels(sink) == [(e.EV_REL, e.REL_HWHEEL, 3)]


def test_motion_without_drag_button_is_forwarded():
    remapper, sink = make(drag_buttons=(e.BTN_MIDDLE,))
    remapper.feed(ev(e.EV_REL, e.REL_X, 40))

    assert rels(sink) == [(e.EV_REL, e.REL_X, 40)]


def test_middle_drag_disabled_keeps_click_and_motion():
    remapper, sink = make()
    remapper.feed(ev(e.EV_KEY, e.BTN_MIDDLE, 1))
    remapper.feed(ev(e.EV_REL, e.REL_X, 40))
    remapper.feed(ev(e.EV_KEY, e.BTN_MIDDLE, 0))

    assert rels(sink) == [(e.EV_REL, e.REL_X, 40)]
    assert keys(sink) == [
        (e.EV_KEY, e.BTN_MIDDLE, 1),
        (e.EV_KEY, e.BTN_MIDDLE, 0),
    ]


def test_right_drag_scrolls_when_configured():
    remapper, sink = make(drag_buttons=(e.BTN_RIGHT,))
    remapper.feed(ev(e.EV_KEY, e.BTN_RIGHT, 1))
    remapper.feed(ev(e.EV_REL, e.REL_X, 80))
    remapper.feed(ev(e.EV_KEY, e.BTN_RIGHT, 0))

    assert rels(sink) == [(e.EV_REL, e.REL_HWHEEL, 2)]
    assert keys(sink) == []


def test_right_click_without_movement_is_click_when_dragging():
    remapper, sink = make(drag_buttons=(e.BTN_RIGHT,))
    remapper.feed(ev(e.EV_KEY, e.BTN_RIGHT, 1))
    remapper.feed(ev(e.EV_KEY, e.BTN_RIGHT, 0))

    assert sink.events == [
        (e.EV_KEY, e.BTN_RIGHT, 1),
        ("syn",),
        (e.EV_KEY, e.BTN_RIGHT, 0),
    ]


def test_right_middle_chord_still_closes_tab_when_middle_drags():
    remapper, sink = make(drag_buttons=(e.BTN_MIDDLE,))
    remapper.feed(ev(e.EV_KEY, e.BTN_RIGHT, 1))
    remapper.feed(ev(e.EV_KEY, e.BTN_MIDDLE, 1))
    remapper.feed(ev(e.EV_REL, e.REL_X, 80))
    remapper.feed(ev(e.EV_KEY, e.BTN_MIDDLE, 0))
    remapper.feed(ev(e.EV_KEY, e.BTN_RIGHT, 0))

    assert keys(sink) == [
        (e.EV_KEY, e.KEY_LEFTCTRL, 1),
        (e.EV_KEY, e.KEY_W, 1),
        (e.EV_KEY, e.KEY_W, 0),
        (e.EV_KEY, e.KEY_LEFTCTRL, 0),
    ]
    assert rels(sink) == [(e.EV_REL, e.REL_X, 80)]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (1, [(e.EV_KEY, e.KEY_PAGEUP, 1), (e.EV_KEY, e.KEY_PAGEUP, 0)]),
        (-1, [(e.EV_KEY, e.KEY_PAGEDOWN, 1), (e.EV_KEY, e.KEY_PAGEDOWN, 0)]),
        (
            2,
            [
                (e.EV_KEY, e.KEY_PAGEUP, 1),
                (e.EV_KEY, e.KEY_PAGEUP, 0),
                (e.EV_KEY, e.KEY_PAGEUP, 1),
                (e.EV_KEY, e.KEY_PAGEUP, 0),
            ],
        ),
    ],
)
def test_right_wheel_pages_by_coarse_detents(value, expected):
    remapper, sink = make()
    remapper.feed(ev(e.EV_KEY, e.BTN_RIGHT, 1))
    remapper.feed(ev(e.EV_REL, e.REL_WHEEL, value))

    assert keys(sink) == expected
    assert rels(sink) == []


def test_right_wheel_hi_res_accumulates_to_detents():
    remapper, sink = make(has_hi_res=True)
    remapper.feed(ev(e.EV_KEY, e.BTN_RIGHT, 1))

    remapper.feed(ev(e.EV_REL, e.REL_WHEEL_HI_RES, 60))
    assert keys(sink) == []

    remapper.feed(ev(e.EV_REL, e.REL_WHEEL_HI_RES, 60))
    assert keys(sink) == [(e.EV_KEY, e.KEY_PAGEUP, 1), (e.EV_KEY, e.KEY_PAGEUP, 0)]


def test_right_wheel_hi_res_ignores_accompanying_coarse_event():
    remapper, sink = make(has_hi_res=True)
    remapper.feed(ev(e.EV_KEY, e.BTN_RIGHT, 1))
    remapper.feed(ev(e.EV_REL, e.REL_WHEEL_HI_RES, 120))
    remapper.feed(ev(e.EV_REL, e.REL_WHEEL, 1))

    assert keys(sink) == [(e.EV_KEY, e.KEY_PAGEUP, 1), (e.EV_KEY, e.KEY_PAGEUP, 0)]


def test_wheel_without_right_button_is_forwarded():
    remapper, sink = make(has_hi_res=True)
    remapper.feed(ev(e.EV_REL, e.REL_WHEEL_HI_RES, 120))
    remapper.feed(ev(e.EV_REL, e.REL_WHEEL, 1))

    assert rels(sink) == [
        (e.EV_REL, e.REL_WHEEL_HI_RES, 120),
        (e.EV_REL, e.REL_WHEEL, 1),
    ]


def test_side_buttons_remapped():
    remapper, sink = make(remap_sides=True)
    remapper.feed(ev(e.EV_KEY, e.BTN_EXTRA, 1))
    remapper.feed(ev(e.EV_KEY, e.BTN_SIDE, 1))

    assert keys(sink) == [
        (e.EV_KEY, e.KEY_PAGEUP, 1),
        (e.EV_KEY, e.KEY_PAGEDOWN, 1),
    ]


def test_side_buttons_forwarded_when_not_remapped():
    remapper, sink = make(remap_sides=False)
    remapper.feed(ev(e.EV_KEY, e.BTN_EXTRA, 1))
    remapper.feed(ev(e.EV_KEY, e.BTN_SIDE, 1))

    assert keys(sink) == [
        (e.EV_KEY, e.BTN_EXTRA, 1),
        (e.EV_KEY, e.BTN_SIDE, 1),
    ]


def test_syn_is_forwarded_exactly_once():
    remapper, sink = make()
    remapper.feed(ev(e.EV_SYN, e.SYN_REPORT, 0))

    assert sink.events == [(e.EV_SYN, e.SYN_REPORT, 0)]


def test_other_events_are_forwarded():
    remapper, sink = make()
    remapper.feed(ev(e.EV_REL, e.REL_X, 5))
    remapper.feed(ev(e.EV_MSC, e.MSC_SCAN, 0x90001))

    assert sink.events == [
        (e.EV_REL, e.REL_X, 5),
        (e.EV_MSC, e.MSC_SCAN, 0x90001),
    ]


def test_uinput_capabilities_keep_source_and_add_synthesized_keys():
    caps = {
        e.EV_KEY: [e.BTN_SIDE, e.BTN_EXTRA, e.BTN_LEFT],
        e.EV_REL: [e.REL_X, e.REL_Y, e.REL_WHEEL, e.REL_WHEEL_HI_RES],
    }
    result = wheel.uinput_capabilities(FakeDevice(caps=caps))

    assert set(result[e.EV_KEY]) >= {
        e.BTN_SIDE,
        e.BTN_EXTRA,
        e.BTN_LEFT,
        e.KEY_PAGEUP,
        e.KEY_PAGEDOWN,
        e.KEY_LEFTCTRL,
        e.KEY_W,
    }
    assert set(result[e.EV_REL]) == {
        e.REL_X,
        e.REL_Y,
        e.REL_WHEEL,
        e.REL_WHEEL_HI_RES,
        e.REL_HWHEEL,
    }


def test_uinput_capabilities_drop_syn():
    caps = {e.EV_SYN: [e.SYN_REPORT], e.EV_REL: [e.REL_WHEEL]}
    result = wheel.uinput_capabilities(FakeDevice(caps=caps))

    assert e.EV_SYN not in result


def test_has_hi_res():
    assert wheel.has_hi_res(FakeDevice(caps={e.EV_REL: [e.REL_WHEEL_HI_RES]}))
    assert not wheel.has_hi_res(FakeDevice(caps={e.EV_REL: [e.REL_WHEEL]}))


def test_virtual_device_is_detected_by_phys():
    assert wheel.is_virtual(FakeDevice(phys=wheel.VIRTUAL_PHYS))
    assert not wheel.is_virtual(FakeDevice(phys="usb-real/input0"))


def test_select_mouse_by_index():
    mice = [FakeDevice(name="a"), FakeDevice(name="b")]
    assert wheel.select_mouse(mice, "2").name == "b"


def test_select_mouse_by_name():
    mice = [FakeDevice(name="a"), FakeDevice(name="Logitech")]
    assert wheel.select_mouse(mice, "Logi").name == "Logitech"


def test_select_mouse_rejects_out_of_range():
    with pytest.raises(LookupError):
        wheel.select_mouse([FakeDevice()], "5")


def test_select_mouse_rejects_unknown_name():
    with pytest.raises(LookupError):
        wheel.select_mouse([FakeDevice(name="a")], "zzz")


def test_select_mouse_with_no_mice():
    with pytest.raises(LookupError):
        wheel.select_mouse([], "1")


class ManagedFakeDevice(FakeDevice):
    def __init__(self, *args, read_events=None, read_error=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.closed = 0
        self.read_events = read_events or []
        self.read_error = read_error

    def close(self):
        self.closed += 1

    def grab_context(self):
        import contextlib

        return contextlib.nullcontext()

    def read_loop(self):
        if self.read_error is not None:
            raise self.read_error
        yield from self.read_events


class FakeUI:
    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs
        self.events = []
        self.entered = 0
        self.exited = 0

    def __enter__(self):
        self.entered += 1
        return self

    def __exit__(self, *args):
        self.exited += 1

    def write(self, type, code, value):
        self.events.append((type, code, value))

    def syn(self):
        self.events.append(("syn",))


def test_get_mice_filters_virtual_and_non_wheel_devices(monkeypatch):
    wheels = FakeDevice(name="wheel", path="/a", caps={e.EV_REL: [e.REL_WHEEL]})
    hires = FakeDevice(name="hires", path="/b", caps={e.EV_REL: [e.REL_WHEEL_HI_RES]})
    virtual = FakeDevice(name="virtual", path="/c", phys=wheel.VIRTUAL_PHYS)
    plain = FakeDevice(name="plain", path="/d", caps={e.EV_REL: [e.REL_X]})
    devices = {"/a": wheels, "/b": hires, "/c": virtual, "/d": plain}

    class CloseTracking(FakeDevice):
        def close(self):
            self.closed = getattr(self, "closed", 0) + 1

    virtual.__class__ = CloseTracking
    plain.__class__ = CloseTracking

    def open_device(path):
        if path == "/e":
            raise wheel.evdev.EvdevError("permission denied")
        return devices[path]

    monkeypatch.setattr(
        wheel.evdev, "list_devices", lambda: ["/a", "/b", "/c", "/d", "/e"]
    )
    monkeypatch.setattr(wheel.evdev, "InputDevice", open_device)

    assert wheel.get_mice() == [wheels, hires]
    assert virtual.closed == 1
    assert plain.closed == 1


def test_select_mouse_defaults_to_only_mouse():
    only = FakeDevice(name="only")
    assert wheel.select_mouse([only], None) is only

    with pytest.raises(LookupError, match="Multiple mice"):
        wheel.select_mouse([FakeDevice(name="a"), FakeDevice(name="b")], None)


def test_create_uinput_preserves_identity(monkeypatch):
    created = []

    def fake_uinput(capabilities, **kwargs):
        created.append((capabilities, kwargs))
        return FakeUI()

    monkeypatch.setattr(wheel, "UInput", fake_uinput)
    device = FakeDevice(name="Mouse", caps={e.EV_REL: [e.REL_WHEEL]})
    wheel.create_uinput(device)
    capabilities, kwargs = created[0]
    assert set(capabilities[e.EV_KEY]) == set(wheel.SYNTHESIZED_KEYS)
    assert kwargs == {
        "name": "Mouse",
        "phys": wheel.VIRTUAL_PHYS,
        "vendor": device.info.vendor,
        "product": device.info.product,
        "bustype": device.info.bustype,
        "version": device.info.version,
    }


def test_right_wheel_hi_res_accumulates_negative_detents():
    remapper, sink = make(has_hi_res=True)
    remapper.feed(ev(e.EV_KEY, e.BTN_RIGHT, 1))
    remapper.feed(ev(e.EV_REL, e.REL_WHEEL_HI_RES, -120))

    assert keys(sink) == [
        (e.EV_KEY, e.KEY_PAGEDOWN, 1),
        (e.EV_KEY, e.KEY_PAGEDOWN, 0),
    ]
    assert remapper.hi_res_accum == 0


def test_right_wheel_hi_res_partial_negative_is_kept():
    remapper, sink = make(has_hi_res=True)
    remapper.feed(ev(e.EV_KEY, e.BTN_RIGHT, 1))
    remapper.feed(ev(e.EV_REL, e.REL_WHEEL_HI_RES, -60))

    assert keys(sink) == []
    assert remapper.hi_res_accum == -60


def test_wait_for_device_reopens_by_path(monkeypatch):
    sleeps = []
    monkeypatch.setattr(wheel.time, "sleep", lambda delay: sleeps.append(delay))

    other = ManagedFakeDevice(name="other", path="/other", phys="usb-other/input0")
    replacement = ManagedFakeDevice(name="replacement", path="/old")
    responses = iter([[other], [replacement]])
    monkeypatch.setattr(wheel, "get_mice", lambda: next(responses))

    old = ManagedFakeDevice(name="old", path="/old")
    assert wheel.wait_for_device(old, delay=0.25) is replacement
    assert sleeps == [0.25, 0.25]
    assert other.closed == 1


def test_wait_for_device_reopens_by_phys(monkeypatch):
    monkeypatch.setattr(wheel.time, "sleep", lambda delay: None)
    replacement = ManagedFakeDevice(name="replacement", path="/new", phys="usb-x")
    monkeypatch.setattr(wheel, "get_mice", lambda: [replacement])

    old = ManagedFakeDevice(name="old", path="/gone", phys="usb-x")
    assert wheel.wait_for_device(old) is replacement


def test_run_reports_uinput_failure(monkeypatch, capsys):
    def fail(device):
        raise OSError("no uinput")

    monkeypatch.setattr(wheel, "create_uinput", fail)
    assert wheel.run(ManagedFakeDevice(), remap_sides=False) == 1
    assert "Cannot create virtual input device" in capsys.readouterr().err


def test_run_reports_ebusy(monkeypatch, capsys):
    ui = FakeUI()
    monkeypatch.setattr(wheel, "create_uinput", lambda device: ui)
    device = ManagedFakeDevice(name="Mouse", read_error=OSError(errno.EBUSY, "busy"))
    assert wheel.run(device, remap_sides=False) == 1
    assert ui.entered == 1
    assert ui.exited == 1
    assert "Could not grab Mouse" in capsys.readouterr().err


def test_run_reconnects_after_disconnect(monkeypatch, capsys):
    ui = FakeUI()
    monkeypatch.setattr(wheel, "create_uinput", lambda device: ui)

    first = ManagedFakeDevice(
        name="Mouse", path="/one", read_error=OSError(errno.ENODEV, "gone")
    )
    second = ManagedFakeDevice(name="Mouse", path="/two")
    monkeypatch.setattr(wheel, "wait_for_device", lambda old: second)

    def read_loop():
        raise KeyboardInterrupt

    second.read_loop = read_loop
    with pytest.raises(KeyboardInterrupt):
        wheel.run(first, remap_sides=False)
    assert first.closed == 1
    captured = capsys.readouterr()
    assert "Mouse disconnected" in captured.err
    assert "Reconnected to Mouse (/two)" in captured.out


def test_run_swallows_close_errors(monkeypatch):
    ui = FakeUI()
    monkeypatch.setattr(wheel, "create_uinput", lambda device: ui)

    class BadClose(ManagedFakeDevice):
        def close(self):
            raise OSError("already closed")

    first = BadClose(name="Mouse", read_error=OSError(errno.ENODEV, "gone"))
    second = ManagedFakeDevice(name="Mouse", path="/two")

    def read_loop():
        raise KeyboardInterrupt

    second.read_loop = read_loop
    monkeypatch.setattr(wheel, "wait_for_device", lambda old: second)
    with pytest.raises(KeyboardInterrupt):
        wheel.run(first, remap_sides=False)


def test_main_lists_mice(monkeypatch, capsys):
    monkeypatch.setattr(wheel, "get_mice", list)
    assert wheel.main([]) == 1
    assert "No mouse wheels found" in capsys.readouterr().err

    mice = [FakeDevice(name="Mouse A", path="/dev/input/event1")]
    monkeypatch.setattr(wheel, "get_mice", lambda: mice)
    assert wheel.main([]) == 0
    output = capsys.readouterr().out
    assert "Available mice:" in output
    assert "1: Mouse A (path: /dev/input/event1)" in output


def test_main_opens_explicit_device(monkeypatch, capsys):
    device = ManagedFakeDevice(name="Mouse", path="/dev/input/event5")
    device.read_events = [
        ev(e.EV_KEY, e.BTN_SIDE, 1),
        ev(e.EV_KEY, e.BTN_SIDE, 0),
    ]

    def read_loop():
        yield from device.read_events
        raise KeyboardInterrupt

    device.read_loop = read_loop
    ui = FakeUI()
    monkeypatch.setattr(wheel.evdev, "InputDevice", lambda path: device)
    monkeypatch.setattr(wheel, "get_mice", lambda: [device])
    monkeypatch.setattr(wheel, "create_uinput", lambda device: ui)

    assert wheel.main(["/dev/input/event5", "--remap-sides"]) == 0
    assert [event for event in ui.events if event[0] == e.EV_KEY] == [
        (e.EV_KEY, e.KEY_PAGEDOWN, 1),
        (e.EV_KEY, e.KEY_PAGEDOWN, 0),
    ]
    assert "Listening for events on Mouse" in capsys.readouterr().out


def test_main_accepts_drag_scroll_options(monkeypatch):
    device = ManagedFakeDevice(name="Mouse", path="/dev/input/event5")
    device.read_events = [
        ev(e.EV_KEY, e.BTN_RIGHT, 1),
        ev(e.EV_REL, e.REL_X, 80),
        ev(e.EV_KEY, e.BTN_RIGHT, 0),
    ]

    def read_loop():
        yield from device.read_events
        raise KeyboardInterrupt

    device.read_loop = read_loop
    ui = FakeUI()
    monkeypatch.setattr(wheel.evdev, "InputDevice", lambda path: device)
    monkeypatch.setattr(wheel, "get_mice", lambda: [device])
    monkeypatch.setattr(wheel, "create_uinput", lambda device: ui)

    assert wheel.main(
        [
            "/dev/input/event5",
            "--drag-scroll",
            "right",
            "--drag-scroll-pixels",
            "80",
        ]
    ) == 0
    assert [event for event in ui.events if event[0] == e.EV_REL] == [
        (e.EV_REL, e.REL_HWHEEL, 1)
    ]
    assert not [event for event in ui.events if event[:2] == (e.EV_KEY, e.BTN_RIGHT)]


def test_main_rejects_zero_drag_scroll_pixels(monkeypatch, capsys):
    monkeypatch.setattr(wheel, "get_mice", list)
    with pytest.raises(SystemExit):
        wheel.main(["--drag-scroll-pixels", "0"])
    assert "--drag-scroll-pixels must be at least 1" in capsys.readouterr().err


def test_main_falls_back_to_selection(monkeypatch, capsys):
    def missing(path):
        raise OSError("not a device")

    monkeypatch.setattr(wheel.evdev, "InputDevice", missing)
    monkeypatch.setattr(wheel, "get_mice", list)

    assert wheel.main(["/dev/input/event5"]) == 1
    assert "No mouse wheels found!" in capsys.readouterr().err

    selected = FakeDevice(name="Logitech", path="/dev/input/event9")
    monkeypatch.setattr(wheel, "get_mice", lambda: [selected])
    monkeypatch.setattr(wheel, "run", lambda dev, remap, **options: 0)
    assert wheel.main(["Logitech"]) == 0
    assert "Listening for events on Logitech" in capsys.readouterr().out


def test_main_handles_keyboard_interrupt(monkeypatch):
    device = FakeDevice(name="Mouse", path="/dev/input/event5")
    monkeypatch.setattr(wheel.evdev, "InputDevice", lambda path: device)
    monkeypatch.setattr(wheel, "get_mice", lambda: [device])

    def interrupted(dev, remap, **options):
        raise KeyboardInterrupt

    monkeypatch.setattr(wheel, "run", interrupted)
    assert wheel.main(["/dev/input/event5"]) == 0
