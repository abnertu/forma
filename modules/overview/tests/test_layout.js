// The place of each window in a cell, and the run of columns that it shows.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const layout = vm.createContext({});
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), layout);

const screen = { width: 1920, height: 1080 };
const monitor = { id: 0, x: 0, y: 0, width: 1920, height: 1080, scale: 1, transform: 0 };
const monitors = [
  { ...monitor, reserved: [0, 40, 0, 0], focused: true },
  {
    ...monitor,
    id: 1,
    x: 1920,
    width: 2160,
    height: 3840,
    scale: 2,
    transform: 1,
    reserved: [0, 0, 0, 0],
  },
];

function workspace(id, more = {}) {
  return { id, monitorID: 0, tiledLayout: "scrolling", ...more };
}

function client(address, id, at, size, more = {}) {
  return {
    address,
    workspace: { id },
    at,
    size,
    mapped: true,
    hidden: false,
    floating: false,
    pinned: false,
    focusHistoryID: 1,
    ...more,
  };
}

// Columns of half a screen: the first lies at `x`, and `c2` holds two windows.
function tape(id, count, x) {
  const clients = [];
  for (let index = 0; index < count; index++) {
    const left = x + index * 948;
    if (index === 2) {
      clients.push(client("c2-low", id, [left, 560], [934, 500]));
      clients.push(client("c2", id, [left, 50], [934, 500]));
    } else clients.push(client(`c${index}`, id, [left, 50], [934, 1010]));
  }

  return clients;
}

function cellOf(clients, workspaces, id, starts = {}) {
  const scene = layout.scene(clients, workspaces, monitors, []);

  return layout.grid(screen, scene, scene.ids, starts, 1, 0).cells[id];
}

function shown(cell) {
  return Object.keys(cell.previews).sort();
}

function assertInside(inner, outer) {
  assert.ok(inner.x >= outer.x - 0.01 && inner.y >= outer.y - 0.01, JSON.stringify([inner, outer]));
  assert.ok(inner.x + inner.width <= outer.x + outer.width + 0.01, JSON.stringify([inner, outer]));
  assert.ok(
    inner.y + inner.height <= outer.y + outer.height + 0.01,
    JSON.stringify([inner, outer]),
  );
}

// Eight columns, the third and the fourth on the screen.
const eight = tape(4, 8, 19 - 2 * 948);
const around = cellOf(eight, [workspace(4)], 4);
assert.deepEqual(Array.from(around.columns[2]), ["c2", "c2-low"]);
assert.equal(around.onScreen, 2);
assert.deepEqual(shown(around), ["c1", "c2", "c2-low", "c3", "c4"]);
assert.deepEqual([around.before, around.after], [1, 3]);
for (const rect of Object.values(around.previews)) assertInside(rect, around.rect);

// The frame lies around the two columns on the screen, and no other.
assertInside(around.previews.c2, around.frame);
assertInside(around.previews.c3, around.frame);
assert.ok(around.previews.c1.x < around.frame.x);

// A start gives the run its first column, and the last run stays full.
assert.deepEqual(shown(cellOf(eight, [workspace(4)], 4, { 4: 0 })), [
  "c0",
  "c1",
  "c2",
  "c2-low",
  "c3",
]);
const end = cellOf(eight, [workspace(4)], 4, { 4: 7 });
assert.deepEqual([shown(end), end.before, end.after], [["c4", "c5", "c6", "c7"], 4, 0]);
assert.equal(end.frame, null);
assert.equal(layout.startFor(around, 7), 4);
assert.equal(layout.startFor(around, 3), 1);
assert.equal(layout.startFor(around, 0), 0);

// A window without a place in a run of columns stays inside the cell.
const beside = client("beside", 4, [-1000, 100], [400, 300], { floating: true });
assertInside(cellOf([...eight, beside], [workspace(4)], 4).previews.beside, around.rect);

// Another layout shows each window, also one that is off the screen.
const far = client("far", 2, [-2500, 100], [800, 600], { floating: true });
const tiled = client("tiled", 2, [19, 50], [1882, 1010]);
const other = cellOf([tiled, far], [workspace(2, { tiledLayout: "dwindle" })], 2);
assert.deepEqual(shown(other), ["far", "tiled"]);
assertInside(other.previews.far, other.rect);
assert.ok(other.previews.far.x + other.previews.far.width <= other.previews.tiled.x);

// A turned and scaled second monitor: its box is 1920 x 1080 at x 1920.
const second = cellOf(
  [client("second", 3, [1940, 20], [1880, 1040])],
  [workspace(1), workspace(3, { monitorID: 1 })],
  3,
);
assertInside(second.previews.second, second.rect);
assert.ok(second.previews.second.width > second.rect.width * 0.9);

// Used and persistent workspaces show, then one free one; special ones do not.
const scene = layout.scene(
  [client("a", 7, [0, 40], [900, 900]), client("b", -98, [0, 40], [900, 900])],
  [workspace(1), workspace(7), workspace(-98)],
  monitors,
  [],
);
assert.deepEqual(Array.from(scene.ids), [1, 7, 8]);

// The resize edge of a RemoteApp window has no foreign toplevel, its window has one.
const x11 = { xwayland: true, floating: true };
const remote = layout.scene(
  [
    client("edge", 5, [1233, 84], [136, 750], x11),
    client("app", 5, [1244, 84], [620, 750], x11),
    client("tiled", 5, [19, 50], [900, 900], { xwayland: true }),
    client("native", 5, [19, 50], [900, 900], { floating: true }),
  ],
  [workspace(5)],
  monitors,
  ["app"],
);
assert.deepEqual(Array.from(remote.windows, (window) => window.address).sort(), [
  "app",
  "native",
  "tiled",
]);

// The panel of the list shows the run, and a row shows one screen.
const wide = layout.scene(eight, [workspace(4)], monitors, []);
const look = layout.list(screen, wide, wide.ids, { 4: 0 }, 4, 1, 0);
assert.deepEqual(shown(look.panel), ["c0", "c1", "c2", "c2-low", "c3"]);
assert.deepEqual(shown(look.cells[4]), ["c2", "c2-low", "c3"]);
