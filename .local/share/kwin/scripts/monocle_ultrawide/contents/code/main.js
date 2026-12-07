"use strict";

// The ultrawide can land on any DisplayPort port and enumerate as either
// "DP-2" (Wayland) or "DisplayPort-2" (X11).
const OUTPUT_NAME_PATTERN = /^(?:displayport|dp)-\d+$/;
const SIDE_GAP = 700;
const ARRANGE_DELAY = 50;
const EDGE_ZONE = 70;
const GRID_LEFT = 0;
const GRID_CENTER_TOP = 1;
const GRID_CENTER_BOTTOM = 2;
const GRID_RIGHT = 3;
const IGNORED_CLASSES = new Set([
    "krunner",
    "yakuake",
    "spectacle",
    "kded5",
    "xwaylandvideobridge",
    "plasmashell",
    "ksplashqml",
    "org.kde.plasmashell",
    "org.kde.polkit-kde-authentication-agent-1",
    "org.kde.kruler",
    "kruler",
    "kwin_wayland",
    "ksmserver-logout-greeter",
]);

function text(value) {
    return value == null ? "" : String(value).toLowerCase();
}

function contains(value, needle) {
    return text(value).indexOf(needle) !== -1;
}

function isMonocleOutput(output) {
    return !!output && OUTPUT_NAME_PATTERN.test(text(output.name));
}

function isIgnored(window) {
    if (!window || window.deleted || !window.normalWindow || window.popupWindow ||
        window.hidden || window.specialWindow || window.fullScreen) {
        return true;
    }

    if (IGNORED_CLASSES.has(text(window.resourceClass)) ||
        contains(window.caption, "mpv") ||
        contains(window.windowRole, "quake")) {
        return true;
    }

    return window.keepAbove ||
        window.skipTaskbar || window.skipPager ||
        window.dialog || window.splash || window.utility ||
        window.transient || window.modal || window.resizeable === false;
}

function isOnCurrentDesktop(window) {
    return window.onAllDesktops ||
        window.desktops.length === 0 ||
        window.desktops.includes(workspace.currentDesktop);
}

function isOnCurrentActivity(window) {
    return window.activities.length === 0 ||
        window.activities.includes(workspace.currentActivity);
}

function isManaged(window) {
    return !isIgnored(window) &&
        isMonocleOutput(window.output) &&
        !window.minimized &&
        isOnCurrentDesktop(window) &&
        isOnCurrentActivity(window);
}

const managedWindows = new Set();
const initializedWindows = new Set();
const manualSlots = new Map();
const activeMoves = new Set();

function initializeWindow(window) {
    if (!window || initializedWindows.has(window) ||
        !window.output || window.minimized || !window.normalWindow) {
        return;
    }

    initializedWindows.add(window);
    window.keepAbove = false;
    window.keepBelow = false;
    if (isIgnored(window)) {
        return;
    }

    if (isMonocleOutput(window.output) ||
        !window.maximizable || window.maximizeMode > 0) {
        return;
    }

    window.setMaximize(true, true);
}

function getLayoutArea(area) {
    return {
        x: area.x + SIDE_GAP,
        y: area.y,
        width: area.width - SIDE_GAP * 2,
        height: area.height,
    };
}

// Drop zones (by cursor position): the side gaps are the left/right slots;
// in the center column, dropping near the top/bottom screen edge picks that
// half; anywhere else is monocle.
function getDropSlot(point, area) {
    const layout = getLayoutArea(area);
    if (point.x < layout.x) {
        return GRID_LEFT;
    }
    if (point.x >= layout.x + layout.width) {
        return GRID_RIGHT;
    }
    if (point.y < layout.y + EDGE_ZONE) {
        return GRID_CENTER_TOP;
    }
    if (point.y >= layout.y + layout.height - EDGE_ZONE) {
        return GRID_CENTER_BOTTOM;
    }
    return undefined;
}

function getGridGeometry(area, slot) {
    const layout = getLayoutArea(area);
    const centerHeight = Math.floor(layout.height / 2);

    switch (slot) {
        case GRID_LEFT:
            return { x: area.x, y: area.y, width: SIDE_GAP, height: area.height };
        case GRID_CENTER_TOP:
            return { x: layout.x, y: layout.y, width: layout.width, height: centerHeight };
        case GRID_CENTER_BOTTOM:
            return {
                x: layout.x,
                y: layout.y + centerHeight,
                width: layout.width,
                height: layout.height - centerHeight,
            };
        case GRID_RIGHT:
            return {
                x: layout.x + layout.width,
                y: area.y,
                width: area.x + area.width - layout.x - layout.width,
                height: area.height,
            };
    }
}

function updateManualSlot(window, wasResize) {
    if (!isManaged(window)) {
        manualSlots.delete(window);
        scheduleArrange();
        return;
    }
    if (wasResize) {
        scheduleArrange();
        return;
    }

    const area = workspace.clientArea(KWin.MaximizeArea, window);
    const slot = getDropSlot(workspace.cursorPos, area);
    if (slot === undefined) {
        manualSlots.delete(window);
        scheduleArrange();
        return;
    }

    for (const [otherWindow, otherSlot] of manualSlots) {
        if (otherWindow === window || otherSlot === slot) {
            manualSlots.delete(otherWindow);
        }
    }
    manualSlots.set(window, slot);
    scheduleArrange();
}

function arrange() {
    for (const window of workspace.windowList()) {
        if (activeMoves.has(window)) {
            continue;
        }

        initializeWindow(window);

        if (!isManaged(window)) {
            if (!managedWindows.has(window)) {
                continue;
            }

            if (!window.output || isMonocleOutput(window.output)) {
                if (isIgnored(window)) {
                    manualSlots.delete(window);
                    managedWindows.delete(window);
                }
                continue;
            }

            if (!isIgnored(window) && window.maximizable && !window.fullScreen) {
                window.setMaximize(true, true);
            }
            manualSlots.delete(window);
            managedWindows.delete(window);
            continue;
        }

        managedWindows.add(window);

        if (window.maximizeMode > 0) {
            window.setMaximize(false, false);
        }

        if (window.tile) {
            window.tile = null;
        }

        const geometry = workspace.clientArea(KWin.MaximizeArea, window);
        const manualSlot = manualSlots.get(window);
        if (manualSlot !== undefined) {
            window.frameGeometry = getGridGeometry(geometry, manualSlot);
            continue;
        }

        const width = geometry.width - SIDE_GAP * 2;
        if (width <= 0) {
            continue;
        }

        window.frameGeometry = {
            x: geometry.x + SIDE_GAP,
            y: geometry.y,
            width: width,
            height: geometry.height,
        };
    }
}

let arrangePending = false;
const arrangeTimer = new QTimer();
arrangeTimer.interval = ARRANGE_DELAY;
arrangeTimer.timeout.connect(() => {
    arrangeTimer.stop();
    arrangePending = false;
    arrange();
});

function scheduleArrange() {
    if (arrangePending) {
        return;
    }

    arrangePending = true;
    arrangeTimer.start();
}

// Screen hotplug and wake leave the output geometry briefly stale: the first
// arrange can still see the previous monitor's area. Re-arrange a couple of
// times after the layout settles so the monocle geometry ends up correct
// without having to switch outputs twice.
const settleTimers = new Set();

function scheduleSettleArrange() {
    scheduleArrange();
    for (const delay of [500, 2000]) {
        const timer = new QTimer();
        timer.interval = delay;
        timer.timeout.connect(() => {
            timer.stop();
            settleTimers.delete(timer);
            scheduleArrange();
        });
        settleTimers.add(timer);
        timer.start();
    }
}

function watchWindow(window) {
    if (!window || window.deleted) {
        return;
    }

    window.outputChanged.connect(scheduleArrange);
    window.desktopsChanged.connect(scheduleArrange);
    window.activitiesChanged.connect(scheduleArrange);
    window.minimizedChanged.connect(scheduleArrange);
    window.fullScreenChanged.connect(scheduleArrange);
    if (window.keepAboveChanged) {
        window.keepAboveChanged.connect(scheduleArrange);
    }
    if (window.keepBelowChanged) {
        window.keepBelowChanged.connect(scheduleArrange);
    }
    if (window.skipTaskbarChanged) {
        window.skipTaskbarChanged.connect(scheduleArrange);
    }
    if (window.skipPagerChanged) {
        window.skipPagerChanged.connect(scheduleArrange);
    }
    let wasResize = false;
    window.interactiveMoveResizeStarted.connect(() => {
        wasResize = !!window.resize;
        activeMoves.add(window);
    });
    window.interactiveMoveResizeFinished.connect(() => {
        activeMoves.delete(window);
        updateManualSlot(window, wasResize);
    });
}

function main() {
    workspace.windowList().forEach(watchWindow);
    workspace.windowAdded.connect((window) => {
        watchWindow(window);
        scheduleArrange();
    });
    workspace.windowRemoved.connect((window) => {
        activeMoves.delete(window);
        initializedWindows.delete(window);
        manualSlots.delete(window);
        managedWindows.delete(window);
        scheduleArrange();
    });
    workspace.currentDesktopChanged.connect(scheduleArrange);
    workspace.currentActivityChanged.connect(scheduleArrange);
    workspace.screensChanged.connect(scheduleSettleArrange);
    workspace.virtualScreenGeometryChanged.connect(scheduleSettleArrange);
    if (workspace.clientAreaChanged) {
        workspace.clientAreaChanged.connect(scheduleSettleArrange);
    }
    scheduleArrange();
}

main();
