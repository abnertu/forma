// The workspace overview. Hyprland opens it through a global shortcut, so no
// process starts between the key and the first frame, and the items stay loaded.
// This file holds the data, the pick and each act. A look file holds the arrows.

// The module of GlobalShortcut does not name the module of its base type, so the
// linter finds neither. It reports the base type at a line that does not use it.
// qmllint disable import
import QtQuick
import Quickshell
import Quickshell.Hyprland
import Quickshell.Io
import Quickshell.Wayland
import "Layout.js" as Layout
import "Moves.js" as Moves
import "Search.js" as Search

ShellRoot {
    id: shell

    readonly property string namespace: "nix-config-overview"
    readonly property var looks: ({
            grid: "GridLook.qml",
            list: "ListLook.qml"
        })
    // What Nix decided: the layout and the path of `noctalia`.
    readonly property var configuration: {
        try {
            return JSON.parse(settingsFile.text());
        } catch (error) {
            return {};
        }
    }
    property alias theme: style
    property alias attention: callers
    readonly property var look: loader.item

    property bool open: false
    // The picked workspace, and the address of the picked window or "".
    property int workspace: 1
    property string window: ""
    property string query: ""
    // The workspace on the screen when the overview opened.
    property int origin: 1
    property int dropTarget: 0
    // The first column of the run of a workspace, where a person moved it.
    property var starts: ({})

    // The objects of `hyprctl -j`. Quickshell sets them one by one, so read()
    // runs once after the last one.
    readonly property var toplevels: Hyprland.toplevels.values
    readonly property var answers: [toplevels, Hyprland.workspaces.values, Hyprland.monitors.values].map(list => list.map(item => item.lastIpcObject))
    // The foreign toplevel of a window can come after its data.
    readonly property var managed: toplevels.filter(toplevel => toplevel.wayland).map(toplevel => toplevel.lastIpcObject.address)
    property var scene: Layout.scene([], [], [], [])
    // The same windows as toplevels of Quickshell, the lowest one first.
    readonly property var stack: scene.windows.map(item => toplevels.find(toplevel => toplevel.lastIpcObject.address === item.address)).filter(Boolean)
    readonly property var screen: overlay.screen ?? ({
            width: 1920,
            height: 1080
        })

    // The windows in the order of Tab, and those that match the search text.
    readonly property var searched: open ? stack.map(toplevel => ({
                address: toplevel.lastIpcObject.address,
                class: toplevel.lastIpcObject.class,
                title: toplevel.title,
                urgent: attention.calls[toplevel.lastIpcObject.address] === true,
                lastUse: toplevel.lastIpcObject.focusHistoryID,
                // On an empty workspace no window has the focus.
                focused: toplevel.lastIpcObject.focusHistoryID === 0 && toplevel.lastIpcObject.workspace.id === origin
            })) : []
    readonly property var found: Search.find(searched, query)

    // A cell keeps its place until the overview closes, also when a move
    // empties its workspace or fills the free one. Until the first change, the
    // list is empty, because the answers of refresh() still arrive.
    property var kept: []
    readonly property var ids: kept.length === 0 ? scene.ids : Array.from(new Set(kept.concat(scene.ids.slice(0, -1)))).sort((a, b) => a - b)
    readonly property int freeId: (kept.length === 0 ? scene.ids : kept).slice(-1)[0]
    // The ids with a cell, and 0 for the panel of the list.
    readonly property var views: look ? look.panel ? ids.concat(0) : ids : []

    // Brings the picked window into the run as soon as its move is in the data.
    property bool following: false

    // For a delegate whose workspace is gone, until the model removes it.
    readonly property var goneCell: ({
            rect: Qt.rect(0, 0, 0, 0),
            frame: null
        })

    // Asks each view for a new picture, or only those that the timer refreshes.
    signal capture(bool all)

    onAnswersChanged: Qt.callLater(read)
    onManagedChanged: Qt.callLater(read)

    function read() {
        scene = Layout.scene(answers[0], answers[1], answers[2], managed);
        if (!windowAt(window))
            window = "";

        if (following && reveal())
            following = false;
    }

    function keep() {
        if (kept.length === 0)
            kept = scene.ids;
    }

    function cellOf(view) {
        return view === 0 ? look.panel : look.cells[view] ?? goneCell;
    }

    // Quickshell asks for all data at its start. A refresh at the same time would
    // replace that request, and a refresh adds no workspace without windows.
    function refresh() {
        Hyprland.refreshMonitors();
        Hyprland.refreshWorkspaces();
        Hyprland.refreshToplevels();
    }

    function windowAt(address) {
        return scene.windows.find(item => item.address === address);
    }

    function windowsOn(id) {
        return scene.windows.filter(item => item.workspace === id);
    }

    function isUrgent(id) {
        return windowsOn(id).some(item => attention.calls[item.address] === true);
    }

    function show() {
        refresh();
        origin = Hyprland.focusedWorkspace?.id ?? 1;
        workspace = origin;
        window = "";
        query = "";
        dropTarget = 0;
        starts = {};
        kept = [];
        following = false;
        afterClose.act = "";
        open = true;
        style.retry();
        capture(true);
    }

    function hide() {
        open = false;
    }

    function pickWorkspace(id) {
        workspace = id;
        window = "";
    }

    function pickWindow(address) {
        const found = windowAt(address);
        if (!found)
            return;

        workspace = found.workspace;
        window = address;
        reveal();
    }

    // Moves the run of columns to the picked window. False while it has no place.
    function reveal() {
        if (windowAt(window)?.workspace !== workspace)
            return false;

        const index = look.view.columns.findIndex(column => column.includes(window));
        if (index >= 0)
            startRun(workspace, Layout.startFor(look.view, index));

        return true;
    }

    function startRun(id, column) {
        starts = Object.assign({}, starts, {
            [id]: column
        });
    }

    // Without a picked window on the picked workspace, a step only picks the
    // first column on the screen. `order` holds the addresses to walk, and
    // `first` the place of that column.
    function step(order, first, direction) {
        if (order.length === 0)
            return;

        const index = order.indexOf(window);
        const next = index < 0 ? first : index + direction;
        pickWindow(order[Math.max(0, Math.min(order.length - 1, next))]);
    }

    function stepWorkspace(by, moves) {
        const next = ids[ids.indexOf(workspace) + by];
        if (next === undefined)
            return;

        if (moves)
            movePicked(next);
        else
            pickWorkspace(next);
    }

    function go(id) {
        hide();
        Hyprland.dispatch(`hl.dsp.focus({ workspace = ${id} })`);
    }

    // While the layer has the keyboard, Hyprland gives the focus to the window
    // under the pointer when it closes, so the act waits for the end of the layer.
    // follow_focus is false, so a focus alone leaves a column off the screen.
    function goTo(address) {
        const target = windowAt(address);
        hide();
        if (!target)
            return;

        const focus = `hl.dsp.focus({ window = "address:${address}" })`;
        const space = scene.spaces[target.workspace];
        if (target.floating || !space?.scrolling || Layout.isInside(target, space.box))
            afterClose.act = focus;
        else
            afterClose.act = `function() hl.dispatch(${focus}); hl.dispatch(hl.dsp.layout("center")) end`;
    }

    function close(address) {
        Hyprland.dispatch(`hl.dsp.window.close({ window = "address:${address}" })`);
    }

    function move(address, id) {
        if (id < 1 || windowAt(address)?.workspace === id)
            return;

        keep();
        for (const item of Moves.withFrame(address, answers[0]))
            Hyprland.dispatch(`hl.dsp.window.move({ workspace = ${id}, follow = false, window = "address:${item}" })`);
    }

    // The pick stays on the window.
    function movePicked(id) {
        if (window === "")
            return;

        move(window, id);
        workspace = id;
        following = true;
    }

    function search(text) {
        query = text;
        if (text === "")
            return;

        if (found.length > 0)
            pickWindow(found[0].address);
        else
            window = "";
    }

    function enter() {
        if (query !== "" && found.length === 0)
            return;

        if (window !== "")
            goTo(window);
        else
            go(workspace);
    }

    function press(event) {
        // The position of the keys 1 to 0, as `code:10` to `code:19` in the
        // binds of Hyprland. With Shift, the symbol depends on the layout.
        const number = event.nativeScanCode - 9;
        const typed = !(event.modifiers & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)) && event.text.length === 1 && event.text >= " " && event.text !== "\u007f";
        if (event.key === Qt.Key_Escape)
            query === "" ? hide() : search("");
        else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter)
            enter();
        else if (event.key === Qt.Key_Tab)
            pickWindow(Search.step(found, window, 1));
        else if (event.key === Qt.Key_Backtab)
            pickWindow(Search.step(found, window, -1));
        else if (event.key === Qt.Key_Backspace)
            search(query.slice(0, -1));
        else if (event.modifiers & Qt.ShiftModifier && number >= 1 && number <= 10)
            movePicked(number);
        else if (!look.press(event)) {
            if (!typed)
                return false;

            search(query + event.text);
        }

        return true;
    }

    // The workspace whose cell or panel holds a point of the layer, or 0.
    function workspaceAt(point) {
        const holds = rect => point.x >= rect.x && point.x < rect.x + rect.width && point.y >= rect.y && point.y < rect.y + rect.height;
        if (look.panel && holds(look.panel.rect))
            return workspace;

        return ids.find(id => holds(look.cells[id].rect)) ?? 0;
    }

    Theme {
        id: style

        noctalia: shell.configuration.noctalia ?? ""
    }

    Attention {
        id: callers
    }

    FileView {
        id: settingsFile

        path: Qt.resolvedUrl("settings.json")
        blockLoading: true
    }

    Component.onCompleted: {
        const file = looks[configuration.layout];
        if (file !== undefined)
            loader.setSource(file, {
                overview: shell
            });
        else
            console.error("settings.json names no known layout");

        // An overview without a look would run and show nothing. The event loop
        // that ends the process has not started yet.
        if (!look)
            Qt.callLater(Qt.exit, 1);
    }

    GlobalShortcut { // qmllint disable unresolved-type
        appid: "nix-config"
        name: "overview"
        description: "Workspace overview"
        onPressed: shell.open ? shell.hide() : shell.show()
    }

    Timer {
        interval: 500
        repeat: true
        running: shell.open
        onTriggered: shell.capture(false)
    }

    Timer {
        id: changed

        interval: 30
        onTriggered: shell.refresh()
    }

    Connections {
        target: Hyprland
        enabled: shell.open

        function onRawEvent(event) {
            if (/^(openwindow|closewindow|movewindowv2|changefloatingmode|fullscreen)$/.test(event.name)) {
                shell.keep();
                changed.restart();
            }
        }

        // The workspace changed from outside. Enter would go back from there.
        function onFocusedWorkspaceChanged() {
            if (Hyprland.focusedWorkspace?.id !== shell.origin)
                shell.hide();
        }
    }

    Connections {
        id: afterClose

        property string act: ""

        target: Hyprland
        enabled: act !== ""

        function onRawEvent(event) {
            if (event.name === "closelayer" && event.data === shell.namespace) {
                Hyprland.dispatch(act);
                act = "";
            }
        }
    }

    PanelWindow {
        id: overlay

        visible: shell.open
        screen: Quickshell.screens.find(screen => screen.name === Hyprland.focusedMonitor?.name) ?? null
        color: "transparent"
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.namespace: shell.namespace
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.Exclusive

        anchors {
            top: true
            bottom: true
            left: true
            right: true
        }

        Rectangle {
            id: content

            anchors.fill: parent
            color: style.tint("surface", 0.62)
            focus: true
            Keys.onPressed: event => event.accepted = shell.press(event)

            MouseArea {
                anchors.fill: parent
                onClicked: shell.hide()
            }

            Loader {
                id: loader

                anchors.fill: parent
            }

            Repeater {
                model: ScriptModel {
                    values: shell.views
                }

                Workspace {
                    required property int modelData

                    overview: shell
                    workspace: modelData || shell.workspace
                    cell: shell.cellOf(modelData)
                    large: modelData === 0
                }
            }

            Repeater {
                model: ScriptModel {
                    values: shell.look ? shell.stack : []
                }

                Preview {
                    overview: shell
                    spot: shell.look.cells[workspace]?.previews[address] ?? null
                }
            }

            Repeater {
                model: ScriptModel {
                    values: shell.look?.panel ? shell.stack : []
                }

                Preview {
                    overview: shell
                    spot: shell.look.panel.previews[address] ?? null
                    large: true
                }
            }

            Repeater {
                model: ScriptModel {
                    values: shell.views
                }

                Marks {
                    required property int modelData

                    overview: shell
                    workspace: modelData || shell.workspace
                    cell: shell.cellOf(modelData)
                    large: modelData === 0
                }
            }

            Repeater {
                model: shell.look ? 1 : 0

                Bars {
                    anchors.fill: parent
                    overview: shell
                }
            }
        }
    }
}
