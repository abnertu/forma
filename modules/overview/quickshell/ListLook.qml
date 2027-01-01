// The list: the workspaces stand one above the other, and the picked one is
// large beside them. Up and Down pick a workspace, Left and Right a window.
import QtQuick
import "Layout.js" as Layout

Item {
    id: look

    required property var overview

    readonly property var placed: Layout.list(overview.screen, overview.scene, overview.ids, overview.starts, overview.workspace, overview.theme.scale, overview.theme.inset(radius))
    readonly property var cells: placed.cells
    readonly property var panel: placed.panel
    readonly property var view: panel
    readonly property real radius: 10 * overview.theme.radius * overview.theme.scale
    readonly property real chip: 22

    readonly property real middle: panel.rect.x + panel.rect.width / 2
    readonly property string hints: "Up Down  workspace     Left Right  window     Tab  last window     Shift+Up Down  move     Enter  go     Type  search     Esc  close"

    readonly property var windows: overview.windowsOn(overview.workspace)

    function press(event) {
        if (event.modifiers & Qt.AltModifier)
            return false;

        if (event.key === Qt.Key_Left)
            pickNext(-1);
        else if (event.key === Qt.Key_Right)
            pickNext(1);
        else if (event.key === Qt.Key_Up)
            overview.stepWorkspace(-1, event.modifiers & Qt.ShiftModifier);
        else if (event.key === Qt.Key_Down)
            overview.stepWorkspace(1, event.modifiers & Qt.ShiftModifier);
        else
            return false;

        return true;
    }

    // Through each column from top to bottom, then the floating windows.
    function pickNext(direction) {
        const floating = windows.filter(item => item.floating).sort((a, b) => a.x - b.x || a.y - b.y).map(item => item.address);
        const order = [].concat(...view.columns, floating);
        const first = view.columns.length > 0 ? order.indexOf(view.columns[view.onScreen][0]) : 0;
        overview.step(order, first, direction);
    }

    Rectangle {
        x: look.placed.rail.x
        y: look.placed.rail.y
        width: look.placed.rail.width
        height: look.placed.rail.height
        radius: 24 * look.overview.theme.radius * look.overview.theme.scale
        color: look.overview.theme.tint("surface", 0.72)
        border.width: look.overview.theme.border
        border.color: look.overview.theme.tint("outline", 0.55)
    }

    Bar {
        overview: look.overview
        x: look.panel.rect.x
        y: 30 * look.overview.theme.scale
        text: `Workspace ${look.overview.workspace}`
        label.font.pixelSize: 20 * look.overview.theme.scale
        label.font.weight: Font.DemiBold
    }

    Bar {
        overview: look.overview
        x: look.panel.rect.x + look.panel.rect.width - width
        y: 30 * look.overview.theme.scale
        text: look.windows.length === 1 ? "1 window" : `${look.windows.length} windows`
        label.color: look.overview.theme.colors.on_surface_variant
    }
}
