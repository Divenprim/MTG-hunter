"""Verify that checking Forge distinguishes installation, readiness and version."""

import os

from playwright.sync_api import expect, sync_playwright


BASE = os.environ.get("MTGH_UI_BASE", "http://127.0.0.1:8765")

internal = {"id": "internal", "title": "MTG Hunter", "available": True}
missing = {
    "id": "forge", "title": "Forge rules engine", "rules_engine": True,
    "available": False, "reason": "Forge Bridge не установлен", "pack_present": False,
    "update": {"installed": False, "update_available": False},
}
partial = {
    **missing, "pack_present": True, "reason": "Java не найдена",
    "update": {"installed": True, "current_version": "2.0.16", "update_available": False},
}
ready = {**partial, "available": True, "reason": "готов"}

with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("**/api/simulation/engines",
               lambda route: route.fulfill(json={"engines": [missing, internal]}))
    checks = iter([missing, partial, ready])

    def check(route):
        state = next(checks)
        route.fulfill(json={"engine": state, "update": state["update"]})

    page.route("**/api/simulation/forge/check-update", check)
    page.goto(BASE)
    page.evaluate("openGoldfish({id: 'forge-status-test', name: 'Forge status'})")
    option = page.locator('#gf-engine option[value="forge"]')
    button = page.locator("#gf-check-update")
    notice = page.locator("#toast")
    expect(option).to_be_disabled()
    button.click()
    expect(notice).to_have_text("Forge Bridge не установлен")
    expect(button).to_be_enabled()
    button.click()
    expect(notice).to_have_text("Java не найдена")
    expect(option).to_be_disabled()
    expect(page.locator("#gf-mode-guide")).to_contain_text("-Force")
    button.click()
    expect(notice).to_contain_text("Forge 2.0.16 готов к запуску")
    expect(page.locator("#gf-engine")).to_have_value("forge")
    expect(button).to_be_enabled()
    assert not errors, errors
    print("Forge: missing, partial and ready statuses are distinct.")
