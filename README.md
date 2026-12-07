# Fishing bot (FiveM, Stardew-style mini-game)

Plays the REEL mini-game only. You cast the first line yourself; the game recasts by itself.

## Run
Double-click `start.bat`, or:

    python src/bot.py            # real use: reads the screen, holds SPACE
    python src/bot.py --no-keys  # watch only, never presses keys
    python src/bot.py --video "media/<clip>.mkv" --video-start 22   # replay a clip (needs opencv)

- F8 start/stop, F9 quit by default; rebind them and toggle always-on-top in the settings window (gear icon),
  saved to config.json. The hotkeys are global and keep working while the window is minimised. 
- Game must be Borderless/Windowed fullscreen at 1920x1080.
- If the game runs as admin, start the bot from an admin terminal too.

## Folders
| Path | What it is |
|---|---|
| `start.bat` | double-click to run from source |
| `src/bot.py` | main loop and always-on-top window |
| `src/vision.py` | finds fish / frame / progress in a screenshot |
| `src/controller.py` | decides hold/release of SPACE |
| `src/winio.py` | screen grab, key press, hotkeys |
| `src/config.json` | screen coordinates, hotkeys, controller gains |
| `tools/simulate.py` | offline controller tuning |
| `tools/build_exe.py` | builds `release/FishingBot.zip` |
| `tools/FRIEND_README.txt` | user guide packed into the zip |
| `media/` | sample clips for development (not in git) |

Friends download the zip from the GitHub Releases page. `tools/build_exe.py` creates
`release/` (plus `build/`, `dist/`) only when building; they are not in git.
