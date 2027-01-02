-- Run the scene helper and publish each line for the widgets.
local paths = require("./paths.luau")

-- `runStream` does not report the end of the program. So the loop starts the
-- helper again, and the word `reset` tells the widgets that the scene is old. A
-- helper that ends within 10 seconds waits longer each time, up to 30 seconds.
local command = `helper="{paths.python} {paths.scene}"`
  .. [[

delay=1
while :; do
  started=$(date +%s)
  $helper 2>&1
  if [ $(($(date +%s) - started)) -ge 10 ]; then delay=1; fi
  echo reset
  sleep $delay
  delay=$((delay * 2))
  if [ $delay -gt 30 ]; then delay=30; fi
done]]

local last_message = nil

noctalia.runStream(command, function(line)
  if line == "reset" or string.sub(line, 1, 1) == "{" then
    -- Also an equal line: the repeat reaches a widget that lost the first one.
    noctalia.state.set("scene", line)
  elseif line ~= last_message then
    -- Noctalia drops the error stream of a program.
    last_message = line
    noctalia.log(`scene helper: {line}`)
  end
end)
