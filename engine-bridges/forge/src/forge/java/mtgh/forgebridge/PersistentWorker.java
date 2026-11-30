// SPDX-License-Identifier: GPL-3.0-or-later
package mtgh.forgebridge;

import forge.GuiDesktop;
import forge.deck.Deck;
import forge.deck.io.DeckSerializer;
import forge.game.Game;
import forge.game.GameEndReason;
import forge.game.GameOutcome;
import forge.game.GameRules;
import forge.game.GameType;
import forge.game.Match;
import forge.game.player.RegisteredPlayer;
import forge.gui.GuiBase;
import forge.model.FModel;
import forge.player.GamePlayerUtil;
import forge.util.MyRandom;

import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.InputStreamReader;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.ArrayList;
import java.util.EnumSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Long-lived Forge process. Card data is initialized exactly once. */
public final class PersistentWorker {
    private static final int PROTOCOL = 1;
    private static final PrintStream WIRE = System.out;

    private PersistentWorker() {}

    public static void main(String[] args) throws Exception {
        System.setProperty("java.awt.headless", "true");
        capture(() -> {
            GuiBase.setInterface(new GuiDesktop());
            FModel.initialize(null, null);
            return null;
        });
        send(Map.of("type", "ready", "protocol", PROTOCOL));
        try (BufferedReader input = new BufferedReader(new InputStreamReader(
                System.in, StandardCharsets.UTF_8))) {
            String line;
            while ((line = input.readLine()) != null) {
                if (line.isBlank()) continue;
                try {
                    Object decoded = Json.parse(line);
                    if (!(decoded instanceof Map)) throw new IllegalArgumentException("request must be an object");
                    @SuppressWarnings("unchecked") Map<String, Object> document = (Map<String, Object>) decoded;
                    send(simulate(document));
                } catch (Throwable error) {
                    send(Map.of(
                            "protocol", PROTOCOL,
                            "error", error.getMessage() == null ? error.getClass().getSimpleName() : error.getMessage()
                    ));
                }
            }
        }
    }

    private static Map<String, Object> simulate(Map<String, Object> document) throws Exception {
        if (number(document.get("protocol"), -1) != PROTOCOL) throw new IllegalArgumentException("unsupported protocol");
        if (!"simulate".equals(text(document.get("method")))) throw new IllegalArgumentException("unsupported method");
        Map<String, Object> deckPayload = object(document, "deck");
        Map<String, Object> options = object(document, "request");
        String dck = text(deckPayload.get("forge_dck"));
        if (dck.isBlank()) throw new IllegalArgumentException("deck.forge_dck is empty");
        String gameTypeName = gameType(text(deckPayload.get("format")));
        GameType gameType = GameType.valueOf(gameTypeName);
        int requested = Math.max(1, Math.min(20000, number(options.get("games"), 1)));
        int gameTimeout = Math.max(5, Math.min(600, number(options.get("game_timeout"), 120)));
        long seed = longNumber(options.get("seed"), System.nanoTime());
        MyRandom.setRandom(new Random(seed));

        Path temporary = Files.createTempDirectory("mtgh-worker-");
        long started = System.nanoTime();
        try {
            Path candidatePath = temporary.resolve("candidate.dck");
            Path opponentPath = temporary.resolve("goldfish.dck");
            Files.writeString(candidatePath, dck, StandardCharsets.UTF_8);
            Files.writeString(opponentPath, passiveDeck(gameTypeName), StandardCharsets.UTF_8);

            Captured<RunResult> captured = capture(() -> runGames(
                    DeckSerializer.fromFile(candidatePath.toFile()),
                    DeckSerializer.fromFile(opponentPath.toFile()),
                    gameType, requested, gameTimeout, seed
            ));
            List<String> unsupported = Main.unsupportedNames(captured.output);
            if (!unsupported.isEmpty()) {
                throw new IllegalArgumentException("Forge does not support these cards: " + String.join(", ", unsupported));
            }
            RunResult run = captured.value;
            int completed = run.wins + run.losses + run.draws;
            Map<String, Object> result = new LinkedHashMap<>();
            result.put("games", requested);
            result.put("games_completed", completed);
            result.put("wins", run.wins);
            result.put("losses", run.losses);
            result.put("draws", run.draws);
            result.put("win_rate", Main.percentage(run.wins, completed));
            result.put("win_rate_ci95", Main.wilson(run.wins, completed));
            result.put("seed", seed);
            result.put("duration_ms", Duration.ofNanos(System.nanoTime() - started).toMillis());
            result.put("game_type", gameTypeName);
            result.put("opponent", "Commander".equals(gameTypeName)
                    ? "goldfish-kozilek-99-wastes" : "goldfish-60-wastes");
            result.put("wins_by_turn", Main.cumulativeWins(run.winningTurns, completed));
            result.put("win_turn_distribution", Main.turnDistribution(run.winningTurns));
            result.put("median_win_turn", Main.median(run.winningTurns));
            result.put("average_win_turn", Main.average(run.winningTurns));
            result.put("end_reasons", run.endReasons);
            result.put("game_records", run.games);
            result.put("traces", List.of());

            Map<String, Object> response = new LinkedHashMap<>();
            response.put("protocol", PROTOCOL);
            response.put("engine_version", forgeVersion());
            response.put("coverage", coverage(deckPayload));
            response.put("result", result);
            response.put("warnings", List.of(
                    "Persistent Forge worker reports each game outcome and turn but not an action trace",
                    "Goldfish opponent is AI-controlled and can still take game actions",
                    "Requested hand_size, turns and mulligan are not enforced yet"
            ));
            return response;
        } finally {
            Main.deleteTree(temporary);
        }
    }

    private static RunResult runGames(
            Deck candidate, Deck opponent, GameType gameType, int games, int gameTimeout,
            long runSeed) {
        if (candidate == null || opponent == null) throw new IllegalArgumentException("Forge could not load a deck");
        GameRules rules = new GameRules(gameType);
        rules.setAppliedVariants(EnumSet.of(gameType));
        rules.setSimTimeout(gameTimeout);
        RunResult result = new RunResult();
        for (int index = 0; index < games; index++) {
            List<RegisteredPlayer> players = new ArrayList<>();
            RegisteredPlayer candidatePlayer = player(candidate, gameType, "Ai(1)-Candidate", 0);
            RegisteredPlayer opponentPlayer = player(opponent, gameType, "Ai(2)-Goldfish", 1);
            players.add(candidatePlayer);
            players.add(opponentPlayer);
            Match match = new Match(rules, players, "MTG Hunter");
            Game game = match.createGame();
            game.setNoGUIUser();
            match.startGame(game);
            GameOutcome outcome = game.getOutcome();
            int turn = outcome.getLastTurnNumber();
            if (outcome.isDraw()) result.draws++;
            else if (outcome.isWinner(candidatePlayer)) {
                result.wins++;
                result.winningTurns.add(turn);
            } else result.losses++;
            String reason = String.valueOf(outcome.getWinCondition());
            result.endReasons.put(reason, result.endReasons.getOrDefault(reason, 0) + 1);
            String gameResult = outcome.isDraw() ? "draw"
                    : outcome.isWinner(candidatePlayer) ? "win" : "loss";
            Map<String, Object> record = new LinkedHashMap<>();
            record.put("index", index + 1);
            record.put("outcome", gameResult);
            record.put("turn", turn);
            record.put("end_reason", reason);
            record.put("trace_available", false);
            record.put("replay", Map.of("seed", runSeed, "game_index", index + 1));
            result.games.add(record);
            send(Map.of(
                    "type", "progress", "completed", index + 1, "games", games,
                    "wins", result.wins, "losses", result.losses, "draws", result.draws,
                    "turn", turn, "outcome", gameResult, "end_reason", reason
            ));
            if (!game.isGameOver()) game.setGameOver(GameEndReason.Draw);
        }
        return result;
    }

    private static RegisteredPlayer player(Deck deck, GameType type, String name, int index) {
        RegisteredPlayer player = type == GameType.Commander
                ? RegisteredPlayer.forCommander(deck) : new RegisteredPlayer(deck);
        player.setPlayer(GamePlayerUtil.createAiPlayer(name, index));
        return player;
    }

    private static String gameType(String value) {
        String format = value == null ? "" : value.strip().toLowerCase();
        if ("commander".equals(format) || "edh".equals(format)) return "Commander";
        if (format.isEmpty() || List.of("constructed", "standard", "pioneer", "modern",
                "legacy", "vintage", "pauper").contains(format)) return "Constructed";
        throw new IllegalArgumentException("Forge goldfish does not support deck format: " + value);
    }

    private static String passiveDeck(String type) {
        if ("Commander".equals(type)) return "[metadata]\nName=Goldfish\nDeck Type=Commander\n\n"
                + "[Commander]\n1 Kozilek, the Great Distortion\n\n[Main]\n99 Wastes\n";
        return "[metadata]\nName=Goldfish\n\n[Main]\n60 Wastes\n";
    }

    private static String forgeVersion() {
        String classPath = System.getProperty("java.class.path", "");
        Matcher version = Pattern.compile(
                "forge-gui-desktop-([0-9]+(?:\\.[0-9]+)+)").matcher(classPath);
        return version.find() ? "forge-" + version.group(1) : "forge-worker";
    }

    private static Map<String, Object> coverage(Map<String, Object> deck) {
        int cards = 0;
        Object rows = deck.get("cards");
        if (rows instanceof List) for (Object row : (List<?>) rows) {
            if (row instanceof Map) cards += number(((Map<?, ?>) row).get("quantity"), 0);
        }
        return Map.of("cards", cards, "supported", cards,
                "supported_pct", cards == 0 ? 0.0 : 100.0, "unsupported", List.of());
    }

    private static <T> Captured<T> capture(ThrowingSupplier<T> action) throws Exception {
        PrintStream oldOut = System.out;
        PrintStream oldErr = System.err;
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        try (PrintStream log = new PrintStream(bytes, true, StandardCharsets.UTF_8)) {
            System.setOut(log);
            System.setErr(log);
            return new Captured<>(action.get(), bytes.toString(StandardCharsets.UTF_8));
        } finally {
            System.setOut(oldOut);
            System.setErr(oldErr);
        }
    }

    private static void send(Map<String, Object> document) {
        synchronized (WIRE) {
            WIRE.println(Json.stringify(document));
            WIRE.flush();
        }
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> object(Map<String, Object> source, String key) {
        Object value = source.get(key);
        if (!(value instanceof Map)) throw new IllegalArgumentException(key + " must be an object");
        return (Map<String, Object>) value;
    }

    private static int number(Object value, int fallback) {
        return value instanceof Number ? ((Number) value).intValue() : fallback;
    }

    private static long longNumber(Object value, long fallback) {
        return value instanceof Number ? ((Number) value).longValue() : fallback;
    }

    private static String text(Object value) { return value == null ? "" : String.valueOf(value); }

    private interface ThrowingSupplier<T> { T get() throws Exception; }
    private record Captured<T>(T value, String output) {}

    private static final class RunResult {
        int wins;
        int losses;
        int draws;
        final List<Integer> winningTurns = new ArrayList<>();
        final Map<String, Integer> endReasons = new LinkedHashMap<>();
        final List<Map<String, Object>> games = new ArrayList<>();
    }
}
