# Declare a file and a service and deploy them. Then revert the commit and deploy again.
# Run it through record.py, which supplies the output and the session that the hidden
# line enters.

Set Shell bash
Set FontSize 20
Set Width 1200
Set Height 600
Set Padding 24
# TokyoNight with brighter plain text. Its own foreground is dimmer than its green.
Set Theme { "name": "TokyoNight, brighter text", "background": "#16161e", "foreground": "#c0caf5", "black": "#363b54", "red": "#f7768e", "green": "#41a6b5", "yellow": "#e0af68", "blue": "#7aa2f7", "magenta": "#bb9af7", "cyan": "#7dcfff", "white": "#a9b1d6", "brightBlack": "#565f89", "brightRed": "#f7768e", "brightGreen": "#41a6b5", "brightYellow": "#e0af68", "brightBlue": "#7aa2f7", "brightMagenta": "#bb9af7", "brightCyan": "#7dcfff", "brightWhite": "#c0caf5" }
Set TypingSpeed 40ms
Set WaitPattern /^\$\s*$/
Set WaitTimeout 30m

Hide
Type 'source "$FORMA_DEMO_ENTER"'
Enter
Wait
Type "clear"
Enter
Wait
Show

Type "cat demo.nix"
Enter
Sleep 500ms
Wait
Sleep 2500ms

Type "forma plan"
Enter
Sleep 500ms
Wait
Sleep 2500ms

Hide
Type "clear"
Enter
Wait
Show

Type "forma switch"
Enter
Sleep 500ms
Wait
Sleep 1s

Type "cat /etc/forma-demo; systemctl is-active forma-demo"
Enter
Sleep 500ms
Wait
Sleep 2s

Hide
Type "clear"
Enter
Wait
Show

Type "git revert --no-edit HEAD"
Enter
Sleep 500ms
Wait
Sleep 1s

Type "forma plan"
Enter
Sleep 500ms
Wait
Sleep 2500ms

Hide
Type "clear"
Enter
Wait
Show

Type "forma switch"
Enter
Sleep 500ms
Wait
Sleep 1s

Type "cat /etc/forma-demo; systemctl is-active forma-demo"
Enter
Sleep 500ms
Wait
Sleep 4s
