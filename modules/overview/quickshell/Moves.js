// Which windows one move takes along. Pure, so QML and the node tests share it.

// FreeRDP surrounds each RemoteApp window with eight untitled XWayland windows,
// its resize edges and corners. Each lies in one slot of the frame. The
// compositor gives a frame window a minimum size (136 x 39 pixels instead of 11)
// and then moves it back onto the monitor, so only the covered border of the
// window tells the slot, never the size.

// XWayland and the compositor can round the same boundary differently.
var ROUNDING = 2;

function isRemoteApp(client) {
  return (
    client.xwayland &&
    client.floating &&
    client.mapped &&
    !client.hidden &&
    client.pid > 0 &&
    /^winboat\.remoteapp\./i.test(client.class)
  );
}

// How far a frame window lies from its slot along one axis, by slot.
// `thickness` is the width of the frame.
function distances(start, length, windowStart, windowLength, thickness) {
  const before = windowStart - thickness;
  const after = windowStart + windowLength;

  return {
    before:
      start >= before - ROUNDING && start <= windowStart ? Math.abs(start - before) : Infinity,
    along:
      Math.abs(length - windowLength) <= ROUNDING && Math.abs(start - windowStart) <= ROUNDING
        ? Math.abs(start - windowStart)
        : Infinity,
    after: start <= after + ROUNDING && start + length > after ? Math.abs(start - after) : Infinity,
  };
}

// The top edge has the length of the window and no minimum size moves it, so
// it gives the thickness. The left edge does the same for a window at the top.
// The edge of another window can lie further out.
function thicknessOf(window, frames) {
  for (const axis of [1, 0]) {
    const other = 1 - axis;
    const edges = frames.filter(
      (frame) =>
        Math.abs(frame.at[other] - window.at[other]) <= ROUNDING &&
        Math.abs(frame.size[other] - window.size[other]) <= ROUNDING &&
        frame.at[axis] < window.at[axis] &&
        frame.at[axis] + frame.size[axis] >= window.at[axis],
    );
    if (edges.length > 0) return Math.min(...edges.map((edge) => window.at[axis] - edge.at[axis]));
  }

  return null;
}

// Each frame window goes to one slot of one window, the nearest pair first.
function frameOwners(windows, frames) {
  const pairs = [];
  for (const window of windows) {
    const thickness = thicknessOf(window, frames);
    if (thickness === null) continue;

    for (const frame of frames) {
      const [x, y] = [0, 1].map((axis) =>
        distances(frame.at[axis], frame.size[axis], window.at[axis], window.size[axis], thickness),
      );
      for (const column of Object.keys(x)) {
        for (const row of Object.keys(y)) {
          const distance = x[column] + y[row];
          if (distance === Infinity || (column === "along" && row === "along")) continue;

          pairs.push({
            window: window.address,
            frame: frame.address,
            slot: `${window.address} ${column} ${row}`,
            distance,
            elsewhere: window.workspace.id === frame.workspace.id ? 0 : 1,
          });
        }
      }
    }
  }

  // Two windows at one place differ by their workspace only.
  pairs.sort((a, b) => a.distance - b.distance || a.elsewhere - b.elsewhere);
  const owners = {};
  const taken = new Set();
  for (const pair of pairs) {
    if (owners[pair.frame] || taken.has(pair.slot)) continue;

    owners[pair.frame] = pair.window;
    taken.add(pair.slot);
  }

  return owners;
}

// The addresses that a move of `address` takes along, its own first.
// `clients` are the objects of `hyprctl -j clients`.
function withFrame(address, clients) {
  const moved = clients.find((client) => client.address === address);
  if (!moved || !isRemoteApp(moved)) return [address];

  const peers = clients.filter(
    (client) => isRemoteApp(client) && client.pid === moved.pid && client.class === moved.class,
  );
  const owners = frameOwners(
    peers.filter((client) => client.title !== ""),
    peers.filter((client) => client.title === ""),
  );

  return [address, ...Object.keys(owners).filter((frame) => owners[frame] === address)];
}
