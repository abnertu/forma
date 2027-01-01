// The grid: each workspace is a cell, and the arrows pick the neighbor.
import QtQuick
import "Layout.js" as Layout

Item {
    id: look

    required property var overview

    readonly property var placed: Layout.grid(overview.screen, overview.scene, overview.ids, overview.starts, overview.theme.scale, overview.theme.inset(radius))
    readonly property var cells: placed.cells
    readonly property var panel: null
    // The cell with the run of columns of the picked workspace.
    readonly property var view: cells[overview.workspace]
    readonly property real radius: 16 * overview.theme.radius * overview.theme.scale
    readonly property real chip: 28

    // The middle of the caption.
    readonly property real middle: overview.screen.width / 2
    readonly property string hints: "Arrows  workspace     Alt+Left Right  column     Tab  last window     Shift+Arrows  move     Enter  go     Type  search     Esc  close"

    readonly property var steps: ({
            [Qt.Key_Left]: -1,
            [Qt.Key_Right]: 1,
            [Qt.Key_Up]: -placed.across,
            [Qt.Key_Down]: placed.across
        })

    function press(event) {
        const step = steps[event.key];
        if (step === undefined)
            return false;

        if (event.modifiers & Qt.AltModifier) {
            if (Math.abs(step) === 1)
                pickColumn(step);
        } else
            overview.stepWorkspace(step, event.modifiers & Qt.ShiftModifier);

        return true;
    }

    function pickColumn(direction) {
        // A window below the top one stands for its column.
        const column = view.columns.find(item => item.includes(overview.window));
        const tops = view.columns.map(item => item === column ? overview.window : item[0]);
        overview.step(tops, view.onScreen, direction);
    }
}
