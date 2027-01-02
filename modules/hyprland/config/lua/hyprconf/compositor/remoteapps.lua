-- Move the resize edges of a WinBoat RemoteApp window to the workspace of the window.
--
-- FreeRDP surrounds each RemoteApp window with eight untitled X11 windows that
-- Hyprland does not manage, so a move of the window leaves them behind. One
-- process can own several windows, so only the geometry tells whose edge it is.
-- A minimum size can widen an edge and push it back onto the monitor, and an
-- edge can stay short when the window grows. So mainly the start of an edge
-- tells its place.
-- modules/overview/quickshell/Moves.js holds a like match for the overview.

---@class Hyprconf.RemoteApps
---@field setup fun()
local M = {}

-- XWayland and the compositor can round the same boundary differently.
local rounding = 2

-- The thickness of all edges of a client: most windows and edges agree on it.
-- On a tie the larger one counts, because a window over an edge gives a smaller one.
---@param owners HL.Window[]
---@param edges HL.Window[]
---@return integer
local function thickness_of(owners, edges)
  -- One popup over the corner of a dialog gives two votes, which are too few.
  local votes, thickness, most = {}, 0, 3
  for _, owner in ipairs(owners) do
    for _, edge in ipairs(edges) do
      for _, axis in ipairs({ "x", "y" }) do
        local before = owner.at[axis] - edge.at[axis]
        if before > 0 and edge.size[axis] >= before - rounding then
          votes[before] = (votes[before] or 0) + 1
          local score = votes[before] + before / 10000
          if score > most then
            thickness, most = before, score
          end
        end
      end
    end
  end

  return thickness
end

-- How badly an edge fits a window along one axis: infinite when it is no edge of it.
---@param edge HL.Window
---@param owner HL.Window
---@param axis "x"|"y"
---@param thickness integer
---@return number
local function misfit(edge, owner, axis, thickness)
  local from, length = edge.at[axis], edge.size[axis]
  local first, size = owner.at[axis], owner.size[axis]
  local monitor = edge.monitor
  if not monitor then
    return math.huge
  end

  local is_width = (axis == "x") == (monitor.transform % 2 == 0)
  local last = monitor[axis]
    + (is_width and monitor.width or monitor.height) / monitor.scale
    - length

  local best = math.huge
  for start, expected in pairs({
    [first - thickness] = thickness,
    [first + size] = thickness,
    [first] = size,
  }) do
    for _, place in ipairs({ start, math.max(monitor[axis], math.min(start, last)) }) do
      local distance = math.abs(from - place)
      if distance <= rounding then
        -- The length only decides between places that fit.
        best = math.min(best, distance + math.abs(length - expected))
      end
    end
  end

  return best
end

---@param edge HL.Window
---@param moved HL.Window
---@param owners HL.Window[]
---@param thickness integer
---@return boolean is_own True when the edge fits no window better than the moved one.
---@return boolean is_shared True when it fits a window on its own workspace as well.
local function claim(edge, moved, owners, thickness)
  local function rank(owner)
    return misfit(edge, owner, "x", thickness) + misfit(edge, owner, "y", thickness)
  end

  local own = rank(moved)
  local is_own, is_shared = own < math.huge, false
  for _, owner in ipairs(owners) do
    local other = rank(owner)
    is_own = is_own and other >= own
    -- Two windows at one place differ by their workspace only.
    is_shared = is_shared or other == own and owner.workspace.id == edge.workspace.id
  end

  return is_own, is_shared
end

-- The edges that fit the moved window best, one for each geometry: nothing
-- else tells the edges of two windows at one place apart.
---@param moved HL.Window
---@return table<string, HL.Window>
local function edges_of(moved)
  local edges, owners = {}, {}
  for _, window in ipairs(hl.get_windows()) do
    if window.pid == moved.pid then
      local group = window.title == "" and edges or owners
      group[#group + 1] = window
    end
  end

  local thickness = thickness_of(owners, edges)
  local result, shared = {}, {}
  for _, edge in ipairs(edges) do
    local is_own, is_shared = claim(edge, moved, owners, thickness)
    local key = table.concat({ edge.at.x, edge.at.y, edge.size.x, edge.size.y }, " ")
    if is_own and (not result[key] or shared[key] and not is_shared) then
      result[key], shared[key] = edge, is_shared
    end
  end

  return result
end

-- Hyprland sends the event before it changes the geometry for another monitor,
-- so the window still lies between its edges. The moves of the edges send the
-- event too, and their empty title ends it.
---@param window HL.Window
---@param workspace HL.Workspace
---@return nil
local function follow(window, workspace)
  if window.title == "" or not window.class:match("^winboat%.remoteapp%.") then
    return
  end

  for _, edge in pairs(edges_of(window)) do
    hl.dispatch(hl.dsp.window.move({ workspace = workspace, follow = false, window = edge }))
  end
end

---@return nil
function M.setup()
  hl.on("window.move_to_workspace", follow)
end

return M
