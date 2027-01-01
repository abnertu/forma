// The ground of one workspace: a click goes there, the wheel moves its columns.
import QtQuick

Rectangle {
    id: ground

    required property var overview
    required property int workspace
    // Of Layout.js: a cell, or the panel of the list.
    required property var cell
    property bool large: false

    readonly property bool picked: !large && overview.workspace === workspace
    readonly property bool target: overview.dropTarget === workspace
    readonly property bool free: workspace === overview.freeId && overview.windowsOn(workspace).length === 0

    x: cell.rect.x
    y: cell.rect.y
    width: cell.rect.width
    height: cell.rect.height
    radius: overview.look.radius
    // Less than 0.75 is too little for the plus sign: a dark theme over a white
    // window then gives it a contrast under 4.5.
    color: overview.theme.tint("surface_variant", large ? 0.55 : free ? 0.75 : 0.9)
    border.width: picked || target ? overview.theme.strong(3) : overview.theme.border
    border.color: target ? overview.theme.colors.secondary : picked ? overview.theme.colors.primary : overview.theme.tint("outline", 0.55)

    Text {
        visible: ground.free && !ground.large
        anchors.centerIn: parent
        text: "+"
        color: ground.overview.theme.colors.on_surface_variant
        font.pixelSize: Math.min(parent.height * 0.4, 64 * ground.overview.theme.scale)
    }

    MouseArea {
        property real turned: 0

        anchors.fill: parent
        onClicked: ground.overview.go(ground.workspace)
        onWheel: wheel => {
            // A touchpad sends parts of a notch.
            turned += wheel.angleDelta.y;
            const steps = Math.trunc(turned / 120);
            turned -= steps * 120;
            if (steps !== 0)
                ground.overview.startRun(ground.workspace, ground.cell.first - steps);
        }
    }
}
