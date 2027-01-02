// The request to run one tool, with all of its arguments.
import QtQuick
import "Reply.js" as Reply

Rectangle {
    id: approval

    required property var theme
    required property var request
    // The time now, in milliseconds.
    required property real now

    readonly property int seconds: request ? Math.max(0, Math.ceil((request.deadline - now) / 1000)) : 0

    // `kind` is "allow_once" or "reject_once".
    signal decided(string kind)

    visible: request !== null
    implicitHeight: column.height + 24
    radius: 10 * theme.radius
    color: theme.tint("error", 0.12)
    border.width: theme.strong(1)
    border.color: theme.colors.error

    Column {
        id: column

        x: 12
        y: 12
        width: parent.width - 24
        spacing: 10

        Text {
            width: parent.width
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            font.pixelSize: 15
            font.bold: true
            color: approval.theme.colors.on_surface
            text: approval.request ? `Run ${Reply.visible(approval.request.title)}?` : ""
        }

        Flickable {
            id: details

            width: parent.width
            height: Math.min(180, input.height)
            contentHeight: input.height
            clip: true
            boundsBehavior: Flickable.StopAtBounds

            TextEdit {
                id: input

                width: details.width - 10
                readOnly: true
                selectByMouse: true
                textFormat: TextEdit.PlainText
                wrapMode: TextEdit.WrapAnywhere
                font.family: "monospace"
                font.pixelSize: 13
                color: approval.theme.colors.on_surface
                text: approval.request ? Reply.visible(JSON.stringify(approval.request.input, null, 2)) : ""
            }
        }

        ScrollMark {
            parent: details
            theme: approval.theme
            view: details
        }

        Row {
            spacing: 10

            ActionButton {
                theme: approval.theme
                text: "Allow once"
                onPressed: approval.decided("allow_once")
            }

            ActionButton {
                theme: approval.theme
                tone: "error"
                text: "Reject"
                onPressed: approval.decided("reject_once")
            }

            Text {
                anchors.verticalCenter: parent.verticalCenter
                visible: approval.request !== null && approval.request.deadline > 0
                textFormat: Text.PlainText
                font.pixelSize: 12
                color: approval.theme.colors.on_surface_variant
                text: `${Math.floor(approval.seconds / 60)}:${String(approval.seconds % 60).padStart(2, "0")} left`
            }
        }
    }
}
