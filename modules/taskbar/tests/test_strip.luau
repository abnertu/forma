-- The test takes the place of Noctalia, so it writes the globals of Noctalia.
--!nolint BuiltinGlobalWrite
-- Draw many windows and measure the strip. checks.nix puts taskbar.luau behind
-- this file. The widget asks for the scene at its end, which starts the cases.
local WINDOWS = 50
local drawn = nil
local show = nil

local settings = {
  all_outputs = false,
  active_workspace_only = false,
  icon_size = 19,
  max_width = 520,
  pinned = { "pin" },
  show_pins = true,
  show_titles = true,
  spacing = 5,
  title_max_width = 80,
}

-- The line of a scene is the index of its focused window here.
local function decode(line)
  local windows = {}
  for index = 1, WINDOWS do
    table.insert(windows, {
      address = tostring(index),
      class = "window",
      title = "title",
      workspace = 1,
      monitor = "MAIN",
      focused = tostring(index) == line,
      urgent = false,
    })
  end

  return { windows = windows, workspaces = { { id = 1, active = true } } }
end

local function run()
  for _, focused in { "0", "1", "25", "50" } do
    drawn = nil
    show(focused)
    assert(drawn, "nothing drawn")
    local width = settings.spacing * (#drawn - 1)
    local tiles = 0
    local is_focused_drawn = focused == "0"
    for _, child in drawn do
      width += child.width or child.children[1].width
      tiles += if child.key == "count" then 0 else 1
      is_focused_drawn = is_focused_drawn or child.key == focused
    end

    assert(width <= settings.max_width, `the strip has a width of {width}`)
    assert(is_focused_drawn, `the focused window {focused} is hidden`)
    local count = drawn[#drawn].children[1].text
    assert(count == `+{WINDOWS + 1 - tiles}`, `{tiles} entries and the count {count}`)
  end
end

local function element(props, children)
  props.children = children

  return props
end

require = function()
  return {}
end
ui = { box = element, column = element, glyph = element, label = element, row = element }
barWidget = {
  outputName = function()
    return "MAIN"
  end,
  render = function(tree)
    drawn = tree.children
  end,
}
noctalia = {
  appIconPath = function() end,
  expandPath = function(path)
    return path
  end,
  getConfig = function(key)
    return settings[key]
  end,
  getenv = function() end,
  json = { decode = decode },
  readFile = function() end,
  state = { get = run },
  string = {
    trim = function(text)
      return text
    end,
  },
}
noctalia.state.watch = function(_key, callback)
  show = callback
end
