# MTG Hunter Forge Bridge

This directory is the installation point for the optional Forge Simulation
Pack.  The main MIT-licensed Python application does not import Forge.  It
starts `mtgh-forge-bridge.jar` as a separate process and exchanges a versioned
JSON document over standard input/output.

The bridge and its pinned Forge distribution are intentionally not committed
to this repository.  Forge is GPL-3.0 and large enough that it must be built
and distributed as a separately licensed Simulation Pack.

Runtime discovery order:

1. `MTGH_FORGE_BRIDGE` environment variable;
2. `engines/forge/mtgh-forge-bridge.jar`;
3. Java from `MTGH_JAVA`, then `java` on `PATH`.

The current Forge build targets Java 17. MTG Hunter checks the runtime before
advertising the engine as available; an older system Java is not used as a
silent fallback. The Simulation Pack carries its own Java 17 runtime and is
discovered without changing system Java or `PATH`.

On Windows the complete pack can be installed without a preinstalled JDK or
Maven:

```powershell
powershell -ExecutionPolicy Bypass -File engines\forge\install.ps1
```

The installer downloads checksum-pinned Temurin JDK 17 and Forge 2.0.16,
builds the dependency-free bridge, and keeps everything below this directory.
It does not change the registry, system Java, or `PATH`. Use `-Force` only when
you intentionally want to replace an existing pack.

## Protocol v1

The process is called as:

```text
java -jar mtgh-forge-bridge.jar request
```

It reads one UTF-8 JSON request from stdin and writes one UTF-8 JSON response
to stdout.  Diagnostic output belongs on stderr.  The request contains:

```json
{
  "protocol": 1,
  "method": "simulate",
  "deck": {
    "id": "deck-id",
    "name": "Deck name",
    "format": "pauper",
    "cards": [
      {"name": "Forest", "quantity": 20, "section": "main", "oracle_id": null}
    ],
    "forge_dck": "[metadata]\\nName=Deck name\\n\\n[Main]\\n20 Forest\\n",
    "export_warnings": []
  },
  "request": {
    "games": 1000,
    "hand_size": 7,
    "turns": 10,
    "seed": 42,
    "opponents": 1,
    "mulligan": "london"
  }
}
```

Successful response:

```json
{
  "protocol": 1,
  "engine_version": "forge-...",
  "coverage": {
    "cards": 75,
    "supported": 75,
    "supported_pct": 100.0,
    "unsupported": []
  },
  "result": {
    "games": 1000,
    "wins_by_turn": {"3": 12.4, "4": 48.1},
    "traces": []
  },
  "warnings": []
}
```

Every unsupported card must be named in `coverage.unsupported`.  The bridge
must never silently treat an unsupported card as a blank card.

`forge_dck` is already normalized by MTG Hunter and is the authoritative input
for Forge.  The structured `cards` array is retained for coverage reporting
and to avoid parsing `.dck` text merely to name unsupported cards.
