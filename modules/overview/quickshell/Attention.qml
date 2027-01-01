// The windows that ask for attention. Hyprland also marks a window that opens on
// another workspace, and after a login that is each window. That event comes just
// before `openwindow`, so the opening takes the mark back, and a later one stays.
// The linter does not find the module of Quickshell.
// qmllint disable import
import QtQuick
import Quickshell
import Quickshell.Hyprland

Scope {
    id: attention

    // The addresses as `hyprctl` writes them, each with the value true.
    property var calls: ({})

    function mark(address, on) {
        if ((calls[address] === true) === on)
            return;

        const next = Object.assign({}, calls);
        if (on)
            next[address] = true;
        else
            delete next[address];

        calls = next;
    }

    Connections {
        target: Hyprland

        function onRawEvent(event) {
            const address = `0x${event.data.split(",")[0]}`;
            if (event.name === "urgent")
                attention.mark(address, true);
            else if (/^(openwindow|activewindowv2|closewindow)$/.test(event.name))
                attention.mark(address, false);
        }
    }
}
