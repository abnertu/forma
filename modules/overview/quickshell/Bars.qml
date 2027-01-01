// The search text, the class and title of the picked window, and the keys. Each
// has a ground of its own, because the desktop behind them can have any color.
import QtQuick

Item {
    id: bars

    required property var overview

    readonly property var picked: overview.searched.find(item => item.address === overview.window)

    Row {
        x: bars.overview.look.middle - width / 2
        y: 30 * bars.overview.theme.scale
        spacing: 12 * bars.overview.theme.scale

        Bar {
            overview: bars.overview
            visible: bars.overview.query !== ""
            text: `${bars.overview.query}   ${bars.overview.found.length} ${bars.overview.found.length === 1 ? "window" : "windows"}`
            border.color: bars.overview.theme.colors.primary
        }

        Bar {
            overview: bars.overview
            visible: bars.picked !== undefined
            // A title can hold line breaks.
            text: bars.picked ? `${bars.picked.class.split(".").pop()} — ${bars.picked.title}`.replace(/\s+/g, " ") : ""
        }
    }

    Bar {
        overview: bars.overview
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 12 * bars.overview.theme.scale
        anchors.horizontalCenter: parent.horizontalCenter
        height: 30 * bars.overview.theme.scale
        text: bars.overview.look.hints
        label.width: label.implicitWidth
        label.color: bars.overview.theme.colors.on_surface_variant
        label.font.pixelSize: 13 * bars.overview.theme.scale
    }
}
