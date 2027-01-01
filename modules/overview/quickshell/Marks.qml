// What lies above the previews of one workspace: its number, a frame around the
// part that is on the screen, and the count of the columns at each side.
import QtQuick

Item {
    id: marks

    required property var overview
    required property int workspace
    required property var cell
    property bool large: false

    readonly property real unit: overview.theme.scale
    // A row of the list shows one screen, and the panel shows the run.
    readonly property bool counted: cell.marks !== undefined
    readonly property bool picked: overview.workspace === workspace

    Rectangle {
        visible: marks.counted && marks.cell.frame !== null
        x: marks.cell.frame?.x ?? 0
        y: marks.cell.frame?.y ?? 0
        width: marks.cell.frame?.width ?? 0
        height: marks.cell.frame?.height ?? 0
        radius: 6 * marks.overview.theme.radius * marks.unit
        color: "transparent"
        border.width: marks.overview.theme.strong(marks.large ? 3 : 2)
        border.color: marks.overview.theme.colors.primary
    }

    Bar {
        id: number

        overview: marks.overview
        visible: !marks.large
        x: marks.cell.rect.x + height * 0.35
        y: marks.cell.rect.y + height * 0.35
        width: Math.max(height, label.width + height / 2)
        height: marks.overview.look.chip * marks.unit
        text: marks.workspace
        label.font.pixelSize: height * 0.54
        label.font.weight: Font.DemiBold
        color: marks.picked ? marks.overview.theme.colors.primary : marks.overview.theme.tint("surface", 0.94)
        label.color: marks.picked ? marks.overview.theme.colors.on_primary : marks.overview.theme.colors.on_surface
    }

    Dot {
        overview: marks.overview
        visible: number.visible && marks.overview.isUrgent(marks.workspace)
        x: number.x + number.width + 6 * marks.unit
        y: number.y + (number.height - height) / 2
    }

    Repeater {
        model: !marks.counted ? [] : [
            {
                count: marks.cell.before,
                at: marks.cell.marks.before,
                text: "‹ %1"
            },
            {
                count: marks.cell.after,
                at: marks.cell.marks.after,
                text: "%1 ›"
            }
        ]

        Bar {
            required property var modelData

            overview: marks.overview
            visible: modelData.count > 0
            x: modelData.at.x - width / 2
            y: modelData.at.y - height / 2
            width: label.width + 14 * marks.unit
            height: (marks.large ? 32 : 24) * marks.unit
            text: modelData.text.arg(modelData.count)
            label.font.pixelSize: (marks.large ? 15 : 13) * marks.unit
            label.font.weight: Font.DemiBold
        }
    }
}
