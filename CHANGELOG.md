# Changelog

Newest first. The update checker shows the section for the version you're updating to.

## Unreleased
- **New game: English cricket**, for two players. One bats (everything over 20 in a turn is runs), the other bowls
  at the bull (outer bull 1 wicket, bullseye 2). A batter who hits the bull loses the wickets instead. Swap after
  10 wickets, and the most runs wins. The Cricket that was there before is unchanged.
  The box under the batter's darts adds up the turn ("65 = 20 + 45 runs"): yellow up to 20, green once it's runs.
  In the second innings the score to beat and the runs still needed are shown large on the players' tiles.
  The caller only says the bowler's bulls ("Outer bull", "Bullseye"), not their other darts or misses.
- **The screen stays on during a game** on a phone or iPad, also when dartvision is opened from the home screen.
  Tap the page once after opening it (browsers need that). It can switch off again in the menu, or after 30 minutes with no darts or taps.
- **Change any announcer sound** (Settings > Announcer sounds): **Change** records over it, swaps its WAV or removes
  it, and **See all** opens every score so you can change just one. **Put the old one back** undoes the last change.
- **The bullseye is shown as BULL and the outer bull as OB** instead of DB and SB: in the turn, the checkout, "Darts it got wrong" and Storage.
- **Record the missing announcer sounds** (Settings > Announcer sounds): each missing call has a **Record** button,
  and one button goes through them all. Say it, play it back, keep it or do it again. Browsers only allow the microphone on a secure page, so recording opens one
  (`https://...:8443`) and the browser warns that it isn't private: that's expected.
- **Darts thrown on each player's tile**, under the average: how many they've thrown in this leg, in every game.
  Misses and bust darts count, Undo takes one off, and it starts again from 0 each leg.
- **Your own announcer sounds** (Settings > Announcer sounds): add WAV files named by what they say (`60.wav`,
  `gameon.wav`, `gameshot.wav` ...) and they're played instead of the computer voice, which still says any call
  you have no clip for. **Settings > Sound** switches between the two, and chooses how each dart is called:
  its score ("Sixty"), its name ("Treble twenty") or not at all. The sounds stay on the computer.
- **Test the scoring** (Settings, under Accuracy): scores the saved test darts again with the version that's
  running. It shows how many come out right, which darts are fixed or broken since the last version tested,
  with their pictures, and how each version did over time. No terminal needed.
- **A permanent test set for improving the scoring** (`recordings/testset/`): every dart it got wrong and a
  few it read right for each score are kept for good, up to 1 GB on top of the 2 GB of recordings. It fills
  itself while you play, and picks up the darts already saved the first time it starts. `record: testset_mb:`
  changes the size.
- **`replay` scores saved darts exactly like a game does.** It had its own copy of the scoring, which missed
  the newer rule for darts outside the double. With no folder given it runs the test set, says which darts are
  fixed or broken compared with the game, and `--save` / `--against` compare two versions or settings.
- **Storage screen** (Settings > Storage): how full the SD card is, and what dartvision has saved on it: throw
  pictures, games, results, calibration and the program itself. Tap one for its files, newest or biggest
  first, and a session for its darts. It only looks: nothing can be deleted there.
- **Every dart is saved with its game**, in `recordings/games/` (one small file per game, never deleted by
  the recordings size limit), so averages, checkout % and 180s can be worked out for past games later.
  Corrected and undone darts are put right in it, including after a win, and games stopped early are kept.
  Games played before this update only have their leg results.
- **"Game shot" is called again after a correction.** Correcting a dart after a win (still a win,
  or taking the win back and then winning again) used to finish silently. Now the win is called again.
- **The version number goes up with every update.** It was stuck on v0.1.1. The last number now counts the
  changes merged to `main` (e.g. v0.1.56), and `python -m dartvision update` notices every one of them
  instead of always saying "You're up to date".
- **Compare cameras** (Settings): all the cameras' pictures laid flat on one board, each camera's double and
  treble rings in its own colour over the real ones, with how far out each camera is in mm. Take the darts
  out first. **Adjust** lines a camera up right there: **Line it up for me** does it from the picture, or drag
  it by its dots or use the arrows. Nothing changes until **Save**, and the old one can be put straight back.
- **Darts it got wrong** can draw that camera's calibration over its picture (**Wires**), and show every
  camera's line to the dart on one board (**All on the board**), so you can see which one sent it wrong.
- **"Darts it got wrong" fills the screen** (Settings) instead of a popup that ran off the top on a laptop.
  The list sits beside the picture on a laptop and under it on a phone, only the list scrolls, the newest
  dart opens straight away, and **Close** is always in view and takes you back to Settings.
- **Better checkout suggestions.** The finish shown under the turn now uses the standard routes players
  learn (e.g. 101 is T20 S9 D16, 82 is Bull D16, 60 is S20 D20, not T18 D3), aiming for the popular
  doubles (D20, D16, D18 ...). It follows the darts left: with two darts 110/107/104/101 go
  T20/T19/T18/T17 then bull, and with one dart on 50 it says bull. When you can't finish with the
  darts left it suggests the set-up shot that leaves a good double, e.g. one dart on 57 shows
  "S17 leaves 40", and a bogey number like 169 shows "T20 T20 S9 leaves 40". Straight-out games get
  straight-out finishes (60 is T20), and nothing is suggested before you've doubled in.
- **New play screen** (phone, laptop / TV page and the app window): the players sit side by side in
  boxes (name, score, average, and "Turn" with this turn's score for the player throwing), three to a
  row on a laptop or TV and two on a phone; the "this turn" line and the separate turn total are gone.
  The suggestion is a big box under the darts: green **CHECKOUT**, yellow **SET UP FOR NEXT TURN**,
  or red for a bust. The app window gets Undo, Miss, Darts out and Menu buttons like the phone page.
- **Every dart is called out**, not just the turn's score: "Treble twenty", "Double sixteen", "Five",
  "Bullseye", "Miss", then the total after the third dart. In every game (cricket and around the
  clock too). A busting or winning dart is covered by "Bust" / "Game shot". A corrected dart is
  called again. Change it with `voice: each_dart:` in `config.yaml`: `segment` (default), `points`
  ("Sixty") or `off`. Each call now carries a fixed sound name (`dart_T20`, `score_140`, ...) so
  recorded announcer clips can be added later.
- **Wiring guide and electronics box** ([hardware/WIRING.md](hardware/WIRING.md)): one 24 V brick runs the
  ring and the Pi 4; the Pi drives the MOSFET from GPIO18 and the cameras plug straight into it. New printed
  box (`ebox.stl`, `ebox_lid.stl`) that sits flat on the back of the board at 12 o'clock, with a honeycomb lid,
  push-fit mounts, the Pi's USB ports out through the side wall and a strain-relieved 24 V pigtail.
- **No more "Player 1" on the start screen.** A new game starts with no players; the list says
  "No players yet" and the Start button reads "Add a player to start" until you add one.
- **The Pi's health in the log.** Every 10 minutes, and straight away when something changes, a
  `health:` line gives the CPU temperature, whether the Pi is slowing itself down or getting too little
  power (`vcgencmd get_throttled` in plain words, e.g. `0x80000` = "since boot: hit the soft temperature
  limit"), CPU speed and use (and how much of it is dartvision), load, memory, free disk and the fan.
- **A more useful log screen** (Settings > Show log): a health card at the top, filters (All, Problems,
  Timing, Health, Other) with counts, the whole log (3000 lines kept, was 300), and **Copy for sharing**
  and **Download**: one text report with the version, computer, settings, health history, a dart-speed
  summary and the log. Settings shows a one-line health summary too.
- The yellow "updated to ..." line is gone from the start screen; it's under the version in Settings
  (and in the log).
- **Accuracy in Settings:** how many darts it read right this session and over all saved darts
  (from the labels made while playing - corrections, typed-in and undone darts; nothing is re-run),
  and **Darts it got wrong**: each one with what every camera saw before and after, and where that
  camera put the tip. `replay` stays a command for tuning on a computer.
- **Recordings take far less space and can't fill the card.** Throw pictures are saved as JPEG (about
  2 MB a dart with 4 cameras, down from about 13 MB as PNG; re-running detection scores the same), and
  the oldest recordings are deleted to stay under 2 GB. **On first start this deletes the oldest
  recordings beyond 2 GB.** New `record:` settings: `save: all | unknown | off`, `format: jpg | png`,
  `max_mb`. `unknown` keeps the darts it couldn't read *and* the ones you correct or undo (a turn's
  darts are held in memory until the darts are pulled). Corrected / undone / unread darts are the
  last to be deleted when the limit is reached.
- **Much less work (and heat) while waiting for a dart.** Only every other camera picture is decoded
  while waiting for a throw, and one in five on the menu. Every picture is used again as soon as
  something moves. The main loop no longer copies all the camera pictures when none of them is new,
  and the phone page's state is refreshed 10 times a second, not 200.
- **Faster again on a Pi:** finding a dart is about 2.5x quicker and a pull-out about 4x. The
  cameras are worked on side by side, each change picture is made once and reused, and only the part
  of the picture around the board is used.
- **The settle wait counts real frames:** a frame now means a new picture from *every* camera, not just
  from any one of them. With 4 cameras the wait had been about a quarter of what it should be, so a
  dart could be looked at before every camera had a still picture of it (reads as "couldn't read that one").
- The `timing:` line gives the reason when a camera couldn't find the dart, and the loop time is the
  typical value, no longer pushed up by the slow pass that did the detection.
- **Pi log fixed:** `journalctl --user -u dartvision` said "No journal files were found" because Pi OS keeps
  its log in memory only. `setup_pi.sh` now keeps the log on disk (capped at 100 MB), and the service
  prints each line straight away. A new `scripts/setup_pi.sh log` shows the log. On a Pi that's already
  set up, run `scripts/setup_pi.sh service` once.
- **Quicker scores on a Raspberry Pi.** The pictures of each throw are saved in the background (eight
  PNGs per dart were holding the score up for a couple of seconds on a Pi), finding the dart is about
  3x faster, and the motion check only shrinks each frame instead of blurring it at full size.
  espeak stays running between calls (`voice: warm: false` to start it each time), and the phone page
  checks for new calls every 0.25 s.
- **Pulling the darts out ends the turn again** when pulling them nudges the board or a camera a pixel or
  the light shifts: it now checks that each dart's own spot looks empty again, not the whole picture.
- **`timing:` lines in the log** for every dart and pull-out: how long the dart was moving, the settle
  wait, finding it in each camera, saving, the main loop and the cameras' real frame rate; and when the
  score is called, how long after the dart landed and whether the Pi or the phone said it.
- Phone / PC calibration fixes: on a wide screen in Safari the point landed away from where you clicked
  (the page's 1.25x zoom upset the position maths) - the page isn't zoomed while calibrating now. 1x
  zoom shows the whole picture (it was cut off at the bottom). A wire point that's out of the
  camera's view can be swapped for any other: **Can't see it**, or tap a point on the little board;
  4 points minimum, more for a better fit. Points on the very edge of the picture are flagged.
- The **Voice** button no longer floats over every screen: it sits on the start and game screens and in Settings.
- The phone page's messages bar is gone: the latest message and the full **Log** are in **Settings**.
- **Settings** screen on the web page: set up cameras, calibrate, test the 180 flash, the version,
  **Restart and update** and **Reboot the Pi**. The start screen only has the game.
- Games are locked until every camera is set up and calibrated (web page and window).
- **Raspberry Pi in one command:** flash Pi OS Lite, `ssh` in, install git, clone, run `scripts/setup_pi.sh`.
  It installs everything (including `libgl1`, which OpenCV needs on Lite) and starts dartvision on boot with
  no screen; the rest is done from the phone / PC page.
- **Set up cameras** from the phone / PC page (what `python -m dartvision setup` does): a picture from every
  camera found, tick the ones to use, turn them board-down, Save - used straight away. `play` now starts
  with no cameras at all, so a brand-new install can be set up from the page.
- Linux: only USB cameras are looked for (a Raspberry Pi 5's own camera / video devices are skipped).
- README: `cd dartVision` (the folder name is case-sensitive on Linux / Pi).
- Calibrate from the phone / iPad / PC web page: **Calibrate cameras** in the menu shows each
  camera's picture; tap the 5 points, zoom in and nudge them with a magnifier, see the wire overlay
  and fit error, Save. It's used straight away without restarting, so a Pi with no screen no longer
  needs VNC. `calibrate --web` (automatic with no screen) serves only the calibration page. `play`
  now starts even when no camera is calibrated yet, so you can calibrate from the phone.
- **Test 180 flash** button on the start screen (window and web page): flashes the light, screen and
  phone and calls the 180, so the light can be checked without throwing one.
- Messages on screen: an info line along the bottom of the window and the phone page shows the
  latest message (warnings yellow, errors red). Tab or a click on it (the Log button on the phone)
  opens the full log - everything that's printed in the terminal, plus errors from background
  threads. A phone tap that hits an error is logged instead of stopping the game.
- Phone page knows when the computer goes away: "dartvision was closed on the computer" on a
  normal quit / Ctrl+C, "Lost connection - retrying" if it crashes or the Wi-Fi drops. It reconnects
  by itself and reloads when dartvision starts again (so it picks up an updated page too).
- Updates itself on `play` start (git installs): fetches main, fast-forwards only when it's safe
  (no local changes, same branch, online), installs new requirements, restarts; goes back to the
  previous version if the new one won't start. `update: auto: false` turns it off. The quit-time
  "install?" question no longer hangs or crashes when there's no keyboard (headless).
- Darts caller: scores are called out loud after each turn ("One hundred and eighty!", "No score",
  "Bust", "Game shot, and the leg!", "Dave, you require 40"). Speaks on the computer (Mac `say`,
  Linux / Pi `espeak-ng`, Windows' own voice; through a Pi's HDMI that's the TV), or on the phone /
  iPad / TV web page: tap **Voice off** at the top right to turn it on there. `voice:` in config.yaml.
- A 180 flashes the screen and the web page, and can flash the halo light (`lights:` in config.yaml:
  a Pi pin driving a MOSFET with dimming, a smart plug / Wi-Fi controller URL, or any command).
- Phone / web page now updates when players or options are changed on the computer (a player added
  in the window didn't show on the phone until something else changed).
- Automated tests (`python -m pytest tests`) for the game rules, start menu and web remote; run in
  GitHub Actions along with the detection and STL checks (the STL check was failing in Actions
  because trimesh's helper packages weren't installed).
- Web scoreboard + remote (phone / iPad / TV): menu, scores, board, tap-to-correct keypad, undo /
  miss / darts out. `play --headless` (automatic on a Pi with no screen) runs with no window.
- No false "no picture" for the first camera while the others are still opening; macOS matmul warnings hidden.
- Start menu: 501 / 301 / 701 (double in / out), Cricket, Around the clock, Count up; first-to-N legs;
  players typed in the window. A won leg stops the game and shows the result; results are saved to
  recordings/results.jsonl.
- Any dart of the turn can be corrected: click it or press 1 / 2 / 3. Cameras hidden while playing (V shows them).
- Pulling darts out one at a time no longer scores an extra dart (a removed dart is recognised because
  the board goes back to how it looked empty). A hand pulling darts doesn't pop up the 'what was it' box.
- R now means "darts are out": ends the turn, moves to the next player and resets.
- Detection rebuilt for low cameras (from the first real game): each camera now gives its line of
  sight through the dart (left-right position in the picture is precise, height isn't) and the lines
  are crossed. Darts that show as several pieces are joined up; blobs that aren't dart-shaped or don't
  reach the board (people moving behind it) are ignored; one camera on its own no longer scores a dart.
  On the recorded game the dart that had to be corrected to 5 now comes out as 5 by itself.
- Correcting a dart (C) opens a box in the game window - no more typing in the terminal. A dart that
  couldn't be read opens the box by itself.
- Score input ignores stray characters, e.g. the 'c' itself landing in the terminal.
- Cameras are remembered by their USB port (macOS: AVFoundation id, Linux: /dev/v4l/by-path), so
  renumbering no longer swaps cameras or picks up the laptop webcam. `setup` shows camera names and
  skips the computer's own camera. macOS needs `pip install -r requirements.txt` again (pyobjc).
- Cameras that stop sending pictures (e.g. a USB hub that browns out) are now noticed and reopened
  automatically instead of freezing silently. Preview shows each camera's real frame rate, and
  "NO PICTURE - reconnecting" while one is stalled.
- Halo v4 hardware: light-only ring with 45° scarf joints (no splice plates), cameras moved into the
  4 legs (2, 4, 8, 10 o'clock, 24 mm above the board face). Synthetic tests now use the v4 camera
  positions (99.3 % exact on 150 darts).
- **Darts well outside the double read as misses.** Out there some cameras only half see the dart and were
  ignored, so two leftover readings could cross on a number (a miss read as 5). Now, when at least three
  cameras point to the same place outside the double, it's a miss, even if some of them weren't sure.
  The wire number ring being knocked by a dart is no longer taken for a dart.

## v0.1.1
- Update checker works without GitHub releases: it reads the version number from the code on `main`
  and downloads the `main` branch, so every pushed fix can be installed with `python -m dartvision update`.

## v0.1.0
- First prototype: camera setup and preview, click calibration, multi-camera dart detection
  (dart-axis line crossing), 501 scoring, throw recording with automatic labelling,
  replay accuracy reports, update checker, synthetic tests, halo v3 3D-print files.
