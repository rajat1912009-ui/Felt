from __future__ import annotations

from pathlib import Path

from uriel.core.integration import IntegrationContext

FEATURE_ID = "lyrics"
PAYLOAD_ROOT = Path(__file__).resolve().parent / "payload"

PLUGIN_META = {
    "name": "Embedded lyrics",
    "version": "0.1.0",
    "description": "Adds embedded local-audio lyrics to Caelestia's shared Lyrics service.",
    "requires_build": True,
    "config_paths": [],
}

SERVICES = "plugin/src/Caelestia/Services"
LYRICS_HPP = f"{SERVICES}/lyrics.hpp"
LYRICS_CPP = f"{SERVICES}/lyrics.cpp"
MPD_RESOLVER_HPP = f"{SERVICES}/mpdresolver.hpp"
MPD_RESOLVER_CPP = f"{SERVICES}/mpdresolver.cpp"
PLAYERS_QML = "services/Players.qml"
LYRIC_LIST_QML = "modules/dashboard/media/LyricList.qml"
PLUGIN_CMAKE = "plugin/CMakeLists.txt"
SERVICES_CMAKE = f"{SERVICES}/CMakeLists.txt"

PAYLOAD_FILES = (
    MPD_RESOLVER_HPP,
    MPD_RESOLVER_CPP,
)

HELPER_ANCHOR = (
    '[[nodiscard]] bool containsCi(const QString& haystack, const QString& needle) {\n'
    '    return haystack.contains(needle, Qt::CaseInsensitive);\n'
    '}\n'
)

SET_TRACK_BEFORE = '''void Lyrics::setTrack(const QString& artist, const QString& title, const QString& album, qreal duration) {
    const QString a = artist.trimmed();
    const QString t = title.trimmed();

    if (a == m_artist && t == m_title && album == m_album && qFuzzyCompare(duration + 1.0, m_duration + 1.0)) {
        return;
    }

    m_artist = a;
    m_title = t;
    m_album = album;
    m_duration = duration;
    emit trackChanged();

    scheduleLoad();
}'''

SET_TRACK_AFTER = '''void Lyrics::setTrack(
    const QString& artist, const QString& title, const QString& album, qreal duration,
    const QUrl& sourceUrl, const QString& playerDbusName, const QString& playerIdentity) {
    const QString a = artist.trimmed();
    const QString t = title.trimmed();

    if (a == m_artist && t == m_title && album == m_album
        && qFuzzyCompare(duration + 1.0, m_duration + 1.0)
        && sourceUrl == m_sourceUrl
        && playerDbusName == m_playerDbusName
        && playerIdentity == m_playerIdentity) {
        return;
    }

    m_artist = a;
    m_title = t;
    m_album = album;
    m_duration = duration;
    m_sourceUrl = sourceUrl;
    m_playerDbusName = playerDbusName;
    m_playerIdentity = playerIdentity;
    emit trackChanged();

    scheduleLoad();
}'''

LOCAL_SELECTION_BEFORE = '''    } else if (b == LyricsBackend::Local) {
        // For local, the id is the file path. Read directly.
        QFile f(value.id());
        if (f.open(QIODevice::ReadOnly)) {
            const QString text = QString::fromUtf8(f.readAll());
            setLines(parseLrc(text), LyricsBackend::Local);
            setLoading(false);
        } else {
            qCWarning(lcLyrics) << "selectedCandidate: cannot open local file" << value.id();
            setLoading(false);
        }
    }'''

LOCAL_SELECTION_AFTER = '''    } else if (b == LyricsBackend::Local) {
        // A local candidate may be an external LRC file or an audio file with embedded lyrics.
        const auto embeddedLines = parseLrc(readEmbeddedLyrics(value.id()));
        if (!embeddedLines.isEmpty()) {
            setLines(embeddedLines, LyricsBackend::Local);
            setLoading(false);
        } else {
            QFile f(value.id());
            if (f.open(QIODevice::ReadOnly)) {
                const QString text = QString::fromUtf8(f.readAll());
                setLines(parseLrc(text), LyricsBackend::Local);
                setLoading(false);
            } else {
                qCWarning(lcLyrics) << "selectedCandidate: cannot open local file" << value.id();
                setLoading(false);
            }
        }
    }'''

PLAYERS_CONNECTIONS_BEFORE = '''    Connections {
        function onPostTrackChanged(): void {
            root.maybeToastNowPlaying();
        }

        function onTrackTitleChanged(): void {
            root.maybeToastNowPlaying();
        }

        function onTrackArtistChanged(): void {
            root.maybeToastNowPlaying();
        }

        target: root.active
    }'''

PLAYERS_CONNECTIONS_AFTER = '''    Connections {
        function onPostTrackChanged(): void {
            root.maybeToastNowPlaying();
            root.syncLyrics();
        }

        function onTrackTitleChanged(): void {
            root.maybeToastNowPlaying();
            root.syncLyrics();
        }

        function onTrackArtistChanged(): void {
            root.maybeToastNowPlaying();
            root.syncLyrics();
        }

        function onTrackAlbumChanged(): void {
            root.syncLyrics();
        }

        function onLengthChanged(): void {
            root.syncLyrics();
        }

        target: root.active
    }'''


PLAYERS_API = '''    property int lyricsConsumers: 0

    function syncLyrics(force): void {
        if (!force && lyricsConsumers <= 0)
            return;

        const player = root.active;
        if (player && (player.trackArtist || player.trackTitle)) {
            Lyrics.setTrack(
                player.trackArtist,
                player.trackTitle,
                player.trackAlbum,
                player.length,
                player.metadata["xesam:url"] ?? "",
                player.dbusName ?? "",
                player.metadata["mpris:trackid"] ?? player.identity ?? ""
            );
        } else {
            Lyrics.clearTrack();
        }
    }

    function acquireLyrics(): void {
        lyricsConsumers++;
        if (lyricsConsumers === 1)
            syncLyrics(true);
    }

    function releaseLyrics(): void {
        lyricsConsumers = Math.max(0, lyricsConsumers - 1);
    }
'''


EMBEDDED_READER = r'''[[nodiscard]] QString readEmbeddedLyrics(const QString& path) {
    const QByteArray encodedPath = QFile::encodeName(path);
    TagLib::FileRef audioFile(encodedPath.constData());
    if (audioFile.isNull() || !audioFile.file()) {
        return {};
    }

    const TagLib::PropertyMap properties = audioFile.file()->properties();
    QStringList embeddedFields;

    for (auto it = properties.cbegin(); it != properties.cend(); ++it) {
        const std::string encodedKey = it->first.to8Bit(true);
        const QString key = QString::fromUtf8(
            encodedKey.data(), static_cast<qsizetype>(encodedKey.size())
        ).toUpper();

        if (key != u"LYRICS"_s && !key.startsWith(u"LYRICS-"_s) && key != u"SYNCEDLYRICS"_s) {
            continue;
        }

        const std::string encodedValue = it->second.toString(TagLib::String("\n")).to8Bit(true);
        const QString value = QString::fromUtf8(
            encodedValue.data(), static_cast<qsizetype>(encodedValue.size())
        );

        if (!value.trimmed().isEmpty()) {
            embeddedFields.append(value);
        }
    }

    return embeddedFields.join(u'\n');
}
'''

TRY_LOCAL_BODY = '''    QUrl effectiveUrl = m_sourceUrl;
    if (!effectiveUrl.isLocalFile() && isMpdPlayer(m_playerDbusName, m_playerIdentity)) {
        effectiveUrl = resolveMpdCurrentTrackUrl();
    }

    if (effectiveUrl.isLocalFile()) {
        const QString sourcePath = effectiveUrl.toLocalFile();
        const auto embeddedLines = parseLrc(readEmbeddedLyrics(sourcePath));
        if (!embeddedLines.isEmpty()) {
            setLines(embeddedLines, LyricsBackend::Local);
            const LyricCandidate candidate(
                LyricsBackend::Local, sourcePath, m_title, m_artist, m_album, m_duration
            );
            appendCandidates({ candidate });
            m_selected = candidate;
            emit selectedCandidateChanged();
            if (!m_settingFromPrefs) {
                persistTrackPrefs();
            }
            setLoading(false);
            return;
        }
    }

'''


def _read(workspace: Path, relative_path: str) -> str:
    return (workspace / relative_path).read_text(encoding="utf-8")


def _expect_once(workspace: Path, relative_path: str, anchor: str) -> None:
    count = _read(workspace, relative_path).count(anchor)
    if count != 1:
        raise RuntimeError(
            f"{FEATURE_ID}: expected one compatible anchor in {relative_path}, found {count}"
        )


def _validate_payload() -> None:
    missing = [rel for rel in PAYLOAD_FILES if not (PAYLOAD_ROOT / rel).is_file()]
    if missing:
        raise RuntimeError(
            f"{FEATURE_ID}: missing payload files:\n"
            + "\n".join(f"  {PAYLOAD_ROOT / rel}" for rel in missing)
        )


def _validate_upstream(workspace: Path) -> None:
    required = (
        LYRICS_HPP, LYRICS_CPP, PLAYERS_QML, LYRIC_LIST_QML,
        PLUGIN_CMAKE, SERVICES_CMAKE,
    )
    missing = [path for path in required if not (workspace / path).is_file()]
    if missing:
        raise RuntimeError(
            f"{FEATURE_ID}: unsupported Caelestia checkout; missing:\n"
            + "\n".join(f"  {path}" for path in missing)
        )

    anchors = (
        (LYRICS_HPP, "#include <qnetworkreply.h>\n"),
        (LYRICS_HPP, "        const QString& artist, const QString& title, const QString& album = {}, qreal duration = 0.0);"),
        (LYRICS_HPP, "    qreal m_duration = 0.0;\n"),
        (LYRICS_CPP, "#include <qurlquery.h>\n"),
        (LYRICS_CPP, HELPER_ANCHOR),
        (LYRICS_CPP, SET_TRACK_BEFORE),
        (LYRICS_CPP, LOCAL_SELECTION_BEFORE),
        (LYRICS_CPP, "    m_duration = 0.0;\n    emit trackChanged();"),
        (LYRICS_CPP, "    setBackend(LyricsBackend::Local);\n"),
        (PLUGIN_CMAKE, "find_package(PkgConfig REQUIRED)\n"),
        (SERVICES_CMAKE, "lyrics.cpp\n"),
        (SERVICES_CMAKE, "        Qt::Network\n"),
        (PLAYERS_QML, "import Caelestia.I18n\n"),
        (PLAYERS_QML, '    property string lastNowPlayingKey: ""\n'),
        (PLAYERS_QML, '    onActiveChanged: lastNowPlayingKey = ""\n'),
        (PLAYERS_QML, PLAYERS_CONNECTIONS_BEFORE),
        (LYRIC_LIST_QML, '''    // Funny binding hack to make lyrics update
    readonly property var _: {
        const p = Players.active;
        if (p)
            Lyrics.setTrack(p.trackArtist, p.trackTitle, p.trackAlbum, p.length);
        else
            Lyrics.clearTrack();
    }'''),
    )
    for path, anchor in anchors:
        _expect_once(workspace, path, anchor)


def install(workspace: Path, *, state_home: Path | None = None) -> bool:
    workspace = workspace.resolve(strict=True)
    if not workspace.is_dir() or not (workspace / "shell.qml").is_file():
        raise RuntimeError(f"Not a Caelestia workspace: {workspace}")

    _validate_payload()
    _validate_upstream(workspace)
    ctx = IntegrationContext(workspace, FEATURE_ID, state_home=state_home)

    for rel in PAYLOAD_FILES:
        ctx.add_file(PAYLOAD_ROOT / rel, rel)

    ctx.add_block(
        PLUGIN_CMAKE, key="lyrics.taglib-dependency",
        anchor="find_package(PkgConfig REQUIRED)\n",
        body="pkg_check_modules(TagLib IMPORTED_TARGET taglib REQUIRED)\n",
        position="after", comment="#",
    )
    ctx.add_block(
        SERVICES_CMAKE, key="lyrics.mpd-resolver-sources",
        anchor="lyrics.cpp\n",
        body=(
            "        mpdresolver.hpp\n"
            "        mpdresolver.cpp\n"
        ),
        position="after", comment="#",
    )
    ctx.add_block(
        SERVICES_CMAKE, key="lyrics.taglib-link",
        anchor="        Qt::Network\n",
        body="        PkgConfig::TagLib\n",
        position="after", comment="#",
    )
    ctx.add_block(
        LYRICS_CPP, key="lyrics.taglib-includes",
        anchor="#include <qurlquery.h>\n",
        body=(
            '#include "mpdresolver.hpp"\n'
            "#include <qfile.h>\n"
            "#include <string>\n"
            "#include <taglib/fileref.h>\n"
            "#include <taglib/tpropertymap.h>\n"
            "#include <taglib/tstring.h>\n"
        ),
        position="after", comment="//",
    )
    ctx.add_block(
        LYRICS_CPP, key="lyrics.embedded-reader",
        anchor=HELPER_ANCHOR, body=EMBEDDED_READER,
        position="after", comment="//",
    )
    ctx.add_block(
        LYRICS_CPP, key="lyrics.embedded-first",
        anchor="    setBackend(LyricsBackend::Local);\n",
        body=TRY_LOCAL_BODY, position="after", comment="//",
    )

    ctx.add_block(
        LYRICS_HPP, key="lyrics.source-url-include",
        anchor="#include <qnetworkreply.h>\n",
        body="#include <qurl.h>\n", position="after", comment="//",
    )
    ctx.replace_text(
        LYRICS_HPP, key="lyrics.source-url-argument",
        before="        const QString& artist, const QString& title, const QString& album = {}, qreal duration = 0.0);",
        after=(
            "        const QString& artist, const QString& title, const QString& album = {}, "
            "qreal duration = 0.0, const QUrl& sourceUrl = QUrl(), "
            "const QString& playerDbusName = {}, const QString& playerIdentity = {});"
        ),
    )
    ctx.add_block(
        LYRICS_HPP, key="lyrics.source-url-state",
        anchor="    qreal m_duration = 0.0;\n",
        body=(
            "    QUrl m_sourceUrl;\n"
            "    QString m_playerDbusName;\n"
            "    QString m_playerIdentity;\n"
        ),
        position="after", comment="//",
    )

    ctx.replace_text(
        LYRICS_CPP, key="lyrics.set-track-source-url",
        before=SET_TRACK_BEFORE, after=SET_TRACK_AFTER,
    )
    ctx.replace_text(
        LYRICS_CPP, key="lyrics.clear-track-source-url",
        before="    m_duration = 0.0;\n    emit trackChanged();",
        after=(
            "    m_duration = 0.0;\n"
            "    m_sourceUrl = QUrl();\n"
            "    m_playerDbusName.clear();\n"
            "    m_playerIdentity.clear();\n"
            "    emit trackChanged();"
        ),
    )
    ctx.replace_text(
        LYRICS_CPP, key="lyrics.embedded-candidate-selection",
        before=LOCAL_SELECTION_BEFORE, after=LOCAL_SELECTION_AFTER,
    )

    ctx.add_block(
        PLAYERS_QML, key="lyrics.service-import",
        anchor="import Caelestia.I18n\n",
        body="import Caelestia.Services\n", position="after", comment="//",
    )
    ctx.add_block(
        PLAYERS_QML, key="lyrics.consumer-api",
        anchor='    property string lastNowPlayingKey: ""\n',
        body=PLAYERS_API, position="after", comment="//",
    )
    ctx.replace_text(
        PLAYERS_QML, key="lyrics.active-player-sync",
        before='    onActiveChanged: lastNowPlayingKey = ""\n',
        after='''    onActiveChanged: {
        lastNowPlayingKey = "";
        syncLyrics();
    }
''',
    )
    ctx.replace_text(
        PLAYERS_QML, key="lyrics.metadata-sync",
        before=PLAYERS_CONNECTIONS_BEFORE,
        after=PLAYERS_CONNECTIONS_AFTER,
    )
    ctx.replace_text(
        LYRIC_LIST_QML, key="lyrics.dashboard-consumer",
        before='''    // Funny binding hack to make lyrics update
    readonly property var _: {
        const p = Players.active;
        if (p)
            Lyrics.setTrack(p.trackArtist, p.trackTitle, p.trackAlbum, p.length);
        else
            Lyrics.clearTrack();
    }''',
        after=(
            "    Component.onCompleted: Players.acquireLyrics()\n"
            "    Component.onDestruction: Players.releaseLyrics()"
        ),
    )

    ctx.install()
    return True


def verify(workspace: Path, *, state_home: Path | None = None) -> None:
    IntegrationContext(workspace.resolve(), FEATURE_ID, state_home=state_home).verify()


def remove(workspace: Path, *, state_home: Path | None = None) -> None:
    IntegrationContext(workspace.resolve(), FEATURE_ID, state_home=state_home).remove()


uninstall = remove
