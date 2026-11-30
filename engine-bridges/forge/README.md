# MTG Hunter Forge Bridge

This GPL-3.0-or-later component adapts MTG Hunter protocol v1 to Forge's
official headless `sim` command. It deliberately runs out of process from the
MIT-licensed Python application.

Requirements for a source build: JDK 17 or newer. Build with:

```powershell
.\engine-bridges\forge\build.ps1 -JavaHome C:\path\to\jdk-17
```

Pass `-ForgeJar C:\path\to\forge-gui-desktop-...jar` to include the optional
persistent worker. The Simulation Pack installer does this automatically.

At runtime set `MTGH_FORGE_JAR` to the desktop Forge jar. The bridge uses the
same Java runtime that launched it, so a Simulation Pack can carry a private
runtime without modifying system Java or `PATH`.

The bridge executes real Forge rules against a Wastes goldfish deck and
reports wins, losses, draws, run time, exact winning-turn distribution, median
winning turn, and the cumulative win curve. When the persistent worker is
present, Forge card data is loaded once, each completed game is streamed to the
UI, and a running calculation can be stopped. Older bridge jars continue to
work through the one-shot CLI adapter. Forge does not expose an action trace in
either mode, so that field remains empty with an explicit warning.

`InProcessProbe` is a manual compatibility benchmark for Forge's non-public
Java entry point. It is intentionally not part of the normal test suite: it
requires a locally installed Forge distribution and runs two real games.

Forge is not bundled here. Obtain it from the
[official Forge releases](https://github.com/Card-Forge/forge/releases) and
review its GPL-3.0 license before redistribution.
