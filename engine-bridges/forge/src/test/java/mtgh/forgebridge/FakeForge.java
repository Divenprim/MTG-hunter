// SPDX-License-Identifier: GPL-3.0-or-later
package mtgh.forgebridge;

/** Process fixture that mimics the small portion of Forge CLI output we parse. */
public final class FakeForge {
    private FakeForge() {}

    public static void main(String[] args) {
        System.out.println("Simulation mode");
        System.out.println("Game Outcome: Turn 4");
        System.out.println("Game Result: Game 1 ended in 12 ms. Ai(1)-Candidate has won!");
        System.out.println("Game Outcome: Turn 7");
        System.out.println("Game Result: Game 2 ended in 8 ms. Ai(2)-MTG Hunter Goldfish has won!");
        System.out.println("Game Outcome: Turn 10");
        System.out.println("Game Result: Game 3 ended in a Draw! Took 120000 ms.");
    }
}
