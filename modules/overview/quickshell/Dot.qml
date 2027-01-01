// The mark of a window that asks for attention.
import QtQuick

Rectangle {
    required property var overview

    width: 12 * overview.theme.scale
    height: width
    radius: width / 2
    color: overview.theme.colors.error
    border.width: 2
    border.color: overview.theme.colors.surface
}
