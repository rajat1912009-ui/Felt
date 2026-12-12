#include "mpdresolver.hpp"

#include <QByteArray>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QIODevice>
#include <QLocalSocket>
#include <QRegularExpression>
#include <QStandardPaths>
#include <QTcpSocket>
#include <QTextStream>
#include <QtGlobal>

namespace caelestia::shell::services {

namespace {

using namespace Qt::StringLiterals;

constexpr int kMpdTimeoutMs = 300;
constexpr quint16 kDefaultMpdPort = 6600;

struct MpdConfig {
    QString musicDirectory;
    QString bindAddress;
    quint16 port = kDefaultMpdPort;
    bool hasPort = false;
};

QString expandUserPath(QString path) {
    if (path.startsWith(u"~/"_s)) {
        path = QDir::homePath() + path.mid(1);
    } else if (path == u"~"_s) {
        path = QDir::homePath();
    }
    path.replace(u"$HOME"_s, QDir::homePath());
    return QDir::cleanPath(path);
}

MpdConfig readMpdConfig() {
    MpdConfig cfg;

    QStringList candidates;
    const QString xdgConfig = qEnvironmentVariable("XDG_CONFIG_HOME");
    if (!xdgConfig.isEmpty()) {
        candidates.append(QDir(xdgConfig).filePath(u"mpd/mpd.conf"_s));
    }
    candidates.append(QDir::home().filePath(u".config/mpd/mpd.conf"_s));
    candidates.append(QDir::home().filePath(u".mpdconf"_s));
    candidates.append(u"/etc/mpd.conf"_s);

    static const QRegularExpression kSettingRe(
        uR"re(^\s*([a-z_]+)\s+"([^"]*)"\s*(?:#.*)?$)re"_s
    );

    for (const QString& candidate : candidates) {
        QFile file(candidate);
        if (!file.open(QIODevice::ReadOnly | QIODevice::Text)) {
            continue;
        }

        QTextStream in(&file);
        while (!in.atEnd()) {
            const QString line = in.readLine().trimmed();
            if (line.isEmpty() || line.startsWith(u'#')) {
                continue;
            }

            const QRegularExpressionMatch match = kSettingRe.match(line);
            if (!match.hasMatch()) {
                continue;
            }

            const QString key = match.captured(1);
            const QString value = match.captured(2);

            if (key == u"music_directory"_s && cfg.musicDirectory.isEmpty()) {
                cfg.musicDirectory = expandUserPath(value);
            } else if (key == u"bind_to_address"_s && cfg.bindAddress.isEmpty()) {
                cfg.bindAddress = value;
            } else if (key == u"port"_s && !cfg.hasPort) {
                bool ok = false;
                const uint parsed = value.toUInt(&ok);
                if (ok && parsed > 0 && parsed <= 65535) {
                    cfg.port = static_cast<quint16>(parsed);
                    cfg.hasPort = true;
                }
            }
        }
        break;
    }

    return cfg;
}

bool readLineFromDevice(QIODevice& dev, QByteArray& out) {
    while (!dev.canReadLine()) {
        if (!dev.waitForReadyRead(kMpdTimeoutMs)) {
            return false;
        }
    }
    out = dev.readLine();
    return true;
}

bool sendCommandAndReadResponse(
    QIODevice& dev,
    const QByteArray& command,
    QList<QByteArray>& lines
) {
    lines.clear();
    if (dev.write(command) != command.size()) {
        return false;
    }

    if (auto* tcp = qobject_cast<QTcpSocket*>(&dev)) {
        tcp->waitForBytesWritten(kMpdTimeoutMs);
    } else if (auto* local = qobject_cast<QLocalSocket*>(&dev)) {
        local->waitForBytesWritten(kMpdTimeoutMs);
    }

    QByteArray line;
    while (readLineFromDevice(dev, line)) {
        if (line.startsWith("OK")) {
            return true;
        }
        if (line.startsWith("ACK")) {
            return false;
        }
        lines.append(line.trimmed());
    }
    return false;
}

QByteArray escapeMpdArg(const QString& value) {
    QString escaped = value;
    escaped.replace(u'\\', uR"(\\)"_s);
    escaped.replace(u'"', uR"(\")"_s);
    return escaped.toUtf8();
}

bool queryMpdSession(
    QIODevice& dev,
    const QString& password,
    bool isLocalSocket,
    QString& outFile,
    QString& inOutMusicDir
) {
    QByteArray greeting;
    if (!readLineFromDevice(dev, greeting) || !greeting.startsWith("OK MPD")) {
        return false;
    }

    QList<QByteArray> lines;
    if (!password.isEmpty()) {
        const QByteArray cmd = "password \"" + escapeMpdArg(password) + "\"\n";
        if (!sendCommandAndReadResponse(dev, cmd, lines)) {
            return false;
        }
    }

    if (!sendCommandAndReadResponse(dev, "currentsong\n", lines)) {
        return false;
    }

    for (const QByteArray& line : lines) {
        if (line.startsWith("file: ")) {
            outFile = QString::fromUtf8(line.mid(6));
            break;
        }
    }

    if (inOutMusicDir.isEmpty() && isLocalSocket) {
        if (sendCommandAndReadResponse(dev, "config\n", lines)) {
            for (const QByteArray& line : lines) {
                if (line.startsWith("music_directory: ")) {
                    inOutMusicDir = expandUserPath(QString::fromUtf8(line.mid(17)));
                    break;
                }
            }
        }
    }

    dev.write("close\n");
    return !outFile.isEmpty();
}

} // namespace

bool isMpdPlayer(const QString& dbusName, const QString& identity) {
    if (identity.startsWith(u"/org/mpd/"_s, Qt::CaseInsensitive)) {
        return true;
    }

    const QString lowerDbus = dbusName.toLower();
    if (lowerDbus == u"org.mpris.mediaplayer2.mpd"_s
        || lowerDbus.startsWith(u"org.mpris.mediaplayer2.mpd."_s)
        || lowerDbus == u"mpd"_s
        || lowerDbus.startsWith(u"mpd."_s)) {
        return true;
    }

    const QString lowerId = identity.toLower();
    return lowerId == u"mpd"_s || lowerId.contains(u"music player daemon"_s);
}

QUrl resolveMpdCurrentTrackUrl() {
    MpdConfig cfg = readMpdConfig();

    QString password;
    QString host = qEnvironmentVariable("MPD_HOST");
    if (!host.isEmpty()) {
        const qsizetype atIdx = host.indexOf(u'@');
        if (atIdx > 0) {
            password = host.left(atIdx);
            host = host.mid(atIdx + 1);
        }
    } else if (!cfg.bindAddress.isEmpty()) {
        host = cfg.bindAddress;
    }

    quint16 port = cfg.port;
    const QString envPort = qEnvironmentVariable("MPD_PORT");
    if (!envPort.isEmpty()) {
        bool ok = false;
        const uint parsed = envPort.toUInt(&ok);
        if (ok && parsed > 0 && parsed <= 65535) {
            port = static_cast<quint16>(parsed);
        }
    }

    QString relFile;
    bool queried = false;

    // Normalize wildcard bind addresses from mpd.conf.
    if (host == u"any"_s || host == u"0.0.0.0"_s || host == u"::"_s) {
        host = u"127.0.0.1"_s;
    }

    // 1. Try Unix socket if explicitly configured, or XDG_RUNTIME_DIR default when no host is set.
    QString socketPath;
    if (host.startsWith(u'/') || host.startsWith(u"~/"_s)) {
        socketPath = expandUserPath(host);
    } else if (host.isEmpty()) {
        const QString runtimeDir = QStandardPaths::writableLocation(QStandardPaths::RuntimeLocation);
        if (!runtimeDir.isEmpty()) {
            const QString candidate = QDir(runtimeDir).filePath(u"mpd/socket"_s);
            if (QFileInfo::exists(candidate)) {
                socketPath = candidate;
            }
        }
    }

    if (!socketPath.isEmpty()) {
        QLocalSocket local;
        local.connectToServer(socketPath);
        if (local.waitForConnected(kMpdTimeoutMs)) {
            queried = queryMpdSession(local, password, true, relFile, cfg.musicDirectory);
            local.disconnectFromServer();
        }
    }

    // 2. Fall back to TCP (matches 127.0.0.1:6600).
    if (!queried && socketPath.isEmpty()) {
        const QString tcpHost = host.isEmpty() ? u"127.0.0.1"_s : host;
        QTcpSocket tcp;
        tcp.connectToHost(tcpHost, port);
        if (tcp.waitForConnected(kMpdTimeoutMs)) {
            queried = queryMpdSession(tcp, password, false, relFile, cfg.musicDirectory);
            tcp.disconnectFromHost();
        }
    }

    if (!queried || relFile.isEmpty() || relFile.contains(u"://"_s)) {
        return {};
    }

    QString absPath;
    if (QFileInfo(relFile).isAbsolute()) {
        absPath = relFile;
    } else {
        if (cfg.musicDirectory.isEmpty()) {
            return {};
        }
        absPath = QDir(cfg.musicDirectory).filePath(relFile);
    }

    const QFileInfo info(absPath);
    if (!info.exists() || !info.isFile()) {
        return {};
    }

    return QUrl::fromLocalFile(info.absoluteFilePath());
}

} // namespace caelestia::shell::services
