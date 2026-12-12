# Lyrics feature

Separate Felt feature package: `lyrics`.

It extends Caelestia's existing `Caelestia.Services.Lyrics` singleton. It does
not register a second Lyrics singleton and does not replace whole upstream
files. Its `feature.py` applies hash-managed blocks and exact replacements to
the existing C++ service, its CMake target, `Players.qml`, and the dashboard
`LyricList.qml`.

The native reader uses TagLib's `taglib` pkg-config module. On Arch Linux, the
development package is `taglib`. Install it if CMake reports that the module is
missing, then run `uriel build -w <workspace>`.

The reader looks for timestamped LRC text in `LYRICS`, `LYRICS-*`, or
`SYNCEDLYRICS` metadata fields on a local file URL supplied by MPRIS. It checks
embedded lyrics before the existing external `.lrc` search. Existing LRCLIB
and NetEase fallback behavior is retained.

Untimed plain-text lyric tags are not synchronized by Caelestia's existing
line-timing model, so they fall through to the existing providers. This package
does not implement YouTube subtitle extraction; MPRIS does not expose a
universal subtitle-text interface.
