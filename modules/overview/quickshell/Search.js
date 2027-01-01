// The order of the windows for Tab and the search. Pure, so QML and the node
// tests share it. A window has `address`, `class`, `title`, `urgent`,
// `focused` and `lastUse`, which is 0 for the window that had the focus last.

// Windows that ask for attention, then the others, each by last use.
function order(windows) {
  return windows
    .slice()
    .sort((a, b) => Number(b.urgent) - Number(a.urgent) || a.lastUse - b.lastUse);
}

// The windows whose class or title holds the text, in order.
function find(windows, text) {
  const searched = text.toLowerCase();

  return order(windows).filter((window) =>
    [window.class, window.title].some((name) => name.toLowerCase().includes(searched)),
  );
}

// The address one step from the picked one in an ordered list, around its ends.
// The first step forward leaves out the window that has the focus already.
function step(ordered, picked, direction) {
  const count = ordered.length;
  if (count === 0) return "";

  const index = ordered.findIndex((window) => window.address === picked);
  if (index >= 0) return ordered[(index + direction + count) % count].address;

  if (direction < 0) return ordered[count - 1].address;

  const first = ordered.find((window) => !window.focused);

  return (first ?? ordered[0]).address;
}
