// SPDX-License-Identifier: GPL-3.0-or-later
package mtgh.forgebridge;

import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;

/** Manual compatibility probe for Forge's non-public in-process entry point. */
public final class InProcessProbe {
    private InProcessProbe() {}

    public static void main(String[] args) throws Exception {
        Path decks = Files.createTempDirectory("mtgh-in-process-");
        Files.writeString(decks.resolve("candidate.dck"),
                "[metadata]\nName=Candidate\n\n[Main]\n20 Mountain\n40 Lightning Bolt\n",
                StandardCharsets.UTF_8);
        Files.writeString(decks.resolve("goldfish.dck"),
                "[metadata]\nName=Goldfish\n\n[Main]\n60 Wastes\n",
                StandardCharsets.UTF_8);

        Class<?> guiBase = Class.forName("forge.gui.GuiBase");
        Class<?> guiContract = Class.forName("forge.gui.interfaces.IGuiBase");
        Object desktop = Class.forName("forge.GuiDesktop").getConstructor().newInstance();
        guiBase.getMethod("setInterface", guiContract).invoke(null, desktop);
        Method simulate = Class.forName("forge.view.SimulateMatch")
                .getMethod("simulate", String[].class);
        for (int index = 0; index < 2; index++) {
            long started = System.nanoTime();
            String[] forgeArgs = {
                    "sim", "-d", "candidate.dck", "goldfish.dck",
                    "-D", decks.toString(), "-n", "1", "-f", "Constructed",
                    "-s", String.valueOf(42 + index), "-c", "20", "-q"
            };
            simulate.invoke(null, (Object) forgeArgs);
            System.err.printf("IN_PROCESS_RUN_%d_MS=%d%n", index + 1,
                    (System.nanoTime() - started) / 1_000_000L);
        }
    }
}
