# Felt Notes feature

This package ports the supplied self-contained Notes tab into the Felt/Uriel
feature lifecycle.

## Adds

- A Notes tab in the Caelestia dashboard.
- A Nexus page under Background elements with the persistent storage location
  and an action to open that folder.
- Dashboard keyboard focus while the dashboard is open, so the title and
  Markdown editor receive keyboard input.

## Storage

Notes are stored as individual Markdown files under:

`$XDG_STATE_HOME/caelestia/notes/`

When `XDG_STATE_HOME` is unset, this resolves to `~/.local/state/caelestia/notes/`.
The legacy `notes_tab.json` migration is retained. Removing the feature removes
only its workspace payload and ledger-managed registrations. It does not delete
Markdown notes or the legacy backup.

## Upstream adaptation

- Material palette properties use current Caelestia names without the old `m3`
  prefix.
- `Paths.state` is used directly because current upstream exposes it as a plain
  filesystem path string.
- Dashboard and keyboard-focus edits are tracked through `IntegrationContext`.
- Nexus registration uses `uriel.core.nexus.register_background_page`; it does
  not ship or patch a private copy of the shared Nexus background page.
- Dashboard blocks are siblings of the dashboard feature's extension blocks.
  No managed block is nested inside another feature's block.

## Installation

From the Felt repository, place this directory at `features/notes/`, then use
Uriel's normal feature lifecycle:

```fish
uriel plugin install notes -w <workspace>
uriel plugin verify notes -w <workspace>
```

Removal preserves note data:

```fish
uriel plugin remove notes -w <workspace>
```

No build is required. Runtime/QML testing is intentionally left to the user.

## License

The supplied Notes implementation declares GPL-3.0. This port retains that
license designation; preserve the upstream license and attribution when
redistributing it.
