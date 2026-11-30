"""Contract tests for pluggable simulation engines."""

from __future__ import annotations

import unittest
import threading
import tempfile
from pathlib import Path
from unittest.mock import patch

from app import main
from app.simulation import EngineManager, SimulationRequest, default_manager
from app.simulation.engine import SimulationEngine
from app.simulation.forge import BRIDGE_PROTOCOL, ForgeEngine, parse_java_major
from app.simulation import forge as forge_module
from app.simulation.forge_deck import export_dck
from app.simulation.jobs import SimulationJobManager


def deck(lands: int = 17, spells: int = 23) -> dict:
    return {
        "cards": [
            {
                "name": "Plains", "quantity": lands, "section": "main",
                "card": {"name": "Plains", "type_line": "Basic Land — Plains", "cmc": 0},
            },
            {
                "name": "Lightning Bolt", "quantity": spells, "section": "main",
                "card": {"name": "Lightning Bolt", "type_line": "Instant", "cmc": 1},
            },
        ]
    }


class FakeEngine(SimulationEngine):
    engine_id = "fake"
    title = "Fake"
    version = "test"

    def capabilities(self):
        return {"id": self.engine_id, "available": True}

    def simulate(self, payload, request):
        return {"engine": self.engine_id, "games": request.normalized().games}


class TestSimulationRequest(unittest.TestCase):
    def test_limits_are_centralised(self):
        got = SimulationRequest(games=999999, hand_size=0, turns=90, opponents=0).normalized()
        self.assertEqual(got.games, 20000)
        self.assertEqual(got.hand_size, 1)
        self.assertEqual(got.turns, 30)
        self.assertEqual(got.opponents, 1)


class TestEngineManager(unittest.TestCase):
    def test_registry_dispatches_by_id(self):
        manager = EngineManager([FakeEngine()])
        got = manager.run("fake", deck(), SimulationRequest(games=12))
        self.assertEqual(got["games"], 12)
        self.assertTrue(got["deck_validation"]["valid"])

    def test_duplicate_ids_are_refused(self):
        manager = EngineManager([FakeEngine()])
        with self.assertRaises(ValueError):
            manager.register(FakeEngine())

    def test_unknown_engine_is_readable(self):
        with self.assertRaisesRegex(KeyError, "unknown simulation engine"):
            EngineManager().get("missing")


class TestInternalEngine(unittest.TestCase):
    def test_it_is_always_discoverable(self):
        caps = default_manager().capabilities()
        internal = next(item for item in caps if item["id"] == "internal")
        self.assertTrue(internal["available"])
        self.assertFalse(internal["rules_engine"])

    def test_forge_is_discoverable_even_when_the_pack_is_missing(self):
        caps = default_manager().capabilities()
        forge = next(item for item in caps if item["id"] == "forge")
        self.assertTrue(forge["rules_engine"])
        self.assertIn("reason", forge)

    def test_seed_is_reproducible(self):
        request = SimulationRequest(games=200, seed=71)
        first = default_manager().run("internal", deck(), request)
        second = default_manager().run("internal", deck(), request)
        self.assertEqual(first["goldfish"], second["goldfish"])

    def test_unsupported_mulligan_is_not_silently_ignored(self):
        got = default_manager().run(
            "internal", deck(), SimulationRequest(mulligan="london")
        )
        self.assertIn("error", got)


class TestForgeEngine(unittest.TestCase):
    def test_java_version_parser_understands_old_and_new_formats(self):
        self.assertEqual(parse_java_major('java version "1.8.0_401"'), 8)
        self.assertEqual(parse_java_major('openjdk version "17.0.12"'), 17)
        self.assertEqual(parse_java_major('openjdk version "21"'), 21)
        self.assertIsNone(parse_java_major("not java output"))

    def test_missing_pack_is_an_explicit_error(self):
        engine = ForgeEngine(bridge="definitely-missing.jar")
        got = engine.simulate(deck(), SimulationRequest())
        self.assertIn("не установлен", got["error"])

    def test_pack_java_is_used_without_system_java(self):
        with tempfile.TemporaryDirectory() as folder:
            portable = Path(folder) / "java.exe"
            portable.touch()
            with patch.object(forge_module, "PORTABLE_JAVA", portable), \
                    patch.dict("os.environ", {}, clear=True), \
                    patch.object(forge_module.shutil, "which", return_value=None):
                self.assertEqual(forge_module._java_command(), str(portable))

    def test_bridge_receives_the_engine_neutral_request(self):
        seen = {}

        def bridge(document):
            seen.update(document)
            return {
                "protocol": BRIDGE_PROTOCOL,
                "engine_version": "forge-test",
                "coverage": {"cards": 40, "supported": 40, "unsupported": []},
                "result": {"games": 12, "wins_by_turn": {"4": 50.0}},
                "warnings": [],
            }

        engine = ForgeEngine(runner=bridge)
        got = engine.simulate(
            deck(), SimulationRequest(games=12, turns=8, seed=9, mulligan="london")
        )
        self.assertEqual(seen["protocol"], BRIDGE_PROTOCOL)
        self.assertEqual(seen["method"], "simulate")
        self.assertEqual(seen["request"]["seed"], 9)
        self.assertEqual(sum(card["quantity"] for card in seen["deck"]["cards"]), 40)
        self.assertIn("[Main]\n17 Plains\n23 Lightning Bolt", seen["deck"]["forge_dck"])
        self.assertEqual(got["engine_version"], "forge-test")
        self.assertEqual(got["simulation"]["games"], 12)

    def test_capabilities_name_the_current_bridge_and_event_traces(self):
        got = ForgeEngine(runner=lambda _request: {}).capabilities()
        self.assertEqual(got["version"], "bridge-3")
        self.assertIn("event_traces", got["features"])
        self.assertIn("рассуждения AI", " ".join(got["limits"]))

    def test_protocol_mismatch_is_not_accepted(self):
        engine = ForgeEngine(runner=lambda _request: {"protocol": 999, "result": {}})
        got = engine.simulate(deck(), SimulationRequest())
        self.assertIn("несовместимая версия", got["error"])

    def test_preflight_maps_pauper_and_rejects_short_deck(self):
        engine = ForgeEngine(runner=lambda _request: {})
        payload = deck(20, 20)
        payload.update({"name": "Short", "format": "pauper"})
        got = engine.preflight(payload)
        self.assertFalse(got["ready"])
        self.assertEqual(got["game_type"], "Constructed")
        self.assertIn("минимум 60", " ".join(got["errors"]))

    def test_preflight_accepts_complete_commander_deck(self):
        engine = ForgeEngine(runner=lambda _request: {})
        payload = {
            "name": "Commander", "format": "commander",
            "cards": [
                {"name": "Kozilek", "quantity": 1, "section": "commander",
                 "card": {"name": "Kozilek, the Great Distortion"}},
                {"name": "Wastes", "quantity": 99, "section": "main",
                 "card": {"name": "Wastes"}},
            ],
        }
        got = engine.preflight(payload)
        self.assertTrue(got["ready"], got)
        self.assertEqual(got["deck"]["cards"], 100)
        self.assertEqual(got["opponent"], "Kozilek + 99 Wastes")


class TestForgeDeckExport(unittest.TestCase):
    def test_sections_and_quantities_survive_export(self):
        payload = {
            "name": "Test=Deck\nignored", "format": "commander",
            "cards": [
                {"name": "Atraxa", "quantity": 1, "section": "commander",
                 "card": {"name": "Atraxa, Praetors' Voice"}},
                {"name": "Forest", "quantity": 12, "section": "main",
                 "card": {"name": "Forest"}},
                {"name": "Negate", "quantity": 2, "section": "side",
                 "card": {"name": "Negate"}},
            ],
        }
        text, warnings = export_dck(payload)
        self.assertIn("Name=Test-Deck ignored", text)
        self.assertIn("[Commander]\n1 Atraxa, Praetors' Voice", text)
        self.assertIn("[Main]\n12 Forest", text)
        self.assertIn("[Sideboard]\n2 Negate", text)
        self.assertEqual(warnings, [])

    def test_maybe_cards_are_not_silently_played(self):
        text, warnings = export_dck({
            "cards": [{"name": "Black Lotus", "quantity": 1, "section": "maybe"}]
        })
        self.assertNotIn("Black Lotus", text)
        self.assertIn("не участвует", warnings[0])

    def test_legality_format_is_exported_as_a_forge_deck_type(self):
        text, warnings = export_dck({
            "name": "Pioneer deck", "format": "pioneer",
            "cards": [{"name": "Forest", "quantity": 60, "section": "main"}],
        })
        self.assertIn("Deck Type=Constructed", text)
        self.assertNotIn("Deck Type=pioneer", text)
        self.assertEqual(warnings, [])

    def test_multiface_names_follow_forge_deck_list_conventions(self):
        text, _warnings = export_dck({"cards": [
            {"quantity": 1, "section": "main", "card": {
                "name": "Bala Ged Recovery // Bala Ged Sanctuary",
                "type_line": "Sorcery // Land",
            }},
            {"quantity": 1, "section": "main", "card": {
                "name": "Fae of Wishes // Granted",
                "type_line": "Creature — Faerie Wizard // Sorcery — Adventure",
            }},
            {"quantity": 1, "section": "main", "card": {
                "name": "Fire // Ice", "type_line": "Instant // Instant",
            }},
        ]})
        self.assertIn("1 Bala Ged Recovery\n", text)
        self.assertIn("1 Fae of Wishes\n", text)
        self.assertIn("1 Fire // Ice\n", text)


class BlockingEngine(FakeEngine):
    engine_id = "blocking"

    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()

    def simulate(self, payload, request):
        self.started.set()
        self.release.wait(2)
        return {"engine": self.engine_id, "games": request.games}


class CancellableEngine(BlockingEngine):
    engine_id = "cancellable"

    def supports_cancellation(self):
        return True

    def simulate_with_progress(self, payload, request, progress=None):
        if progress:
            progress({"completed": 3, "games": 10, "wins": 2})
        self.started.set()
        self.release.wait(2)
        return {"engine": self.engine_id, "games": request.games}

    def cancel(self):
        self.release.set()
        return True


class TestSimulationJobs(unittest.TestCase):
    def test_completed_result_can_be_polled(self):
        jobs = SimulationJobManager(EngineManager([FakeEngine()]))
        try:
            submitted = jobs.submit("fake", deck(), SimulationRequest(games=13))
            done = jobs.wait(submitted["id"], timeout=2)
            self.assertEqual(done["status"], "completed")
            self.assertEqual(done["result"]["games"], 13)
            self.assertFalse(done["cancellable"])
        finally:
            jobs.close()

    def test_running_work_is_not_falsely_reported_as_cancelled(self):
        engine = BlockingEngine()
        jobs = SimulationJobManager(EngineManager([engine]))
        try:
            submitted = jobs.submit("blocking", deck(), SimulationRequest())
            self.assertTrue(engine.started.wait(1))
            got = jobs.cancel(submitted["id"])
            self.assertEqual(got["status"], "running")
            self.assertFalse(got["cancellable"])
            engine.release.set()
            self.assertEqual(jobs.wait(submitted["id"], 2)["status"], "completed")
        finally:
            engine.release.set()
            jobs.close()

    def test_unknown_engine_is_rejected_before_queueing(self):
        jobs = SimulationJobManager(EngineManager())
        try:
            with self.assertRaisesRegex(KeyError, "unknown simulation engine"):
                jobs.submit("missing", deck(), SimulationRequest())
        finally:
            jobs.close()

    def test_progress_is_visible_and_running_engine_can_be_cancelled(self):
        engine = CancellableEngine()
        jobs = SimulationJobManager(EngineManager([engine]))
        try:
            submitted = jobs.submit("cancellable", deck(), SimulationRequest(games=10))
            self.assertTrue(engine.started.wait(1))
            running = jobs.get(submitted["id"])
            self.assertTrue(running["cancellable"])
            self.assertEqual(running["progress"]["completed"], 3)
            cancelling = jobs.cancel(submitted["id"])
            self.assertIn(cancelling["status"], {"cancelling", "cancelled"})
            done = jobs.wait(submitted["id"], 2)
            self.assertEqual(done["status"], "cancelled")
            self.assertIsNone(done["result"])
        finally:
            engine.release.set()
            jobs.close()


class TestSimulationAPI(unittest.TestCase):
    def test_engine_discovery_uses_the_common_registry(self):
        got = main.simulation_engines()
        self.assertIn("internal", [item["id"] for item in got["engines"]])

    def test_new_endpoint_returns_engine_metadata(self):
        with patch("app.main._deck_payload", return_value=deck()):
            got = main.decks_simulation(
                "deck", main.SimulationIn(games=20, seed=4)
            )
        simulation = got["simulation"]
        self.assertEqual(simulation["engine"], "internal")
        self.assertEqual(simulation["request"]["seed"], 4)
        self.assertIn("coverage", simulation)

    def test_preflight_endpoint_uses_saved_deck_payload(self):
        payload = deck(20, 20)
        payload.update({"name": "Short", "format": "pauper"})
        with patch("app.main._deck_payload", return_value=payload):
            got = main.decks_simulation_preflight("deck", "forge")
        self.assertFalse(got["preflight"]["ready"])
        self.assertEqual(got["preflight"]["game_type"], "Constructed")

    def test_forge_run_stops_at_preflight_before_queue(self):
        payload = deck(20, 20)
        payload.update({"name": "Short", "format": "pauper"})
        with patch("app.main._deck_payload", return_value=payload):
            got = main.decks_simulation(
                "deck", main.SimulationIn(engine="forge", games=1, background=True)
            )
        self.assertEqual(got.status_code, 422)
        self.assertIn("минимум 60", got.body.decode("utf-8"))

    def test_history_endpoint_returns_stored_runs(self):
        history = type("History", (), {
            "list": lambda self, deck_id, limit: [{"id": "run", "deck_id": deck_id}],
            "get": lambda self, run_id: {"id": run_id, "deck_snapshot": {"cards": []}},
        })()
        with patch("app.main.simulation_history", return_value=history):
            listed = main.decks_simulation_history("deck", 5)
            found = main.simulation_history_run("run")
        self.assertEqual(listed["runs"][0]["deck_id"], "deck")
        self.assertEqual(found["run"]["id"], "run")

    def test_explicit_forge_update_check_returns_status(self):
        expected = {"installed": True, "current_version": "2.0.16"}
        with patch("app.main.forge_update.check", return_value=expected) as check:
            got = main.simulation_forge_check_update()
        self.assertEqual(got["update"], expected)
        self.assertEqual(check.call_count, 1)

    def test_legacy_endpoint_keeps_its_response_shape(self):
        with patch("app.main._deck_payload", return_value=deck()):
            got = main.decks_goldfish("deck", main.GoldfishIn(games=20, seed=4))
        self.assertIn("goldfish", got)
        self.assertNotIn("engine", got["goldfish"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
