"""Optional Game Music Emu backend for user-supplied NSF and NSFe programs."""

import ctypes as ct
from ctypes.util import find_library
from functools import lru_cache
import os
from pathlib import Path
import sys

import numpy as np

from .parser import Song

NATIVE_EXTENSIONS = (".nsf", ".nsfe")


class _Info(ct.Structure):
    # Stable prefix of gme_info_t: 16 integers followed by metadata pointers.
    _fields_ = [
        ("length", ct.c_int), ("intro", ct.c_int), ("loop", ct.c_int),
        ("play_length", ct.c_int), ("reserved", ct.c_int * 12),
        ("system", ct.c_char_p), ("game", ct.c_char_p),
        ("song", ct.c_char_p), ("author", ct.c_char_p),
    ]


@lru_cache(maxsize=1)
def _library() -> ct.CDLL:
    filename = {"win32": "gme.dll", "darwin": "libgme.dylib"}.get(sys.platform, "libgme.so")
    private = Path.home() / ".nesaudio" / "lib" / filename
    path = os.getenv("NESAUDIO_GME") or (str(private) if private.is_file() else find_library("gme"))
    if not path:
        raise RuntimeError("NSF/NSFe needs Game Music Emu. Install libgme or set NESAUDIO_GME.")
    try:
        lib = ct.CDLL(path)
        handle, number, error = ct.c_void_p, ct.c_int, ct.c_char_p
        info = ct.POINTER(_Info)
        signatures = {
            "gme_open_data": (error, ct.c_char_p, ct.c_long, ct.POINTER(handle), number),
            "gme_delete": (None, handle),
            "gme_track_count": (number, handle),
            "gme_track_info": (error, handle, ct.POINTER(info), number),
            "gme_free_info": (None, info),
            "gme_start_track": (error, handle, number),
            "gme_play": (error, handle, number, ct.POINTER(ct.c_short)),
            "gme_seek": (error, handle, number),
            "gme_set_tempo": (None, handle, ct.c_double),
            "gme_mute_voices": (None, handle, number),
            "gme_enable_accuracy": (None, handle, number),
            "gme_ignore_silence": (None, handle, number),
        }
        for name, signature in signatures.items():
            fn = getattr(lib, name)
            fn.restype, fn.argtypes = signature[0], list(signature[1:])
        return lib
    except (AttributeError, OSError) as exc:
        raise RuntimeError(f"Cannot load Game Music Emu at {path}: {exc}") from exc


def _check(message: bytes | None) -> None:
    if message:
        raise ValueError(message.decode("utf-8", "replace"))


class NativeTrack:
    """One emulator instance. Public track numbers start at 1."""

    def __init__(self, path: Path, sample_rate: int, track: int = 1):
        raw = path.read_bytes()
        if not raw.startswith((b"NESM\x1a", b"NSFE")):
            raise ValueError("Not an NSF or NSFe file")
        self.lib = _library()
        self.handle = ct.c_void_p()
        _check(self.lib.gme_open_data(raw, len(raw), ct.byref(self.handle), sample_rate))
        self.count = int(self.lib.gme_track_count(self.handle))
        if not 1 <= track <= self.count:
            raise ValueError(f"Choose a track in 1..{self.count}")
        self.track = track
        info = ct.POINTER(_Info)()
        _check(self.lib.gme_track_info(self.handle, ct.byref(info), track - 1))
        try:
            details = info.contents
            title = (details.song or details.game or b"").decode("utf-8", "replace")
            author = (details.author or b"Unknown").decode("utf-8", "replace")
            self.song = Song(
                title=title or path.stem, composer=author, genre=path.suffix[1:].upper(),
                duration=(details.play_length if details.play_length > 0 else 150000) / 1000,
            )
        finally:
            self.lib.gme_free_info(info)
        self.lib.gme_enable_accuracy(self.handle, 1)
        self.lib.gme_ignore_silence(self.handle, 1)
        self.start(1.0)

    def start(self, speed: float) -> None:
        _check(self.lib.gme_start_track(self.handle, self.track - 1))
        self.lib.gme_set_tempo(self.handle, speed)
        self._mute_mask = -1

    def seek(self, seconds: float, speed: float) -> None:
        self.start(speed)
        if seconds:
            _check(self.lib.gme_seek(self.handle, round(seconds * 1000)))

    def render(self, frames: int, muted: int) -> np.ndarray:
        if muted != self._mute_mask:
            self.lib.gme_mute_voices(self.handle, muted)
            self._mute_mask = muted
        samples = np.empty((frames, 2), dtype=np.int16)
        _check(self.lib.gme_play(
            self.handle, 2 * frames, samples.ctypes.data_as(ct.POINTER(ct.c_short))
        ))
        return samples.astype(np.float32) / 32768.0

    def close(self) -> None:
        if getattr(self, "handle", None):
            self.lib.gme_delete(self.handle)
            self.handle = ct.c_void_p()

    def __del__(self):
        self.close()
