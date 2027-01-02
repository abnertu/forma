-- Draw one pill for each workspace of the published scene.
local paths = require("./paths.luau")

local all_outputs = noctalia.getConfig("all_outputs")

local GAP = 4
local PILL_HEIGHT = 16
local ACTIVE_WIDTH = 35
-- Room beside the digits of an id. The font size gives 7 pixels to a digit.
local LABEL_PADDING = 10
local DIGIT_WIDTH = 7

local last_line = nil
local workspaces = {}
local hovered = nil

local function focus(workspace)
  noctalia.runAsync({
    paths.hyprctl,
    "dispatch",
    `hl.dsp.focus(\{ workspace = {workspace.id} })`,
  })
end

local function colors(workspace)
  if hovered == tostring(workspace.id) then
    return "hover", "on_hover"
  elseif workspace.focused then
    return "primary", "on_primary"
  elseif workspace.urgent then
    return "error", "on_error"
  elseif workspace.active or workspace.occupied then
    return "secondary", "on_secondary"
  end

  return "secondary/0.55", "on_secondary"
end

local function pill(workspace)
  local id = tostring(workspace.id)
  local fill, color = colors(workspace)

  return ui.row({
    key = id,
    width = math.max(
      if workspace.active then ACTIVE_WIDTH else PILL_HEIGHT,
      #id * DIGIT_WIDTH + LABEL_PADDING
    ),
    height = PILL_HEIGHT,
    radius = PILL_HEIGHT / 2,
    fill = fill,
    align = "center",
    justify = "center",
    tooltip = if workspace.name == id then nil else workspace.name,
    onHover = "onPillHover",
    onClick = function()
      focus(workspace)
    end,
  }, {
    ui.label({ key = "label", text = id, fontSize = 11, color = color }),
  })
end

local function draw()
  local pills = {}
  for _, workspace in workspaces do
    table.insert(pills, pill(workspace))
  end

  barWidget.render(ui.row({ gap = GAP, align = "center" }, pills))
end

local function show(line)
  if line == nil or line == last_line then
    return
  end

  local scene = if line == "reset" then { workspaces = {} } else noctalia.json.decode(line)
  if scene == nil then
    return
  end

  last_line = line
  workspaces = {}
  for _, workspace in scene.workspaces do
    if all_outputs or workspace.monitor == barWidget.outputName() then
      table.insert(workspaces, workspace)
    end
  end

  draw()
end

function onPillHover(state, key)
  if state == "true" then
    hovered = key
  elseif hovered == key then
    hovered = nil
  end

  draw()
end

function onScroll(_axis, steps, starts_gesture)
  -- One flick of the wheel sends several steps, and the scene follows later.
  if not starts_gesture then
    return
  end

  local output = barWidget.outputName()
  for index, workspace in workspaces do
    if workspace.active and workspace.monitor == output then
      local target = workspaces[index + (if steps > 0 then 1 else -1)]
      if target then
        focus(target)
      end

      return
    end
  end
end

noctalia.state.watch("scene", show)
show(noctalia.state.get("scene"))
