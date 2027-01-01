// A move of a RemoteApp window takes its own frame windows along.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const moves = vm.createContext({});
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), moves);

function client(address, title, at, size, more = {}) {
  return {
    address,
    title,
    at,
    size,
    class: "winboat.remoteapp.Example",
    pid: 4242,
    mapped: true,
    hidden: false,
    xwayland: true,
    floating: true,
    workspace: { id: 5 },
    ...more,
  };
}

function moved(address, clients) {
  return Array.from(moves.withFrame(address, clients)).sort();
}

function addresses(clients) {
  return clients.map((item) => item.address).sort();
}

// Recorded from WinBoat on a monitor of 1920 x 1080: the minimum size widens
// the edges, and the right ones moved back onto the monitor.
const recorded = [
  client("0x10", "Example", [1244, 84], [620, 750]),
  client("0x11", "", [1233, 834], [136, 39]),
  client("0x12", "", [1784, 834], [136, 39]),
  client("0x13", "", [1784, 73], [136, 39]),
  client("0x14", "", [1233, 73], [136, 39]),
  client("0x15", "", [1233, 84], [136, 750]),
  client("0x16", "", [1244, 834], [620, 39]),
  client("0x17", "", [1784, 84], [136, 750]),
  client("0x18", "", [1244, 73], [620, 39]),
];

// A second window of the same process, one title bar below the first one.
const second = [
  client("0x20", "Other", [1244, 110], [620, 750]),
  client("0x21", "", [1233, 860], [136, 39]),
  client("0x22", "", [1784, 860], [136, 39]),
  client("0x23", "", [1784, 99], [136, 39]),
  client("0x24", "", [1233, 99], [136, 39]),
  client("0x25", "", [1233, 110], [136, 750]),
  client("0x26", "", [1244, 860], [620, 39]),
  client("0x27", "", [1784, 110], [136, 750]),
  client("0x28", "", [1244, 99], [620, 39]),
];

assert.deepEqual(moved("0x10", recorded), addresses(recorded));

for (const clients of [[...recorded, ...second], [...second, ...recorded].reverse()]) {
  assert.deepEqual(moved("0x10", clients), addresses(recorded));
  assert.deepEqual(moved("0x20", clients), addresses(second));
}

// An earlier move left a part of the frame on another workspace.
const split = recorded.map((item, index) => (index > 1 ? { ...item, workspace: { id: 4 } } : item));
assert.deepEqual(moved("0x10", split), addresses(recorded));

const others = [
  client("0x30", "", [1300, 200], [160, 240]), // a menu of the window
  client("0x31", "", [1244, 73], [620, 39], { pid: 4243 }),
  client("0x32", "", [0, 0], [0, 0], { hidden: true }),
  client("0x33", "", [1244, 73], [620, 39], { class: "firefox" }),
];
assert.deepEqual(moved("0x10", [...recorded, ...others]), addresses(recorded));
assert.deepEqual(moved("0x33", [...recorded, ...others]), ["0x33"]);
