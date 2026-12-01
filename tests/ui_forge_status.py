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
    install_state = {"supported": True, "status": "idle"}
    page.route("**/api/simulation/engines",
               lambda route: route.fulfill(json={"engines": [
                   ready if install_state["status"] == "done" else missing, internal
               ]}))
    checks = iter([missing, partial])

    def check(route):
        state = next(checks)
        route.fulfill(json={"engine": state, "update": state["update"]})

    page.route("**/api/simulation/forge/check-update", check)

    def install(route):
        if route.request.method == "POST":
            install_state.update(status="running", step="forge")
        route.fulfill(json=install_state)

    page.route("**/api/simulation/forge/install", install)
    page.goto(BASE)
    page.evaluate("openGoldfish({id: 'forge-status-test', name: 'Forge status'})")
    option = page.locator('#gf-engine option[value="forge"]')
    button = page.locator("#gf-check-update")
    installer = page.locator("#gf-install-forge")
    notice = page.locator("#toast")
    expect(option).to_be_disabled()
    expect(installer).to_have_text("Установить Forge")
    button.click()
    expect(notice).to_have_text("Forge Bridge не установлен")
    expect(button).to_be_enabled()
    button.click()
    expect(notice).to_have_text("Java не найдена")
    expect(option).to_be_disabled()
    expect(installer).to_have_text("Восстановить Forge")
    installer.click()
    expect(installer).to_be_disabled()
    status = page.locator("#gf-install-status")
    expect(status).to_have_text("Скачивается Forge…")
    install_state.update(status="failed", message="Архив повреждён")
    expect(status).to_have_text("Архив повреждён")
    expect(installer).to_be_enabled()
    installer.click()
    expect(status).to_have_text("Скачивается Forge…")
    install_state.update(status="done")
    expect(status).to_contain_text("Forge готов")
    expect(page.locator("#gf-engine")).to_have_value("forge")
    expect(installer).to_be_hidden()
    expect(button).to_be_enabled()
    assert not errors, errors
    print("Forge: missing, repair, progress, retry and automatic engine selection passed.")
