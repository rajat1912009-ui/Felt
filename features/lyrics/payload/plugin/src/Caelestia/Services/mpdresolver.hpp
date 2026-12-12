
#pragma once

#include <QString>
#include <QUrl>

namespace caelestia::shell::services {

// Returns true if the MPRIS service name or identity belongs to MPD.
[[nodiscard]] bool isMpdPlayer(
    const QString& dbusName,
    const QString& identity,
    const QString& trackId = {}
);


// Queries the running MPD daemon for the current track's local file URL.
// Returns an empty QUrl on connection failure, remote streams, or missing files.
[[nodiscard]] QUrl resolveMpdCurrentTrackUrl();

} // namespace caelestia::shell::services
