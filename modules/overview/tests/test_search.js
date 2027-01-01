// The order of Tab and the match of a search text.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const search = vm.createContext({});
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), search);

const focused = {
  address: "0x1",
  class: "firefox",
  title: "Tides",
  urgent: false,
  lastUse: 0,
  focused: true,
};
const previous = { address: "0x2", class: "code", title: "harbor.rs", urgent: false, lastUse: 1 };
const older = { address: "0x3", class: "Sheet", title: "Budget 2027", urgent: false, lastUse: 2 };
const windows = [older, focused, previous];
const calling = { ...older, urgent: true };

function walk(list, steps, direction = 1) {
  const ordered = search.order(list);
  let picked = "";
  for (let count = 0; count < steps; count++) picked = search.step(ordered, picked, direction);

  return picked;
}

function found(text) {
  return Array.from(search.find(windows, text), (window) => window.address);
}

assert.equal(walk(windows, 1), previous.address);
assert.equal(walk(windows, 2), older.address);
assert.equal(walk(windows, 3), focused.address);
assert.equal(walk(windows, 1, -1), older.address);
assert.equal(walk([focused], 1), focused.address);
assert.equal(walk([], 1), "");
// From an empty workspace, no window has the focus.
const left = { ...focused, focused: false };
assert.equal(walk([older, left, previous], 1), left.address);
assert.equal(walk([focused, previous, calling], 1), calling.address);

assert.deepEqual(found("bud"), [older.address]);
assert.deepEqual(found("e"), [focused.address, previous.address, older.address]);
assert.deepEqual(found("SHEET"), [older.address]);
assert.deepEqual(found("harbour"), []);
