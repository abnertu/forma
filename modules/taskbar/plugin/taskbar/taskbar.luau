-- Draw the pinned applications and the windows of the published scene.
local paths = require("./paths.luau")

local all_outputs = noctalia.getConfig("all_outputs")
local active_workspace_only = noctalia.getConfig("active_workspace_only")
local icon_size = noctalia.getConfig("icon_size")
local max_width = noctalia.getConfig("max_width")
local pinned = if noctalia.getConfig("show_pins") then noctalia.getConfig("pinned") else {}
local show_titles = noctalia.getConfig("show_titles")
local spacing = noctalia.getConfig("spacing")
local title_max_width = noctalia.getConfig("title_max_width")

local TITLE_GAP = 4
-- A narrower title shows little more than its ellipsis.
local TITLE_MIN_WIDTH = 20
local COUNT_WIDTH = 30
local LINE_HEIGHT = 2.5
local INACTIVE_OPACITY = 0.78
local PIN_OPACITY = 0.43
local CLEAR = "surface/0"
local MENU = "forma/taskbar:menu"

local last_line = nil
local scene = { windows = {}, workspaces = {} }
local entries = {}
local hovered = nil
local icons = {}
local names = {}

local function dispatch(call)
  noctalia.runAsync({ paths.hyprctl, "dispatch", call })
end

local function focus(window)
  dispatch(`hl.dsp.focus(\{ window = "address:{window.address}" })`)
end

local function activate(entry)
  if entry.window then
    focus(entry.window)
  else
    noctalia.runAsync({ paths.uwsm, "app", "--", `{entry.id}.desktop` })
  end
end

-- The lookup of an icon reads the file system.
local function icon(id)
  if icons[id] == nil then
    icons[id] = noctalia.appIconPath(id, icon_size) or false
  end

  return icons[id]
end

local function environment(name, default)
  local value = noctalia.getenv(name)

  return if value == nil or value == "" then default else value
end

-- Noctalia gives a script the icon of a desktop entry, but not its name.
local function app_name(id)
  if names[id] == nil then
    names[id] = string.match(id, "[^.]+$") or id
    local directories = environment("XDG_DATA_HOME", noctalia.expandPath("~/.local/share"))
      .. ":"
      .. environment("XDG_DATA_DIRS", "/usr/local/share:/usr/share")
    for _, directory in string.split(directories, ":") do
      local text = noctalia.readFile(`{directory}/applications/{id}.desktop`)
      local name = text and string.match(text, "%[Desktop Entry%].-\nName=([^\r\n]+)")
      if name then
        names[id] = name
        break
      end
    end
  end

  return names[id]
end

local function window_entry(window)
  local title = noctalia.string.trim(window.title)

  return {
    key = window.address,
    id = window.class,
    title = if title == "" then window.class else title,
    window = window,
  }
end

local function visible_windows()
  local output = barWidget.outputName()
  local active = {}
  for _, workspace in scene.workspaces do
    active[workspace.id] = workspace.active
  end

  local windows = {}
  for _, window in scene.windows do
    local on_output = all_outputs or window.monitor == output
    if on_output and (not active_workspace_only or active[window.workspace]) then
      table.insert(windows, window)
    end
  end

  return windows
end

-- The pins come first. The windows of a pin take its place, and a pin whose
-- window is on another monitor does not show, because a click would start the
-- application again.
local function build_entries()
  local result = {}
  local running = {}
  for _, window in scene.windows do
    running[string.lower(window.class)] = true
  end

  local windows = visible_windows()
  local is_pin = {}
  for _, id in pinned do
    local class = string.lower(id)
    if is_pin[class] then
      continue
    end

    is_pin[class] = true
    if not running[class] then
      table.insert(result, { key = `pin:{id}`, id = id, title = app_name(id) })
    end

    for _, window in windows do
      if string.lower(window.class) == class then
        table.insert(result, window_entry(window))
      end
    end
  end

  for _, window in windows do
    if not is_pin[string.lower(window.class)] then
      table.insert(result, window_entry(window))
    end
  end

  return result
end

-- All entries share `max_width`, so many windows leave less room for a title.
local function title_width(count)
  local room = math.floor((max_width - spacing * (count - 1)) / count) - icon_size - TITLE_GAP
  local width = math.min(title_max_width, room)

  return if show_titles and width >= TITLE_MIN_WIDTH then width else 0
end

local function tile(entry, label_width)
  local window = entry.window
  local is_focused = window ~= nil and window.focused
  local is_urgent = window ~= nil and window.urgent
  local width = icon_size + (if label_width > 0 then TITLE_GAP + label_width else 0)
  local path = icon(entry.id)
  local content = {
    if path
      then ui.image({ key = "icon", path = path, width = icon_size, height = icon_size })
      else ui.glyph({ key = "glyph", name = "app-window", size = icon_size }),
  }
  if label_width > 0 then
    table.insert(
      content,
      ui.label({
        key = "title",
        text = entry.title,
        fontSize = 13,
        maxWidth = label_width,
        maxLines = 1,
        color = if is_urgent then "error" else nil,
      })
    )
  end

  local opacity = 1
  if not window then
    opacity = PIN_OPACITY
  elseif not is_focused and not is_urgent then
    opacity = INACTIVE_OPACITY
  end

  local line = if is_urgent then "error" elseif is_focused then "primary" else CLEAR

  return ui.column({
    key = entry.key,
    opacity = opacity,
    fill = if hovered == entry.key then "on_surface/0.1" else CLEAR,
    radius = 6,
    tooltip = entry.title,
    onHover = "onEntryHover",
    onClick = function()
      activate(entry)
    end,
  }, {
    -- It balances the line below, so the icon stays in the middle of the bar.
    ui.box({ key = "top", width = width, height = LINE_HEIGHT, fill = CLEAR }),
    ui.row({ key = "content", gap = TITLE_GAP, align = "center", width = width }, content),
    ui.box({
      key = "line",
      width = width,
      height = LINE_HEIGHT,
      radius = LINE_HEIGHT / 2,
      fill = line,
    }),
  })
end

-- Without titles, `max_width` still has to hold the icons. The range moves with
-- the focus, and a count stands for the entries outside it.
local function visible_range()
  local step = icon_size + spacing
  if #entries * step - spacing <= max_width then
    return 1, #entries
  end

  local size = math.max(1, math.floor((max_width - COUNT_WIDTH) / step))
  local last = size
  for index, entry in entries do
    if entry.window and entry.window.focused then
      last = math.max(size, index)
    end
  end

  return last - size + 1, last
end

local function count(first, last)
  local is_urgent = false
  for index, entry in entries do
    local is_hidden = index < first or index > last
    is_urgent = is_urgent or (is_hidden and entry.window ~= nil and entry.window.urgent)
  end

  return ui.row({ key = "count", width = COUNT_WIDTH, justify = "center" }, {
    ui.label({
      key = "label",
      text = `+{#entries - (last - first + 1)}`,
      fontSize = 11,
      color = if is_urgent then "error" else nil,
    }),
  })
end

local function draw()
  local label_width = title_width(math.max(1, #entries))
  local first, last = visible_range()
  local tiles = {}
  for index = first, last do
    table.insert(tiles, tile(entries[index], label_width))
  end

  if #tiles < #entries then
    table.insert(tiles, count(first, last))
  end

  barWidget.render(ui.row({ gap = spacing, align = "center" }, tiles))
end

local function show(line)
  if line == nil or line == last_line then
    return
  end

  local decoded = if line == "reset"
    then { windows = {}, workspaces = {} }
    else noctalia.json.decode(line)
  if decoded == nil then
    return
  end

  last_line = line
  scene = decoded
  entries = if line == "reset" then {} else build_entries()
  draw()
end

local function hovered_window()
  for _, entry in entries do
    if entry.key == hovered then
      return entry.window
    end
  end

  return nil
end

function onEntryHover(state, key)
  if state == "true" then
    hovered = key
  elseif hovered == key then
    hovered = nil
  end

  draw()
end

-- The host passes no entry to the next two, so the pointer names it.
function onMiddleClick()
  local window = hovered_window()
  if window then
    dispatch(`hl.dsp.window.close(\{ window = "address:{window.address}" })`)
  end
end

function onRightClick()
  local window = hovered_window()
  if window then
    noctalia.state.set("menu", { address = window.address, title = window.title })
    noctalia.togglePanel(MENU)
    -- The first call only closes the menu of another window.
    local shown = noctalia.state.get("menu_shown")
    if shown and shown ~= window.address then
      noctalia.togglePanel(MENU)
    end
  end
end

function onScroll(_axis, steps, starts_gesture)
  -- One flick of the wheel sends several steps, and the scene follows later.
  if not starts_gesture then
    return
  end

  local windows = {}
  local current = 0
  for _, entry in entries do
    if entry.window then
      table.insert(windows, entry.window)
      if entry.window.focused then
        current = #windows
      end
    end
  end

  local target = windows[current + (if steps > 0 then 1 else -1)]
  if target then
    focus(target)
  end
end

noctalia.state.watch("scene", show)
show(noctalia.state.get("scene"))
