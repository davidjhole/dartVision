"""Keeps every dart of every game, so averages, checkout %, 180s and so on can be worked out for
past games. One file per game: recordings/games/game_YYYYmmdd_HHMMSS.json (see Game.record() for
what's in it). The recordings size limit only deletes session_* folders, so these stay.

The whole file is written again each time a turn ends or a win changes, so a correction or an undo
is always in it, and a game cut off by the power is kept up to its last finished turn.
"""
import json
import os
import queue
import threading
import time


class GameLog:
    """Writing (and waiting for the SD card) happens on a background thread, never in the game loop."""

    def __init__(self, folder):
        self.folder = folder
        self.game = self.path = self.started = self._key = None
        self.q = queue.Queue()
        threading.Thread(target=self._writer, daemon=True).start()

    def start(self, game):
        """A new game: it gets its own file, once there's a dart to put in it."""
        self.game, self.path = game, None
        self.started = time.strftime("%Y-%m-%d %H:%M:%S")
        self._key = self._state()

    def _state(self):
        g = self.game
        return (len(g.leg_log), len(g.turn_log), g.leg_winner, tuple(g.turn) if g.leg_winner else None)

    def update(self):
        """Call after anything may have changed: saves if a turn or leg ended, or a win was
        corrected or taken back."""
        if self.game and self._state() != self._key:
            self.save()

    def save(self):
        """Save the game as it is now, including a turn that isn't finished."""
        if not self.game:
            return
        self._key = self._state()
        rec = self.game.record()
        if not self.path:
            if not rec["leg_list"]:
                return                          # nothing thrown yet
            self.path = self._new_path()
        rec = {"format": 1, "started": self.started, "saved": time.strftime("%Y-%m-%d %H:%M:%S"), **rec}
        self.q.put((self.path, json.dumps(rec)))

    def _new_path(self):
        base = os.path.join(self.folder, time.strftime("game_%Y%m%d_%H%M%S"))
        path, n = base + ".json", 2
        while os.path.exists(path):             # a Pi's clock can jump back when it has no internet
            path, n = f"{base}_{n}.json", n + 1
        return path

    def flush(self, timeout=5.0):
        """Wait (up to timeout s) for the last save to be on the disk."""
        t0 = time.time()
        while self.q.unfinished_tasks and time.time() - t0 < timeout:
            time.sleep(0.01)

    def _writer(self):
        while True:
            path, text = self.q.get()
            try:
                os.makedirs(self.folder, exist_ok=True)
                with open(path + ".tmp", "w") as f:
                    f.write(text)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(path + ".tmp", path)     # all or nothing: never a half-written game
            except Exception as e:  # noqa - a full disk mustn't stop the game
                print("couldn't save the game's darts:", e)
            finally:
                self.q.task_done()
