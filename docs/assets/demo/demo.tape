# Show a declared file and service, then build and deploy them. Run it through record.py,
# which supplies the output and the session that the hidden line enters.

Set Shell bash
Set FontSize 18
Set Width 1200
Set Height 600
Set Padding 24
Set Theme "TokyoNight"
Set TypingSpeed 60ms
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
Wait
Sleep 2500ms

Type "forma status"
Enter
Wait
Sleep 1500ms

Type "forma build"
Enter
Sleep 500ms
Wait
Sleep 2s

Type "forma plan"
Enter
Sleep 500ms
Wait
Sleep 4s

Type "forma switch"
Enter
Sleep 500ms
Wait
Sleep 1500ms

Type "forma plan"
Enter
Sleep 500ms
Wait
Sleep 3s

Type "cat /etc/forma-demo"
Enter
Wait
Sleep 1s

Type "systemctl is-active forma-demo.service"
Enter
Wait
Sleep 3s
