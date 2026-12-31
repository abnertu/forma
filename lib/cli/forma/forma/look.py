"""The look of the row that shows a running task of Forma.

arch-switch and llama-prepare import this module too. It loads `rich`, so a
command imports it only when it shows a row.
"""

from host_engine import Look

# One block of three quarters that turns. The four glyphs come from one Unicode
# range, so a font has all or none, and no locale counts one as two cells wide.
LOOK = Look(frames=("▙", "▛", "▜", "▟"), color="#E0A033")
