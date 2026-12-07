# Fishing bot (FiveM, Stardew-style mini-game)

Plays the REEL mini-game only. You cast the first line yourself; the game recasts by itself.

## Run
    python bot.py            # real use: reads the screen, holds SPACE
    python bot.py --no-keys  # watch only, never presses keys
    python bot.py --video "video for learning/<clip>.mkv" --video-start 22   # replay a clip

- F8 start/stop, F9 quit (global hotkeys). The overlay stays on top and never takes focus.
- Game must be Borderless/Windowed fullscreen at 1920x1080 (exclusive fullscreen can't be captured).
- If the game runs as admin, start the bot from an admin terminal too (else SendInput is ignored).

## Files
- config.json  screen coordinates (1920x1080), colours, hotkeys, controller gains
- vision.py    finds fish / frame / progress from a screenshot
- controller.py  hold/release decision (predictive PD with hysteresis)
- winio.py     GDI screen grab, SendInput, hotkeys (no extra packages)
- tools/simulate.py  offline tuning against a model of the frame physics
- tools/video_states.json  per-frame detections for the sample clip
