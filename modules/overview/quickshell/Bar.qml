// A line of text on a ground of its own.
import QtQuick

Rectangle {
    id: bar

    required property var overview
    property alias label: line
    property alias text: line.text

    width: line.width + 40 * overview.theme.scale
    height: 40 * overview.theme.scale
    radius: height / 2
    color: overview.theme.tint("surface", 0.94)
    border.width: overview.theme.border
    border.color: overview.theme.tint("outline", 0.7)

    Text {
        id: line

        anchors.centerIn: parent
        width: Math.min(implicitWidth, bar.overview.screen.width * 0.4)
        elide: Text.ElideRight
        // A title can hold markup.
        textFormat: Text.PlainText
        color: bar.overview.theme.colors.on_surface
        font.pixelSize: 16 * bar.overview.theme.scale
    }
}
