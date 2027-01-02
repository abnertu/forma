-- The menu of a right click on a window in the taskbar.
local paths = require("./paths.luau")

local WORKSPACES = 5

local function act(call)
  noctalia.runAsync({ paths.hyprctl, "dispatch", call })
  panel.close()
end

function onOpen()
  local target = noctalia.state.get("menu")
  if target == nil then
    panel.close()

    return
  end

  noctalia.state.set("menu_shown", target.address)
  local window = `window = "address:{target.address}"`
  local function item(key, glyph, call)
    return ui.button({
      key = key,
      text = noctalia.tr(`menu.{key}`),
      glyph = glyph,
      variant = "ghost",
      contentAlign = "start",
      controlSize = "sm",
      onClick = function()
        act(call)
      end,
    })
  end

  local numbers = {}
  for id = 1, WORKSPACES do
    table.insert(
      numbers,
      ui.button({
        key = tostring(id),
        text = tostring(id),
        controlSize = "sm",
        flexGrow = 1,
        onClick = function()
          act(`hl.dsp.window.move(\{ workspace = {id}, follow = false, {window} })`)
        end,
      })
    )
  end

  panel.render(ui.column({ gap = 4 }, {
    ui.label({
      key = "title",
      text = target.title,
      maxLines = 1,
      maxWidth = 200,
      fontWeight = "bold",
    }),
    item("float", "app-window", `hl.dsp.window.float(\{ action = "toggle", {window} })`),
    item("fullscreen", "maximize", `hl.dsp.window.fullscreen(\{ {window} })`),
    ui.label({ key = "move", text = noctalia.tr("menu.move"), color = "on_surface_variant" }),
    ui.row({ key = "workspaces", gap = 4 }, numbers),
    item("close", "x", `hl.dsp.window.close(\{ {window} })`),
  }))
end

function onClose()
  noctalia.state.set("menu_shown", false)
end
