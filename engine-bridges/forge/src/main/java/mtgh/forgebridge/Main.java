// SPDX-License-Identifier: GPL-3.0-or-later
package mtgh.forgebridge;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.time.Duration;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.TreeMap;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** JSON protocol adapter around Forge's official headless simulation command. */
public final class Main {
    private static final int PROTOCOL = 1;
    private static final Pattern RESULT = Pattern.compile(
            "Game Result: Game \\d+ (?:ended in a Draw|ended in \\d+ ms\\. (.+?) has won!)",
            Pattern.CASE_INSENSITIVE);
    private static final Pattern UNSUPPORTED = Pattern.compile(
            "An unsupported card was requested: \\\"(.+?)\\\"", Pattern.CASE_INSENSITIVE);
    private static final Pattern TURN = Pattern.compile(
            "Game Outcome: Turn (\\d+)", Pattern.CASE_INSENSITIVE);

    private Main() {}

    public static void main(String[] args) {
        try {
            if (args.length != 1 || !"request".equals(args[0])) throw new BridgeException("usage: request");
            Object decoded = Json.parse(new String(System.in.readAllBytes(), StandardCharsets.UTF_8));
            if (!(decoded instanceof Map)) throw new BridgeException("request must be a JSON object");
            @SuppressWarnings("unchecked") Map<String, Object> request = (Map<String, Object>) decoded;
            emit(handle(request));
        } catch (Exception ex) {
            Map<String, Object> response = base();
            response.put("error", ex.getMessage() == null ? ex.getClass().getSimpleName() : ex.getMessage());
            emit(response);
        }
    }

    private static Map<String, Object> handle(Map<String, Object> document) throws Exception {
        if (integer(document.get("protocol"), -1) != PROTOCOL) throw new BridgeException("unsupported protocol");
        Path forge = locateForge();
        String method = text(document.get("method"));
        if ("probe".equals(method)) {
            Map<String, Object> response = base();
            response.put("engine_version", forgeVersion(forge));
            response.put("available", true);
            return response;
        }
        if (!"simulate".equals(method)) throw new BridgeException("unsupported method: " + method);
        return simulate(document, forge);
    }

    private static Map<String, Object> simulate(Map<String, Object> document, Path forge) throws Exception {
        Map<String, Object> deck = object(document, "deck");
        Map<String, Object> options = object(document, "request");
        String dck = text(deck.get("forge_dck"));
        if (dck.isBlank()) throw new BridgeException("deck.forge_dck is empty");

        int games = Math.max(1, Math.min(20000, integer(options.get("games"), 1)));
        long seed = longNumber(options.get("seed"), System.nanoTime());
        String format = forgeGameType(text(deck.get("format")));
        int gameTimeout = Math.max(5, Math.min(600, integer(options.get("game_timeout"), 120)));
        long processTimeout = Math.max(30L, Math.min(86400L, (long) gameTimeout * games + 30L));

        Path temporary = Files.createTempDirectory("mtgh-forge-");
        long started = System.nanoTime();
        try {
            Files.writeString(temporary.resolve("candidate.dck"), dck, StandardCharsets.UTF_8,
                    StandardOpenOption.CREATE, StandardOpenOption.TRUNCATE_EXISTING);
            Files.writeString(temporary.resolve("goldfish.dck"), passiveDeck(format), StandardCharsets.UTF_8,
                    StandardOpenOption.CREATE, StandardOpenOption.TRUNCATE_EXISTING);

            List<String> command = new ArrayList<>();
            command.add(javaExecutable().toString());
            command.add("-Djava.awt.headless=true");
            command.add("-jar"); command.add(forge.toString());
            command.add("sim");
            command.add("-d"); command.add("candidate.dck"); command.add("goldfish.dck");
            command.add("-D"); command.add(temporary.toString());
            command.add("-n"); command.add(String.valueOf(games));
            command.add("-f"); command.add(format);
            command.add("-s"); command.add(String.valueOf(seed));
            command.add("-c"); command.add(String.valueOf(gameTimeout));
            command.add("-q");

            Process process = new ProcessBuilder(command)
                    .directory(forge.getParent().toFile())
                    .redirectErrorStream(true)
                    .start();
            boolean completed = process.waitFor(processTimeout, TimeUnit.SECONDS);
            if (!completed) {
                process.destroyForcibly();
                throw new BridgeException("Forge timed out after " + processTimeout + " seconds");
            }
            String output = new String(process.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
            if (process.exitValue() != 0) throw new BridgeException("Forge exited with code " + process.exitValue() + ": " + tail(output));
            if (output.contains("Could not load deck") || output.contains("No deck found")) {
                throw new BridgeException("Forge could not load the exported deck: " + tail(output));
            }
            List<String> unsupported = matches(UNSUPPORTED, output);
            if (!unsupported.isEmpty()) {
                throw new BridgeException("Forge does not support these cards: " + String.join(", ", unsupported));
            }

            List<Integer> observedTurns = integerMatches(TURN, output);
            List<Integer> winningTurns = new ArrayList<>();
            List<Map<String, Object>> gameRecords = new ArrayList<>();
            int wins = 0, losses = 0, draws = 0, gameIndex = 0;
            Matcher matcher = RESULT.matcher(output);
            while (matcher.find()) {
                String winner = matcher.group(1);
                String outcome;
                if (winner == null) {
                    draws++;
                    outcome = "draw";
                }
                else if (winner.startsWith("Ai(1)-")) {
                    wins++;
                    outcome = "win";
                    if (gameIndex < observedTurns.size()) winningTurns.add(observedTurns.get(gameIndex));
                }
                else {
                    losses++;
                    outcome = "loss";
                }
                Map<String, Object> record = new LinkedHashMap<>();
                record.put("index", gameIndex + 1);
                record.put("outcome", outcome);
                record.put("turn", gameIndex < observedTurns.size() ? observedTurns.get(gameIndex) : null);
                record.put("end_reason", null);
                record.put("trace_available", false);
                record.put("replay", Map.of("seed", seed, "game_index", gameIndex + 1));
                gameRecords.add(record);
                gameIndex++;
            }
            int completedGames = wins + losses + draws;
            if (completedGames == 0) throw new BridgeException("Forge returned no game results: " + tail(output));

            Map<String, Object> result = new LinkedHashMap<>();
            result.put("games", games);
            result.put("games_completed", completedGames);
            result.put("wins", wins);
            result.put("losses", losses);
            result.put("draws", draws);
            result.put("win_rate", percentage(wins, completedGames));
            result.put("win_rate_ci95", wilson(wins, completedGames));
            result.put("seed", seed);
            result.put("duration_ms", Duration.ofNanos(System.nanoTime() - started).toMillis());
            result.put("game_type", format);
            result.put("opponent", "Commander".equals(format)
                    ? "goldfish-kozilek-99-wastes" : "goldfish-60-wastes");
            result.put("wins_by_turn", cumulativeWins(winningTurns, completedGames));
            result.put("win_turn_distribution", turnDistribution(winningTurns));
            result.put("median_win_turn", median(winningTurns));
            result.put("average_win_turn", average(winningTurns));
            result.put("game_records", gameRecords);
            result.put("traces", List.of());

            Map<String, Object> coverage = coverage(deck);
            Map<String, Object> response = base();
            response.put("engine_version", forgeVersion(forge));
            response.put("coverage", coverage);
            response.put("result", result);
            response.put("warnings", warnings(options, deck, format));
            return response;
        } finally {
            deleteTree(temporary);
        }
    }

    private static Map<String, Object> coverage(Map<String, Object> deck) {
        int cards = 0;
        Object rows = deck.get("cards");
        if (rows instanceof List) {
            for (Object row : (List<?>) rows) {
                if (row instanceof Map) cards += integer(((Map<?, ?>) row).get("quantity"), 0);
            }
        }
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("cards", cards);
        result.put("supported", cards);
        result.put("supported_pct", cards == 0 ? 0.0 : 100.0);
        result.put("unsupported", List.of());
        return result;
    }

    private static List<String> warnings(Map<String, Object> options, Map<String, Object> deck, String gameType) {
        List<String> result = new ArrayList<>();
        result.add("Forge CLI reports the winning turn but not an action trace");
        result.add("Goldfish opponent is an AI-controlled " + ("Commander".equals(gameType)
                ? "Kozilek plus 99 Wastes deck" : "60 Wastes deck") + " and can still take game actions");
        result.add("Requested hand_size, turns and mulligan are not enforced by the Forge CLI adapter");
        if (integer(options.get("opponents"), 1) != 1) result.add("Forge CLI goldfish currently supports exactly one opponent");
        result.addAll(strings(deck.get("export_warnings")));
        return result;
    }

    private static Path locateForge() throws BridgeException {
        String configured = System.getenv("MTGH_FORGE_JAR");
        if (configured == null || configured.isBlank()) configured = System.getProperty("mtgh.forge.jar", "");
        Path bridge;
        try {
            bridge = Path.of(Main.class.getProtectionDomain().getCodeSource().getLocation().toURI()).toAbsolutePath();
        } catch (Exception ex) {
            throw new BridgeException("cannot locate bridge jar: " + ex.getMessage());
        }
        List<Path> candidates = new ArrayList<>();
        if (!configured.isBlank()) candidates.add(Path.of(configured));
        Path parent = Files.isDirectory(bridge) ? bridge : bridge.getParent();
        if (parent != null) {
            candidates.add(parent.resolve("forge.jar"));
            candidates.add(parent.resolve("forge").resolve("forge.jar"));
            Path distribution = parent.resolve("forge");
            if (Files.isDirectory(distribution)) {
                try (var jars = Files.newDirectoryStream(distribution, "forge-gui-desktop-*-jar-with-dependencies.jar")) {
                    for (Path jar : jars) candidates.add(jar);
                } catch (IOException ignored) { /* handled by final not-found error */ }
            }
        }
        for (Path candidate : candidates) if (Files.isRegularFile(candidate)) return candidate.toAbsolutePath().normalize();
        throw new BridgeException("Forge jar not found; set MTGH_FORGE_JAR");
    }

    private static Path javaExecutable() {
        String executable = System.getProperty("os.name", "").toLowerCase(Locale.ROOT).contains("win") ? "java.exe" : "java";
        return Path.of(System.getProperty("java.home"), "bin", executable);
    }

    private static String forgeVersion(Path forge) {
        String name = forge.getFileName().toString();
        Matcher version = Pattern.compile("([0-9]+(?:\\.[0-9]+)+)").matcher(name);
        return version.find() ? "forge-" + version.group(1) : "forge-cli";
    }

    private static String forgeGameType(String value) throws BridgeException {
        String format = value == null ? "" : value.strip().toLowerCase(Locale.ROOT);
        if ("commander".equals(format) || "edh".equals(format)) return "Commander";
        if (format.isEmpty() || List.of(
                "constructed", "standard", "pioneer", "modern", "legacy", "vintage", "pauper"
        ).contains(format)) return "Constructed";
        throw new BridgeException("Forge goldfish does not support deck format: " + value);
    }

    private static String passiveDeck(String gameType) {
        if ("Commander".equals(gameType)) {
            return "[metadata]\nName=MTG Hunter Commander Goldfish\n"
                    + "Deck Type=Commander\n\n[Commander]\n1 Kozilek, the Great Distortion\n\n[Main]\n99 Wastes\n";
        }
        return "[metadata]\nName=MTG Hunter Goldfish\n\n[Main]\n60 Wastes\n";
    }

    static double percentage(int value, int total) {
        return total == 0 ? 0.0 : Math.round(value * 10000.0 / total) / 100.0;
    }

    static Map<String, Object> wilson(int successes, int total) {
        if (total <= 0) return Map.of("lower", 0.0, "upper", 100.0);
        double z = 1.959963984540054;
        double n = total;
        double p = successes / n;
        double denominator = 1.0 + z * z / n;
        double centre = (p + z * z / (2.0 * n)) / denominator;
        double margin = z * Math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n) / denominator;
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("lower", Math.round(Math.max(0.0, centre - margin) * 10000.0) / 100.0);
        result.put("upper", Math.round(Math.min(1.0, centre + margin) * 10000.0) / 100.0);
        return result;
    }

    private static Map<String, Object> base() {
        Map<String, Object> response = new LinkedHashMap<>();
        response.put("protocol", PROTOCOL);
        return response;
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> object(Map<String, Object> source, String key) throws BridgeException {
        Object value = source.get(key);
        if (!(value instanceof Map)) throw new BridgeException(key + " must be an object");
        return (Map<String, Object>) value;
    }

    private static int integer(Object value, int fallback) {
        return value instanceof Number ? ((Number) value).intValue() : fallback;
    }

    private static long longNumber(Object value, long fallback) {
        return value instanceof Number ? ((Number) value).longValue() : fallback;
    }

    private static String text(Object value) { return value == null ? "" : String.valueOf(value); }

    private static List<String> strings(Object value) {
        List<String> result = new ArrayList<>();
        if (value instanceof List) for (Object item : (List<?>) value) result.add(String.valueOf(item));
        return result;
    }

    private static String tail(String output) {
        String clean = output == null ? "" : output.strip();
        return clean.length() <= 1200 ? clean : clean.substring(clean.length() - 1200);
    }

    private static List<String> matches(Pattern pattern, String value) {
        List<String> result = new ArrayList<>();
        Matcher matcher = pattern.matcher(value == null ? "" : value);
        while (matcher.find()) if (!result.contains(matcher.group(1))) result.add(matcher.group(1));
        return result;
    }

    private static List<Integer> integerMatches(Pattern pattern, String value) {
        List<Integer> result = new ArrayList<>();
        Matcher matcher = pattern.matcher(value == null ? "" : value);
        while (matcher.find()) result.add(Integer.parseInt(matcher.group(1)));
        return result;
    }

    static Map<String, Object> cumulativeWins(List<Integer> turns, int games) {
        Map<Integer, Integer> exact = new TreeMap<>();
        for (int turn : turns) exact.put(turn, exact.getOrDefault(turn, 0) + 1);
        Map<String, Object> result = new LinkedHashMap<>();
        int cumulative = 0;
        for (Map.Entry<Integer, Integer> entry : exact.entrySet()) {
            cumulative += entry.getValue();
            result.put(String.valueOf(entry.getKey()), percentage(cumulative, games));
        }
        return result;
    }

    static Map<String, Object> turnDistribution(List<Integer> turns) {
        Map<Integer, Integer> exact = new TreeMap<>();
        for (int turn : turns) exact.put(turn, exact.getOrDefault(turn, 0) + 1);
        Map<String, Object> result = new LinkedHashMap<>();
        for (Map.Entry<Integer, Integer> entry : exact.entrySet()) {
            result.put(String.valueOf(entry.getKey()), entry.getValue());
        }
        return result;
    }

    static Object median(List<Integer> values) {
        if (values.isEmpty()) return null;
        List<Integer> sorted = new ArrayList<>(values);
        Collections.sort(sorted);
        int middle = sorted.size() / 2;
        if (sorted.size() % 2 == 1) return sorted.get(middle);
        return (sorted.get(middle - 1) + sorted.get(middle)) / 2.0;
    }

    static Object average(List<Integer> values) {
        if (values.isEmpty()) return null;
        long total = 0;
        for (int value : values) total += value;
        return Math.round(total * 100.0 / values.size()) / 100.0;
    }

    static List<String> unsupportedNames(String output) {
        return matches(UNSUPPORTED, output);
    }

    static void deleteTree(Path root) {
        if (root == null) return;
        try (var paths = Files.walk(root)) {
            paths.sorted((a, b) -> b.compareTo(a)).forEach(path -> { try { Files.deleteIfExists(path); } catch (IOException ignored) {} });
        } catch (IOException ignored) {}
    }

    private static void emit(Map<String, Object> response) {
        System.out.print(Json.stringify(response));
        System.out.flush();
    }

    private static final class BridgeException extends Exception {
        BridgeException(String message) { super(message); }
    }
}
