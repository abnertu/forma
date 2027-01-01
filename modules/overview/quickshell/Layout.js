// The geometry of both layouts. Pure, so QML and the node tests share it.
// A rectangle has `x`, `y`, `width` and `height`. A cell shows one workspace.

// The screens of a scrolling workspace that one cell shows at most.
var SPAN = 2;

// The space around a run of columns, in pixels of the workspace.
var RUN_MARGIN = 6;

function right(rect) {
  return rect.x + rect.width;
}

function bottom(rect) {
  return rect.y + rect.height;
}

function isInside(rect, box) {
  return (
    rect.x >= box.x && rect.y >= box.y && right(rect) <= right(box) && bottom(rect) <= bottom(box)
  );
}

// The part of a monitor without its bars, in the coordinates of the windows.
function usableBox(monitor) {
  const turned = monitor.transform % 2 === 1;
  const width = (turned ? monitor.height : monitor.width) / monitor.scale;
  const height = (turned ? monitor.width : monitor.height) / monitor.scale;
  const [left, top, rightBar, bottomBar] = monitor.reserved;

  return {
    x: monitor.x + left,
    y: monitor.y + top,
    width: width - left - rightBar,
    height: height - top - bottomBar,
  };
}

// The windows and workspaces that the overview shows, from the objects of
// `hyprctl -j clients`, `workspaces` and `monitors`. The lowest window is first.
// `managed` holds the addresses with a foreign toplevel. Hyprland gives none to
// an override-redirect X11 window, such as a menu or a resize edge of a
// RemoteApp window, and lists it as a floating XWayland client.
function scene(clients, workspaces, monitors, managed) {
  // Quickshell knows a new monitor before it has its data.
  const known = monitors.filter((monitor) => monitor.reserved);
  const boxes = {};
  for (const monitor of known) boxes[monitor.id] = usableBox(monitor);

  const focused = known.find((monitor) => monitor.focused) ?? known[0];
  const box = focused ? boxes[focused.id] : { x: 0, y: 0, width: 1920, height: 1080 };
  const windows = clients
    .filter(
      (client) =>
        client.mapped &&
        !client.hidden &&
        (!client.xwayland || !client.floating || managed.includes(client.address)) &&
        client.workspace?.id > 0 &&
        client.size?.[0] > 1 &&
        client.size[1] > 1,
    )
    .sort(
      (a, b) =>
        Number(a.pinned) - Number(b.pinned) ||
        Number(a.floating) - Number(b.floating) ||
        b.focusHistoryID - a.focusHistoryID,
    )
    .map((client) => ({
      address: client.address,
      workspace: client.workspace.id,
      floating: client.floating,
      x: client.at[0],
      y: client.at[1],
      width: client.size[0],
      height: client.size[1],
    }));
  const spaces = {};
  for (const workspace of workspaces) {
    if (workspace.id > 0)
      spaces[workspace.id] = {
        box: boxes[workspace.monitorID] ?? box,
        scrolling: workspace.tiledLayout === "scrolling",
      };
  }

  const used = Object.keys(spaces).map(Number);
  for (const window of windows) used.push(window.workspace);

  const ids = Array.from(new Set(used)).sort((a, b) => a - b);
  ids.push((ids[ids.length - 1] ?? 0) + 1);

  return { windows, spaces, box, ids };
}

// The smallest box around the rectangles, `start` included.
function bounds(start, rects) {
  const x = Math.min(start.x, ...rects.map((rect) => rect.x));
  const y = Math.min(start.y, ...rects.map((rect) => rect.y));

  return {
    x,
    y,
    width: Math.max(right(start), ...rects.map(right)) - x,
    height: Math.max(bottom(start), ...rects.map(bottom)) - y,
  };
}

// The tiled windows with the same left edge, from left to right, and each
// column from top to bottom.
function columns(windows) {
  const found = [];
  const tiled = windows.filter((window) => !window.floating);
  for (const window of tiled.sort((a, b) => a.x - b.x)) {
    const last = found[found.length - 1];
    if (last && Math.abs(last.x - window.x) < 2) {
      last.windows.push(window);
      last.width = Math.max(last.width, window.width);
    } else found.push({ x: window.x, width: window.width, windows: [window] });
  }

  for (const column of found) column.windows.sort((a, b) => a.y - b.y);

  return found;
}

// The last column of a run that starts at `first` and is at most `limit` wide.
function runEnd(tape, first, limit) {
  let last = first;
  while (last + 1 < tape.length && right(tape[last + 1]) - tape[first].x <= limit) last++;

  return last;
}

// A run of whole columns. Without a start, it lies around the screen. A run
// never ends early: it starts further left when it holds the last column.
function run(tape, box, limit, start) {
  let latest = 0;
  while (runEnd(tape, latest, limit) < tape.length - 1) latest++;

  if (start !== undefined) {
    const first = Math.max(0, Math.min(latest, start));

    return { first, last: runEnd(tape, first, limit) };
  }

  const middle = box.x + box.width / 2;
  let best = null;
  for (let first = 0; first <= latest; first++) {
    const last = runEnd(tape, first, limit);
    const distance = Math.abs((tape[first].x + right(tape[last])) / 2 - middle);
    if (!best || distance < best.distance) best = { first, last, distance };
  }

  return { first: best.first, last: best.last };
}

// The start of the nearest run that holds the column `index`.
function startFor(cell, index) {
  if (index >= cell.first && index <= cell.last) return cell.first;
  if (index < cell.first) return index;

  let start = cell.first;
  while (runEnd(cell.tape, start, cell.limit) < index) start++;

  return start;
}

// A rectangle of the workspace in a cell that shows `area`, in the middle.
function place(rect, area, cell) {
  const scale = Math.min(cell.width / area.width, cell.height / area.height);

  return {
    x: cell.x + (cell.width - area.width * scale) / 2 + (rect.x - area.x) * scale,
    y: cell.y + (cell.height - area.height * scale) / 2 + (rect.y - area.y) * scale,
    width: rect.width * scale,
    height: rect.height * scale,
  };
}

// The part of the screen that a cell shows, or null. The screen always holds a
// few pixels of the next column, and a frame around them would say nothing.
function frameOf(screen, cell) {
  const x = Math.max(screen.x, cell.x);
  const width = Math.min(right(screen), right(cell)) - x;

  return width > screen.width / 10 ? { x, y: screen.y, width, height: screen.height } : null;
}

// A floating window beside a run of columns: inside the area, or not shown.
function keepInside(window, area) {
  const middle = window.x + window.width / 2;
  if (middle < area.x || middle > right(area)) return null;

  const width = Math.min(window.width, area.width);
  const height = Math.min(window.height, area.height);

  return {
    x: Math.max(area.x, Math.min(window.x, right(area) - width)),
    y: Math.max(area.y, Math.min(window.y, bottom(area) - height)),
    width,
    height,
  };
}

// The content of one cell, whose border and round corners take `inset`:
// - `previews`: the rectangle of each shown window by its address.
// - `columns`: the addresses of each column, and `onScreen`, the first column
//   that is on the screen now.
// - `first` and `last`: the shown run. `before` and `after` count the rest.
// - `frame`: the part that is on the screen now, or null when all is.
function fill(rect, inset, space, windows, span, start) {
  const { box } = space;
  const tape = columns(windows);
  const limit = box.width * span;
  const inner = {
    x: rect.x + inset,
    y: rect.y + inset,
    width: rect.width - 2 * inset,
    height: rect.height - 2 * inset,
  };
  const cell = {
    rect,
    tape,
    limit,
    columns: tape.map((column) => column.windows.map((window) => window.address)),
    first: 0,
    last: tape.length - 1,
    previews: {},
  };
  const fully = tape.findIndex((column) => column.x >= box.x && right(column) <= right(box));
  const partly = tape.findIndex((column) => right(column) > box.x && column.x < right(box));
  cell.onScreen = Math.max(0, fully >= 0 ? fully : partly);

  const tiled = bounds(
    box,
    windows.filter((window) => !window.floating),
  );
  const runs = space.scrolling && tiled.width > limit + 1;
  let area = bounds(box, windows);
  if (runs) {
    Object.assign(cell, run(tape, box, limit, start));
    const left = tape[cell.first].x - RUN_MARGIN;
    area = {
      x: left,
      y: box.y,
      width: right(tape[cell.last]) + RUN_MARGIN - left,
      height: box.height,
    };
  }

  const shown = tape.slice(cell.first, cell.last + 1).map((column) => column.windows);
  for (const window of windows.filter((item) => item.floating).concat(...shown)) {
    const rect = runs && window.floating ? keepInside(window, area) : window;
    if (rect) cell.previews[window.address] = place(rect, area, inner);
  }

  cell.before = cell.first;
  cell.after = tape.length - 1 - cell.last;
  cell.frame = area.width > box.width + 1 ? frameOf(place(box, area, inner), inner) : null;

  return cell;
}

// The cells of all workspaces. `rects` holds one rectangle for each id.
function fillAll(scene, ids, rects, inset, span, starts) {
  const cells = {};
  ids.forEach((id, index) => {
    cells[id] = fill(
      rects[index],
      inset,
      scene.spaces[id] ?? { box: scene.box, scrolling: false },
      scene.windows.filter((window) => window.workspace === id),
      span,
      starts[id],
    );
  });

  return cells;
}

// The middle of the two counters of a cell.
function counters(rect, scale, y) {
  return {
    before: { x: rect.x + 26 * scale, y },
    after: { x: right(rect) - 26 * scale, y },
  };
}

// The grid with the largest cells of the shape of the screen.
function grid(screen, scene, ids, starts, scale, inset) {
  const gap = 22 * scale;
  const area = {
    x: 72 * scale,
    y: 84 * scale,
    width: screen.width - 144 * scale,
    height: screen.height - 160 * scale,
  };
  const aspect = scene.box.width / scene.box.height;
  let best = null;
  for (let across = 1; across <= ids.length; across++) {
    const down = Math.ceil(ids.length / across);
    const width = Math.min(
      (area.width - (across - 1) * gap) / across,
      ((area.height - (down - 1) * gap) / down) * aspect,
    );
    if (!best || width > best.width) best = { across, down, width };
  }

  const { across, down, width } = best;
  const height = width / aspect;
  const left = area.x + (area.width - across * width - (across - 1) * gap) / 2;
  const top = area.y + (area.height - down * height - (down - 1) * gap) / 2;
  const rects = ids.map((_, index) => ({
    x: left + (index % across) * (width + gap),
    y: top + Math.floor(index / across) * (height + gap),
    width,
    height,
  }));

  const cells = fillAll(scene, ids, rects, inset, SPAN, starts);
  for (const cell of Object.values(cells))
    cell.marks = counters(cell.rect, scale, cell.rect.y + cell.rect.height / 2);

  return { across, cells };
}

// The workspaces one above the other, and the picked one large in the panel.
// A row shows one screen; the panel shows the run of columns.
function list(screen, scene, ids, starts, picked, scale, inset) {
  const rail = {
    x: 20 * scale,
    y: 16 * scale,
    width: 268 * scale,
    height: screen.height - 32 * scale,
  };
  const gap = 12 * scale;
  const aspect = scene.box.width / scene.box.height;
  const height = Math.min(
    (rail.width - 32 * scale) / aspect,
    (rail.height - 24 * scale - (ids.length - 1) * gap) / ids.length,
  );
  const width = height * aspect;
  const top = rail.y + (rail.height - ids.length * height - (ids.length - 1) * gap) / 2;
  const rects = ids.map((_, index) => ({
    x: rail.x + (rail.width - width) / 2,
    y: top + index * (height + gap),
    width,
    height,
  }));
  const left = right(rail) + 32 * scale;
  const above = 110 * scale;
  const wide = screen.width - left - 52 * scale;
  const rect = {
    x: left,
    y: above,
    width: wide,
    height: Math.min(wide / aspect, screen.height - above - 64 * scale),
  };
  const panel = fillAll(scene, [picked], [rect], inset, SPAN, starts)[picked];
  panel.marks = counters(rect, scale, bottom(rect) - 24 * scale);

  return { rail, cells: fillAll(scene, ids, rects, inset, 1, {}), panel };
}
