-- A move of a RemoteApp window takes its own resize edges along, and nothing else.
local root = debug.getinfo(1, "S").source:sub(2):match("(.+)/tests/[^/]+$") or "."
package.path = root .. "/config/lua/?.lua;" .. root .. "/config/lua/?/init.lua;" .. package.path

local windows, callback

-- Hyprland sends the event for each window that changes its workspace.
---@param window table
---@param workspace table
local function move(window, workspace)
  if window.workspace ~= workspace then
    window.workspace = workspace
    callback(window, workspace)
  end
end

hl = {
  on = function(event, handler)
    assert(event == "window.move_to_workspace")
    callback = handler
  end,
  get_windows = function()
    return windows
  end,
  dispatch = function(action)
    assert(action.follow == false, "an edge must not take the focus or show its workspace")
    move(action.window, action.workspace)
  end,
  dsp = {
    window = {
      move = function(action)
        return action
      end,
    },
  },
}
require("hyprconf.compositor.remoteapps").setup()

local home, away, other = { id = 5 }, { id = 4 }, { id = 6 }
local addresses = 0

local function client(title, x, y, w, h)
  addresses = addresses + 1
  return {
    address = tostring(addresses),
    title = title,
    at = { x = x, y = y },
    size = { x = w, y = h },
    class = "winboat.remoteapp.Example",
    pid = 4242,
    workspace = home,
    monitor = { x = 0, y = 0, width = 1920, height = 1080, scale = 1, transform = 0 },
  }
end

-- The window and its eight edges, as WinBoat makes them. `gap` and `growth`
-- are the pixels that an edge lies further out and is longer after rounding.
local function plain(x, y, w, h, gap, growth)
  local near, far, long = 11 + (gap or 0), gap or 0, growth or 0
  return {
    client("Example", x, y, w, h),
    client("", x - near, y - near, 11, 11),
    client("", x + far, y - near, w + long, 11),
    client("", x + w + far, y - near, 11, 11),
    client("", x - near, y + far, 11, h + long),
    client("", x + w + far, y + far, 11, h + long),
    client("", x - near, y + h + far, 11, 11),
    client("", x + far, y + h + far, w + long, 11),
    client("", x + w + far, y + h + far, 11, 11),
  }
end

-- Recorded on a monitor of 1920 x 1080: a minimum size widened the edges, and
-- the right ones moved back onto the monitor.
local function widened(y)
  return {
    client("Example", 1244, y, 620, 750),
    client("", 1233, y + 750, 136, 39),
    client("", 1784, y + 750, 136, 39),
    client("", 1784, y - 11, 136, 39),
    client("", 1233, y - 11, 136, 39),
    client("", 1233, y, 136, 750),
    client("", 1244, y + 750, 620, 39),
    client("", 1784, y, 136, 750),
    client("", 1244, y - 11, 620, 39),
  }
end

-- Moves the edges of a window back onto its monitor, from `left`, `top` to `right`, `bottom`.
local function pushed(group, left, top, right, bottom)
  for index = 2, 9 do
    local edge = group[index]
    edge.at.x = math.max(left, math.min(edge.at.x, right - edge.size.x))
    edge.at.y = math.max(top, math.min(edge.at.y, bottom - edge.size.y))
  end

  return group
end

-- Each window of `group` gets the values of `fields`.
local function with(group, fields)
  for _, window in ipairs(group) do
    for key, value in pairs(fields) do
      window[key] = value
    end
  end

  return group
end

-- Moves the first window of `group`. The others keep their workspace, in
-- either order of the windows.
local function check(name, group, others)
  for _, groups in ipairs({ { others, group }, { group, others } }) do
    windows = {}
    for _, part in ipairs(groups) do
      for _, window in ipairs(part) do
        window.before = window.workspace
        windows[#windows + 1] = window
      end
    end
    move(group[1], away)
    for _, window in ipairs(group) do
      assert(window.workspace == away, name .. ": an edge stayed behind")
      window.workspace = window.before
    end
    for _, window in ipairs(others) do
      assert(window.workspace == window.before, name .. ": another window moved too")
    end
  end
end

local function moved()
  local count = 0
  for _, window in ipairs(windows) do
    count = count + (window.workspace == away and 1 or 0)
  end

  return count
end

check("a menu", plain(300, 200, 500, 300), { client("", 350, 250, 160, 200) })
check("another client", plain(300, 200, 500, 300), with(plain(300, 200, 500, 300), { pid = 4243 }))
check("a second window", plain(300, 200, 500, 300), plain(289, 189, 500, 300))
local offsets = { { 1, 1 }, { 2, 2 }, { 3, 3 }, { 5, 5 }, { 5, 0 }, { 22, 22 }, { 40, 40 } }
for _, offset in ipairs(offsets) do
  local name = ("a second window at an offset of %d, %d"):format(offset[1], offset[2])
  check(name, plain(300, 200, 500, 300), plain(300 + offset[1], 200 + offset[2], 500, 300))
  check(name, plain(300 + offset[1], 200 + offset[2], 500, 300), plain(300, 200, 500, 300))
end
local lost = client("", 289, 189, 11, 11)
lost.monitor = nil
check("a window without a monitor", plain(300, 200, 500, 300), { lost })
check("a popup at the corner", plain(300, 200, 500, 300), { client("", 295, 195, 160, 200) })
check("a strip above the window", plain(300, 200, 500, 300), { client("", 300, 196, 500, 4) })
check("a window of the same span", plain(300, 200, 500, 300), { client("", 300, 900, 500, 20) })
check(
  "a popup far from a dialog",
  { client("Dialog", 300, 200, 200, 100) },
  { client("", 1300, 900, 90, 90) }
)
check(
  "a popup over a dialog",
  { client("Dialog", 300, 200, 200, 100) },
  { client("", 290, 190, 90, 90) }
)
check(
  "a menu over the corner of a dialog",
  { client("Dialog", 300, 200, 200, 100) },
  { client("", 450, 270, 90, 90) }
)
check("a window inside another", plain(400, 250, 200, 100), plain(300, 200, 500, 300))
check("a window around another", plain(300, 200, 500, 300), plain(400, 250, 200, 100))
check("an adjacent window", plain(300, 200, 500, 300), plain(800, 200, 500, 300))
check("an adjacent window", plain(800, 200, 500, 300), plain(300, 200, 500, 300))
check("a window of the same span below a dialog", { client("Dialog", 300, 200, 200, 100) }, {
  client("", 300, 900, 200, 90),
})
check("a window beside it", plain(300, 200, 500, 300), plain(320, 200, 500, 300))
check(
  "a minimized window",
  plain(12, 12, 500, 300),
  with({ client("Minimized", 0, 0, 0, 0) }, { hidden = true })
)
check("edges with a gap", plain(300, 200, 500, 300, 2, 2), {})
check("edges with an overlap", plain(300, 200, 500, 300, -2, -2), {})
check("widened edges", widened(84), widened(110))
check("widened edges of the lower window", widened(110), widened(84))
for name, at in pairs({
  ["the left border"] = { 0, 400 },
  ["5 px beside the left border"] = { 5, 400 },
  ["the top border"] = { 600, 0 },
  ["the first corner"] = { 0, 0 },
  ["the last corner"] = { 1420, 780 },
}) do
  check("a window at " .. name, pushed(plain(at[1], at[2], 500, 300), 0, 0, 1920, 1080), {})
end
check("a window over the border", plain(1700, 900, 500, 300), {})

local rotated = { x = 1920, y = 100, width = 2560, height = 1440, scale = 2, transform = 1 }
for _, at in ipairs({ { 1920, 500 }, { 1925, 500 }, { 2100, 100 }, { 2140, 1080 } }) do
  local group = pushed(plain(at[1], at[2], 500, 300), 1920, 100, 2640, 1380)
  check("a window on a rotated monitor", with(group, { monitor = rotated }), {})
end
-- Recorded after a change of the size: FreeRDP left some edges shorter.
check("short edges", {
  client("Example", 1307, 79, 568, 713),
  client("", 1296, 80, 11, 491),
  client("", 1875, 70, 11, 11),
  client("", 1296, 70, 11, 11),
  client("", 1875, 79, 11, 498),
  client("", 1296, 792, 11, 11),
  client("", 1307, 792, 476, 11),
}, { client("Tooltip", 1348, 251, 65, 32) })
check("a window at the same place of another workspace", plain(300, 200, 500, 300), {
  client("Third", 900, 700, 200, 100),
  table.unpack(with(plain(300, 200, 500, 300), { workspace = other })),
})
check("a dialog without edges", { client("Dialog", 805, 505, 200, 100) }, plain(300, 200, 500, 300))
check("a dialog over a widened corner", { client("Dialog", 1300, 200, 200, 100) }, widened(84))

-- Nothing tells edges of the same geometry apart, so each window keeps eight.
for name, second in pairs({
  ["one place"] = plain(300, 200, 500, 300),
  ["touching edges"] = plain(811, 200, 500, 150),
}) do
  windows = plain(300, 200, 500, 300)
  table.move(second, 1, #second, #windows + 1, windows)
  move(windows[1], away)
  assert(moved() == 9, name .. ": each window must keep eight edges")
end

windows = plain(300, 200, 500, 300)
move(windows[3], away)
assert(moved() == 1, "an edge must not take its neighbors along")

windows = with(plain(300, 200, 500, 300), { class = "firefox" })
move(windows[1], away)
assert(moved() == 1, "a window of another program must not take anything along")
