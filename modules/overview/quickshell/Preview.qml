// One window: its picture, or a card while Hyprland has given none.
import QtQuick
import Quickshell
import Quickshell.Wayland
import Quickshell.Widgets

Item {
    id: preview

    required property var overview
    // The HyprlandToplevel.
    required property var modelData
    // The rectangle of Layout.js, or null while the window is not shown.
    required property var spot
    property bool large: false

    readonly property var ipc: modelData.lastIpcObject
    readonly property string address: ipc.address ?? ""
    readonly property int workspace: ipc.workspace?.id ?? 0
    // The last part says the most: org.gnome.Nautilus, winboat.remoteapp.Excel.
    readonly property string shortName: (ipc.class ?? "").split(".").pop() || "?"
    readonly property string icon: Quickshell.iconPath(DesktopEntries.heuristicLookup(ipc.class ?? "")?.icon ?? ipc.class ?? "", true)
    readonly property bool picked: overview.window === address
    readonly property real badge: (large ? 30 : Math.max(18, Math.min(26, Math.min(width, height) * 0.3))) * overview.theme.scale

    visible: spot !== null
    opacity: overview.query === "" || overview.found.some(item => item.address === address) ? 1 : 0.22
    x: spot?.x ?? 0
    y: spot?.y ?? 0
    width: spot?.width ?? 0
    height: spot?.height ?? 0
    z: pointer.drag.active ? 1 : 0

    // A failed capture ends the recording of Quickshell for good, and a view
    // without a picture can have such a recording. So it gets a new one, which
    // asks for one picture by itself. The next try comes with the next capture,
    // because a window that is off the screen never answers.
    function capture() {
        if (!overview.open || !visible)
            return;

        if (picture.hasContent) {
            picture.captureFrame();
        } else {
            picture.recording = false;
            picture.recording = true;
        }
    }

    onVisibleChanged: capture()

    Timer {
        // The row of the picked workspace gets no picture from the timer of the
        // overview. A window on a hidden workspace draws late after a new size.
        id: resized

        interval: 250
        onTriggered: preview.capture()
    }

    Connections {
        target: preview.overview

        function onCapture(all) {
            // The panel shows the same windows as the row of the picked
            // workspace, so the timer refreshes one of the two views.
            if (all || !picture.recording || preview.large || !preview.overview.look.panel || preview.workspace !== preview.overview.workspace)
                preview.capture();
        }
    }

    Item {
        id: card

        width: preview.width
        height: preview.height
        scale: pointer.drag.active ? 0.92 : 1

        ClippingRectangle {
            anchors.fill: parent
            radius: (preview.large ? 10 : 5) * preview.overview.theme.radius * preview.overview.theme.scale
            color: preview.overview.theme.colors.surface
            border.width: preview.picked ? preview.overview.theme.strong(2) : preview.overview.theme.border
            border.color: preview.picked ? preview.overview.theme.colors.primary : preview.overview.theme.tint("outline", 0.7)

            ScreencopyView {
                id: picture

                property bool recording: true
                // The size of the window, not of the preview.
                readonly property string size: String(preview.ipc.size)

                anchors.fill: parent
                captureSource: recording ? preview.modelData.wayland : null
                // The signal stopped() does not come for a failed capture.
                onHasContentChanged: recording = hasContent
                onSizeChanged: resized.restart()
            }
        }

        Image {
            visible: !picture.hasContent && preview.icon !== ""
            anchors.centerIn: parent
            width: Math.min(parent.width, parent.height) * 0.45
            height: width
            source: preview.icon
            sourceSize: Qt.size(128, 128)
        }

        Text {
            visible: !picture.hasContent && preview.icon === ""
            anchors.centerIn: parent
            width: parent.width - 12
            horizontalAlignment: Text.AlignHCenter
            elide: Text.ElideRight
            maximumLineCount: 1
            textFormat: Text.PlainText
            text: preview.shortName
            color: preview.overview.theme.colors.on_surface_variant
            font.pixelSize: Math.max(11, Math.min(parent.width, parent.height) * 0.16)
            font.weight: Font.DemiBold
        }

        Rectangle {
            visible: picture.hasContent
            x: preview.large ? 10 : 4
            y: parent.height - height - x
            width: preview.badge
            height: width
            radius: width / 2
            color: preview.overview.theme.colors.surface
            border.width: 1
            border.color: preview.overview.theme.tint("outline", 0.8)

            Image {
                visible: preview.icon !== ""
                anchors.centerIn: parent
                width: parent.width * 0.72
                height: width
                source: preview.icon
                sourceSize: Qt.size(64, 64)
            }

            Text {
                visible: preview.icon === ""
                anchors.centerIn: parent
                textFormat: Text.PlainText
                text: preview.shortName.charAt(0).toUpperCase()
                color: preview.overview.theme.colors.on_surface
                font.pixelSize: parent.height * 0.5
                font.weight: Font.DemiBold
            }
        }

        Dot {
            overview: preview.overview
            visible: preview.overview.attention.calls[preview.address] === true
            x: parent.width - width - 4
            y: 4
        }
    }

    MouseArea {
        id: pointer

        anchors.fill: parent
        acceptedButtons: Qt.LeftButton | Qt.MiddleButton
        drag.target: pressedButtons & Qt.LeftButton ? card : null
        drag.threshold: 8

        property bool aims: false

        function endDrag() {
            if (aims)
                preview.overview.dropTarget = 0;

            aims = false;
            card.x = 0;
            card.y = 0;
        }

        // The pointer names the workspace, not the middle of the preview.
        onPositionChanged: event => {
            if (!drag.active)
                return;

            aims = true;
            preview.overview.dropTarget = preview.overview.workspaceAt(mapToItem(null, event.x, event.y));
        }
        onReleased: {
            const target = aims ? preview.overview.dropTarget : 0;
            endDrag();
            preview.overview.move(preview.address, target);
        }
        onCanceled: endDrag()
        // The window can close during its drag.
        Component.onDestruction: endDrag()
        onClicked: event => {
            if (event.button === Qt.MiddleButton)
                preview.overview.close(preview.address);
            else
                preview.overview.goTo(preview.address);
        }
    }
}
