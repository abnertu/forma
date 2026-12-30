# The generated look of the lock screen. All monitors show the same picture,
# because Moonlight streams one of them. hyprlang reads the text before sh does:
#
# - `##` stands for one `#`.
# - It replaces `$name` with a variable, so a shell variable is always `${name}`.
#
# hyprlock runs the commands of all labels in the thread that draws, so each
# command must end at once.
{
  lib,
  colors,
  explicitColors,
  themeFile,
  clockFormat,
  wallpaper,
  show,
  font,
  account,
  locker,
  sunshinePort,
}:
let
  render = value: if lib.isBool value then lib.boolToString value else toString value;
  section =
    name: entries:
    "${name} {\n"
    + lib.concatStrings (lib.mapAttrsToList (key: value: "    ${key} = ${render value}\n") entries)
    + "}\n";
  solid = color: "rgb(${color})";
  # The alpha of secondary text, in hexadecimal: 70 % and 60 %.
  soft = "rgba($text_colorb3)";
  faint = "rgba($text_color99)";
  label =
    entries:
    section "label" (
      {
        halign = "center";
        valign = "center";
        font_family = font;
      }
      // entries
    );
  small =
    entries:
    label (
      {
        color = faint;
        font_size = 13;
      }
      // entries
    );
  bottom = entries: small ({ valign = "bottom"; } // entries);
  status =
    seconds: arguments: "cmd[update:${toString (seconds * 1000)}] ${locker} --status ${arguments}";
  field = {
    size = "420, 56";
    rounding = 12;
    halign = "center";
    valign = "center";
    position = "0, -80";
  };
  # hyprlock has no caret, so two input fields lie on each other. The lower one
  # draws a bar after each typed character, and the next character covers that
  # bar, so one caret follows the last dot. The upper one draws the dots. A cover
  # between them hides the caret alone. The sizes match Inter, so the caret keeps
  # that font.
  caretFont = "Inter";
  clear = "alpha=\"1%\"";
  cell =
    dotStyle: barStyle:
    "<span font_family=\"${caretFont}\" ${dotStyle}>●</span>"
    + "<span font_family=\"${caretFont}\" ${barStyle}>|</span>";
  onSurface = "background=\"##$surface_color\"";
  # The cover blinks: half a second on, half a second off. While its file exists,
  # the user types and the caret stays. session-lock owns the file.
  # /proc/uptime has two decimals, and sh reads it without another program.
  # 13 em dashes at 24 pt are 416 pixels, 4 less than the field.
  blink = lib.concatStrings [
    "cmd[update:100] "
    "read -r now rest </proc/uptime; cover='alpha=\"1%\"'; "
    "[ -e \"\${SESSION_LOCK_TYPING}\" ] || [ \${now##*.} -lt 50 ] || cover='${onSurface}'; "
    "echo \"<span \${cover}>${lib.concatStrings (lib.genList (_: "—") 13)}</span>\""
  ];
  input =
    entries:
    section "input-field" (
      field
      // {
        outline_thickness = 3;
        fade_on_empty = false;
        dots_center = false;
        dots_rounding = 0;
        dots_size = 0.4;
        dots_spacing = -0.28;
        inner_color = "rgba($surface_color00)";
        outer_color = solid "$accent_color";
        check_color = solid "$accent2_color";
        fail_color = solid "$error_color";
        capslock_color = solid "$warning_color";
        bothlock_color = solid "$warning_color";
        font_color = solid "$text_color";
        font_family = font;
        # An empty text shows hyprlock's own placeholder.
        placeholder_text = "<span ${clear}>.</span>";
      }
      // entries
    );
  # The values of hyprlang variables. The options give the first values, the
  # theme file replaces them, and a color that the machine sets itself wins.
  # `_color` ends each name, so no name starts with another one.
  assign = lib.mapAttrsToList (name: color: "$" + "${name}_color = ${color}");
  variables =
    assign colors
    ++ lib.optionals (themeFile != null) ([ "source = ${themeFile}" ] ++ assign explicitColors);
in
lib.concatStringsSep "\n" (
  [
    (lib.concatLines variables)
    (section "general" {
      # Moonlight needs the pointer.
      hide_cursor = false;
      ignore_empty_input = true;
      fail_timeout = 2000;
    })
    (section "animations" { enabled = false; })
    (section "background" (
      {
        color = solid "$background_color";
      }
      // lib.optionalAttrs (wallpaper != null) { path = wallpaper; }
    ))
    (label {
      text = "cmd[update:1000] date +'${clockFormat}'";
      color = solid "$text_color";
      font_size = 96;
      font_family = "${font} Bold";
      position = "0, 170";
    })
    (label {
      text = "cmd[update:60000] date +'%A, %-d %B'";
      color = soft;
      font_size = 22;
      position = "0, 80";
    })
    (label {
      text = account;
      color = soft;
      font_size = 16;
      position = "0, -10";
    })
    # The fill, the carets, the cover and the dots lie on each other in this order.
    (section "shape" (
      field
      // {
        color = solid "$surface_color";
        zindex = 1;
      }
    ))
    (label {
      text = "|";
      color = solid "$accent_color";
      font_size = 22;
      font_family = caretFont;
      position = "-189, -79";
      zindex = 2;
    })
    (input {
      zindex = 3;
      dots_text_format = cell "${onSurface} foreground=\"##$surface_color\"" "${onSurface} foreground=\"##$accent_color\"";
      check_text = "<span ${clear}>.</span>";
      fail_text = "<span ${clear}>.</span>";
    })
    (label {
      text = blink;
      color = solid "$surface_color";
      font_size = 24;
      font_family = caretFont;
      position = "0, -80";
      zindex = 4;
    })
    (input {
      zindex = 5;
      dots_text_format = cell "" clear;
      check_text = "Checking";
      fail_text = "Wrong password ($ATTEMPTS)";
    })
    # session-lock sets the variable.
    (bottom {
      text = "$SESSION_LOCK_REASON";
      position = "0, 40";
    })
    # A label of its own: in a command text, a name such as `English (US)`
    # would break the shell line.
    (bottom {
      text = "$LAYOUT";
      position = "0, 16";
    })
  ]
  ++ lib.optional show.session (bottom {
    text = status 10 "session";
    halign = "left";
    position = "48, 40";
  })
  ++ lib.optional show.system (bottom {
    text = status 30 "system";
    halign = "right";
    position = "-48, 40";
  })
  ++ lib.optional show.notices (bottom {
    text = status 10 "notices --error $error_color --warning $warning_color";
    position = "0, 76";
  })
  ++ lib.optional (show.remote && sunshinePort != null) (bottom {
    text = status 5 "remote --accent $accent_color --port ${toString sunshinePort}";
    halign = "left";
    position = "48, 68";
  })
)
