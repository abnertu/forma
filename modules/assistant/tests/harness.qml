// Asks each question of the environment in the real panel, in place of shell.qml:
// a layer surface needs a compositor. Then it prints the messages.
import QtQuick
import Quickshell

ShellRoot {
    id: shell

    property var questions: JSON.parse(Quickshell.env("QUESTIONS"))

    function next() {
        if (conversation.busy)
            return;

        if (questions.length > 0) {
            panel.draft = questions.shift();
            panel.send();

            return;
        }

        const messages = [];
        for (let index = 0; index < conversation.messages.count; index++) {
            const entry = conversation.messages.get(index);
            messages.push([entry.kind, entry.text, entry.state]);
        }

        console.log(`RESULT ${JSON.stringify({
            messages,
            draft: panel.draft,
            height: panel.view.contentHeight
        })}`);
        Qt.quit();
    }

    Theme {
        id: style

        noctalia: "noctalia"
    }

    Conversation {
        id: conversation

        path: Quickshell.env("SOCKET")
        onApprovalChanged: {
            if (approval !== null)
                Qt.callLater(() => answer(approval.input.task === "Report" ? "allow_once" : "reject_once"));
        }
    }

    Window {
        visible: true
        width: 760
        height: 720

        Panel {
            id: panel

            anchors.fill: parent
            theme: style
            conversation: conversation
        }
    }

    Timer {
        interval: 50
        repeat: true
        running: true
        onTriggered: shell.next()
    }
}
