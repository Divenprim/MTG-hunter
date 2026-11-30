"""Первый запуск: окружение, зависимости, база карт -- и сам запуск.

Почему это не .bat. Батник печатает байты как есть, а консоль читает их в
кодировке OEM (866 в русской Windows). Файл в UTF-8 -- и вместо «создаю
окружение» пользователь видит «СЃРѕР·РґР°СЋ». Python в консоль Windows пишет
юникодом, поэтому русский текст отсюда читается при любой кодовой странице.
В run.bat остался только ASCII: найти питон и передать управление сюда.

Запускается **системным** питоном, поэтому здесь нельзя ничего, кроме
стандартной библиотеки.

Всё, что печатается, дублируется в data/setup.log (UTF-8): если запуск
оборвался, этот файл отвечает на вопрос «что случилось» лучше, чем память о
промелькнувшем окне.

    python start.py [хост] [порт]
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

from app import forge_update, update
from netutil import lan_addresses

ROOT = os.path.dirname(os.path.abspath(__file__))
VENV = os.path.join(ROOT, ".venv")
VENV_PY = os.path.join(VENV, "Scripts", "python.exe")
STAMP = os.path.join(VENV, "requirements.stamp")
REQS = os.path.join(ROOT, "requirements.txt")
DATA = os.path.join(ROOT, "data")
LOG = os.path.join(DATA, "setup.log")
CARDS = os.path.join(DATA, "cards.sqlite")
SETS = os.path.join(DATA, "sets.json")

MIN_PYTHON = (3, 10)
# Версия программы. Одна на всех: её же показывает сервер в заголовке и
# окно «что нового», и по ней же сравниваются релизы.
VERSION = "1.40.0"
PORTABLE = os.environ.get("MTGH_PORTABLE") == "1"
RUNTIME_PY = sys.executable if PORTABLE else VENV_PY

# Ctrl+C и закрытие окна -- это не поломка. Windows возвращает при этом свои
# коды, и пугать ими человека, который сам остановил программу, незачем.
STOPPED_BY_HAND = (0xC000013A, 0xC000013A - (1 << 32), -1, 0xFFFFFFFF, 2)


def console_speaks_utf8() -> None:
    """Договориться с консолью о кодировке -- до первой напечатанной буквы.

    Русская Windows показывает консоль в кодовой странице 866, а питон пишет
    UTF-8. Пока эти двое не договорились, вместо «создаю окружение» на экране
    «СЃРѕР·РґР°СЋ». Поэтому: консоли говорим «жди UTF-8», себе и всем
    запускаемым отсюда программам (pip, uvicorn) -- «пиши UTF-8».

    Всё делается мягко: на системе без этих вызовов программа просто
    продолжит работу.
    """
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.kernel32.SetConsoleOutputCP(65001)
            ctypes.windll.kernel32.SetConsoleCP(65001)
        except Exception:
            pass
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    os.environ["PYTHONUTF8"] = "1"
    os.environ["PYTHONIOENCODING"] = "utf-8"


def say(text: str = "") -> None:
    """Напечатать и запомнить. Печать -- юникодом, лог -- в UTF-8.

    Печать не имеет права уронить запуск. Кодировку вывода выбирает не эта
    функция: когда вывод уходит не в консоль, а в канал -- в сборку, в лог, в
    чужой скрипт, -- Python берёт кодировку системы, и на английской Windows
    это cp1252, в которой русского текста нет. Настройка потоков помогает
    только если до неё дошли: `console_speaks_utf8` зовётся из main, а
    `prepare_ssl` и соседей зовут и напрямую. Так запуск и падал -- на строке,
    которой он рассказывал, что делает.

    Поэтому здесь второй заход: не вышло напечатать -- печатаем с заменой
    непереводимых символов. Потерять букву в сообщении не жалко, уронить
    запуск -- жалко.
    """
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        stream = getattr(sys.stdout, "buffer", None)
        if stream is not None:
            stream.write(text.encode("utf-8", "replace") + b"\n")
            stream.flush()
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(text + "\n")
    except OSError:
        pass


def child_env() -> dict:
    """Окружение для дочернего процесса: он тоже говорит по-русски.

    make_cert.py, build_db.py и остальные печатают сообщения кириллицей. Если
    им достанется кодировка системы (на английской Windows -- cp1252), они
    умрут на первом же сообщении, и запуск покажет «шаг закончился ошибкой»
    вместо самой ошибки.

    Раньше эти переменные ставил `console_speaks_utf8`, и дети получали их по
    наследству. Но её зовёт main, а `prepare_ssl` и соседей зовут и напрямую
    -- тогда дети наследовали cp1252 и падали. Теперь окружение собирается
    здесь, и наследование ни при чём.
    """
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def run(args: list[str], what: str) -> None:
    """Выполнить и объяснить, если не вышло."""
    say("[setup] %s" % what)
    try:
        done = subprocess.run(args, cwd=ROOT, env=child_env())
    except OSError as exc:
        raise Setback("не удалось запустить: %s" % exc)
    if done.returncode != 0:
        raise Setback("шаг «%s» закончился ошибкой (код %d)"
                      % (what, done.returncode))


class Setback(Exception):
    """Понятная остановка: причина уже сформулирована по-русски."""


def venv_is_alive() -> bool:
    """Окружение есть -- но работает ли оно.

    Папку .venv переносят вместе с программой, а внутри лежат абсолютные пути;
    установка обрывается и оставляет полупустую папку. Наличие файла ничего не
    доказывает, поэтому спрашиваем делом.
    """
    if not os.path.exists(VENV_PY):
        return False
    try:
        done = subprocess.run([VENV_PY, "-c", "import fastapi, uvicorn"],
                              cwd=ROOT, capture_output=True)
    except OSError:
        return False
    return done.returncode == 0


def requirements_changed() -> bool:
    """Список зависимостей не тот, которым ставили в прошлый раз."""
    if not os.path.exists(STAMP):
        return True
    try:
        with open(REQS, "rb") as a, open(STAMP, "rb") as b:
            return a.read() != b.read()
    except OSError:
        return True


def remember_requirements() -> None:
    try:
        shutil.copyfile(REQS, STAMP)
    except OSError:
        pass


def _portable_runtime_is_alive() -> bool:
    """The release carries its own Python and runtime dependencies."""
    try:
        done = subprocess.run(
            [RUNTIME_PY, "-c",
             "import fastapi, uvicorn, requests, pydantic, PIL, numpy, cv2"],
            cwd=ROOT, capture_output=True)
    except OSError:
        return False
    return done.returncode == 0


def prepare() -> None:
    if PORTABLE:
        if not _portable_runtime_is_alive():
            raise Setback(
                "встроенная среда релиза повреждена — скачайте архив релиза заново")
    elif not venv_is_alive():
        if os.path.exists(VENV):
            say("[setup] окружение неисправно — собираю заново")
            shutil.rmtree(VENV, ignore_errors=True)
        run([sys.executable, "-m", "venv", VENV], "создаю окружение")
        subprocess.run([VENV_PY, "-m", "pip", "install", "--upgrade", "pip"],
                       cwd=ROOT, capture_output=True)
        run([VENV_PY, "-m", "pip", "install", "-r", REQS],
            "ставлю зависимости (несколько минут, качается ~150 МБ)")
        remember_requirements()
    elif requirements_changed():
        run([VENV_PY, "-m", "pip", "install", "-r", REQS],
            "обновляю зависимости")
        remember_requirements()

    if not os.path.exists(SETS):
        if PORTABLE:
            raise Setback(
                "встроенный список сетов отсутствует — скачайте архив релиза заново")
        run([RUNTIME_PY, "fetch_sets.py"], "качаю список сетов со Scryfall")

    whole = False
    if os.path.exists(CARDS):
        done = subprocess.run([RUNTIME_PY, "build_db.py", "--check"], cwd=ROOT,
                              capture_output=True)
        whole = done.returncode == 0
        if not whole:
            say("[setup] база карт неполная — пересобираю")
    if not whole:
        if PORTABLE:
            raise Setback(
                "встроенная база карт повреждена — скачайте архив релиза заново")
        run([RUNTIME_PY, "build_db.py"],
            "собираю базу карт (несколько минут, качается ~100 МБ)")


# --------------------------------------------------------------- обновления
#
# Программа живёт одной папкой и обновляется распаковкой архива поверх неё.
# Делать это руками человек будет раз в полгода, а между разами работать на
# версии, в которой уже починено то, из-за чего он писал.
#
# Три правила, которым здесь всё подчинено:
#
#   наружу не ходим, пока не разрешили -- проверка спрашивается один раз и
#   запоминается; пока ответа нет, не уходит ни один запрос;
#   ничего не делаем молча -- и проверка, и загрузка, и установка идут только
#   после «да», набранного руками;
#   данные не трогаем -- заменяется код и общие базы, всё нажитое остаётся.
#
# Вся логика без сети лежит в app/update.py и проверяется тестами. Здесь --
# только разговор с человеком и два запроса наружу.

SETTINGS = os.path.join(DATA, "settings.json")


def _settings_read() -> dict:
    try:
        with open(SETTINGS, encoding="utf-8") as fh:
            value = json.load(fh)
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _settings_write(settings: dict) -> None:
    try:
        os.makedirs(DATA, exist_ok=True)
        tmp = SETTINGS + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(settings, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, SETTINGS)
    except OSError as exc:
        say("[обновление] не смог записать настройки: %s" % exc)


def _ask(question: str):
    """Вопрос в консоли. Возвращает True, False или None, если спросить негде.

    None -- это не «нет». Программу запускают и без живой консоли: из
    планировщика, из скрипта, с перенаправленным вводом. Записать в таком
    запуске «человек отказался» значит ответить за него и больше никогда не
    спросить.
    """
    if not sys.stdin or not sys.stdin.isatty():
        return None
    try:
        answer = input(question + " [д/н]: ").strip().lower()
    except (EOFError, KeyboardInterrupt, OSError):
        say("")
        return None
    return answer[:1] in ("д", "y")


def _fetch(url: str, timeout: int = 20) -> bytes:
    request = urllib.request.Request(
        url, headers={"User-Agent": "MTG-Hunter-updater", "Accept": "*/*"})
    with urllib.request.urlopen(request, timeout=timeout) as answer:
        return answer.read()


def _download(url: str, dest: str, size: int) -> None:
    """Скачать с показом, сколько уже пришло: 275 МБ -- это не мгновение."""
    request = urllib.request.Request(
        url, headers={"User-Agent": "MTG-Hunter-updater"})
    got = 0
    step = 0
    with urllib.request.urlopen(request, timeout=60) as answer:
        with open(dest, "wb") as fh:
            while True:
                chunk = answer.read(1 << 20)
                if not chunk:
                    break
                fh.write(chunk)
                got += len(chunk)
                if got - step >= (16 << 20):
                    step = got
                    if size:
                        say("[обновление] %s из %s"
                            % (update.human_size(got), update.human_size(size)))
                    else:
                        say("[обновление] %s" % update.human_size(got))
    if size and got != size:
        raise update.UpdateError(
            "скачалось %s вместо %s -- связь оборвалась"
            % (update.human_size(got), update.human_size(size)))


def check_for_update() -> None:
    """Спросить GitHub о свежей версии и, если человек согласен, поставить её.

    Любая неудача здесь -- не повод не запускать программу: человек хотел
    открыть свою коллекцию, а не обновиться.
    """
    settings = _settings_read()
    decided = update.update_setting(settings)

    if decided is None:
        say("")
        say("Проверять обновления при запуске? Это запросы к GitHub для")
        say("программы и установленных дополнительных компонентов;")
        say("никаких данных о вас они не передают. Ответ запомню.")
        allow = _ask("Проверять")
        if allow is None:
            say("[обновление] спросить негде — в этот раз не проверяю")
            return
        settings["update_check"] = "yes" if allow else "no"
        _settings_write(settings)
        if not allow:
            say("[обновление] хорошо, не проверяю. Включить можно в "
                "data/settings.json: \"update_check\": \"yes\"")
            return
    elif decided == "no":
        return

    try:
        release = update.read_release(_fetch(update.RELEASES_URL))
    except Exception as exc:                     # сеть, формат, что угодно
        say("[обновление] не вышло спросить GitHub: %s" % exc)
        return

    if not update.is_newer(release["version"], VERSION):
        say("[обновление] установлена последняя версия (%s)" % VERSION)
        return
    if not release["url"]:
        say("[обновление] вышла %s, но готовой сборки к ней не приложено"
            % release["version"])
        return

    say("")
    say("Вышла версия %s (у вас %s), сборка %s."
        % (release["version"], VERSION, update.human_size(release["size"])))
    if release["name"]:
        say("  %s" % release["name"])
    say("Обновление заменит программу, ваши колоды и коллекция останутся.")
    if _ask("Скачать и поставить") is not True:
        say("[обновление] хорошо, в другой раз")
        return

    work = os.path.join(DATA, "update-tmp")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, exist_ok=True)
    archive = os.path.join(work, update.ASSET_NAME)
    try:
        say("[обновление] качаю %s" % update.human_size(release["size"]))
        _download(release["url"], archive, release["size"])
        say("[обновление] распаковываю")
        root = update.unpack(archive, os.path.join(work, "unpacked"))
        say("[обновление] ставлю")
        changed = update.apply_update(root, ROOT)
        say("[обновление] готово: обновлено %d %s"
            % (len(changed), "файл" if len(changed) == 1 else "частей"))
        say("")
        say("Запустите программу заново -- она пойдёт уже на новой версии.")
        raise SystemExit(0)
    except SystemExit:
        raise
    except Exception as exc:
        say("[обновление] не получилось: %s" % exc)
        say("[обновление] программа запустится на прежней версии")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def check_forge_update() -> None:
    """Check the installed Simulation Pack without downloading an update."""
    if not update.may_check(_settings_read()):
        return
    if not forge_update.installed_version(ROOT):
        return
    try:
        result = forge_update.check(ROOT, DATA, _fetch)
    except Exception as exc:
        say("[Forge] не вышло проверить обновление: %s" % exc)
        return
    current = result.get("current_version") or "?"
    latest = result.get("latest_version") or "?"
    if result.get("update_available"):
        say("[Forge] доступна версия %s (установлена %s); обновление можно "
            "запустить из интерфейса" % (latest, current))
    else:
        say("[Forge] установлена актуальная версия %s" % current)


def prepare_ssl() -> list[str]:
    """Свой сертификат для планшета: без https браузер не даёт камеру."""
    done = subprocess.run([RUNTIME_PY, "-c", "import cryptography"], cwd=ROOT,
                          capture_output=True)
    if done.returncode != 0:
        if PORTABLE:
            raise Setback(
                "встроенная поддержка HTTPS повреждена — скачайте архив релиза заново")
        run([VENV_PY, "-m", "pip", "install", "cryptography"],
            "ставлю cryptography")
    cert = os.path.join(DATA, "cert", "cert.pem")
    key = os.path.join(DATA, "cert", "key.pem")
    run([RUNTIME_PY, "make_cert.py", "--ensure"],
        "проверяю HTTPS-сертификат для текущего адреса")
    return ["--ssl-keyfile", key, "--ssl-certfile", cert]


def _firewall_rule_exists(name: str) -> bool:
    if sys.platform != "win32":
        return True
    # Do not parse localized netsh output: Russian/German/etc. Windows use
    # different text for "no rules match". PowerShell's exit code is stable.
    safe = name.replace("'", "''")
    code = (
        "$r=Get-NetFirewallRule -DisplayName '%s' -ErrorAction SilentlyContinue;"
        "if ($null -eq $r) { exit 1 } else { exit 0 }"
    ) % safe
    try:
        done = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", code],
            cwd=ROOT, capture_output=True,
        )
    except OSError:
        return False
    return done.returncode == 0


def _add_firewall_rule(name: str, port: str) -> bool:
    """Ask Windows once for elevation and allow this LAN port from local subnet."""
    if sys.platform != "win32" or _firewall_rule_exists(name):
        return True

    # The application itself does not need admin rights. Only adding a durable
    # inbound firewall exception does, so request UAC for netsh alone.
    command = (
        "Start-Process -FilePath netsh.exe -Verb RunAs -Wait "
        "-ArgumentList @('advfirewall','firewall','add','rule',"
        "'name=%s','dir=in','action=allow','protocol=TCP','localport=%s',"
        "'remoteip=localsubnet','profile=any')"
    ) % (name.replace("'", ""), port)

    try:
        done = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-Command", command],
            cwd=ROOT,
        )
    except OSError:
        return False
    return done.returncode == 0 and _firewall_rule_exists(name)


def ensure_lan_firewall(ssl: bool = False) -> None:
    if sys.platform != "win32":
        return
    rules = [("MTG-Hunter-LAN", "8765")]
    if ssl:
        rules.append(("MTG-Hunter-CA", "8766"))
    for name, port in rules:
        if _firewall_rule_exists(name):
            continue
        say("[сеть] Windows может спросить разрешение администратора для доступа с телефона.")
        if _add_firewall_rule(name, port):
            say("[сеть] разрешён входящий TCP %s только из локальной подсети." % port)
        else:
            say("[сеть] не удалось добавить правило Windows Firewall для порта %s." % port)
            say("[сеть] приложение на компьютере запустится, но телефон может его не увидеть.")


def serve(host: str, port: str, ssl: bool = False,
          open_browser: bool = True) -> int:
    """Запустить сервер и открыть браузер, когда он начнёт отвечать."""
    if host == "0.0.0.0":
        ensure_lan_firewall(ssl=ssl)
    extra = prepare_ssl() if ssl else []
    # Сервер печатает адреса для планшета, только если знает, что открыт в
    # сеть; а корневой сертификат надо чем-то отдать -- по https планшет за
    # ним не придёт, он этого сертификата ещё не знает.
    os.environ["MTGH_HOST"] = host
    os.environ["MTGH_PORT"] = port
    if ssl:
        os.environ.setdefault("MTGH_CA_PORT", "8766")
        os.environ["MTGH_SCHEME"] = "https"
    opener = None
    if not ssl and open_browser:
        opener = subprocess.Popen(
            [RUNTIME_PY, os.path.join(ROOT, "open_browser.py"), port], cwd=ROOT)
    say("[run] %s://127.0.0.1:%s   (остановить — Ctrl+C)"
        % ("https" if ssl else "http", port))
    if host == "0.0.0.0":
        ips = lan_addresses()
        if ips:
            scheme = "https" if ssl else "http"
            say("      с планшета и телефона: %s://%s:%s" % (scheme, ips[0], port))
            for extra_ip in ips[1:]:
                say("      другой сетевой адаптер: %s://%s:%s" % (scheme, extra_ip, port))
            if ssl:
                say("      сертификат: http://%s:8766/ca.pem" % ips[0])
        else:
            say("      локальный IPv4-адрес не найден; проверьте подключение к Wi-Fi/LAN")
    try:
        done = subprocess.run(
            [RUNTIME_PY, "-m", "uvicorn", "app.main:app", "--host", host,
             "--port", port] + extra, cwd=ROOT)
    except KeyboardInterrupt:
        return 0
    finally:
        if opener is not None and opener.poll() is None:
            opener.terminate()
    return done.returncode


def main(argv: list[str]) -> int:
    console_speaks_utf8()
    host = argv[0] if argv else "127.0.0.1"
    port = argv[1] if len(argv) > 1 else "8765"
    ssl = "ssl" in argv[2:]
    open_browser = "no-browser" not in argv[2:]

    if sys.version_info < MIN_PYTHON:
        say("Нужен Python %d.%d или новее, а этот — %s"
            % (MIN_PYTHON[0], MIN_PYTHON[1], sys.version.split()[0]))
        return 1

    say("")
    say("--- %s ---" % time.strftime("%Y-%m-%d %H:%M:%S"))
    try:
        prepare()
    except Setback as stop:
        say("")
        say("[не получилось] %s" % stop)
        say("")
        say("Что обычно помогает:")
        if PORTABLE:
            say("  * portable-релиз не требует интернет для запуска;")
            say("  * скачайте portable-архив заново и распакуйте его целиком;")
            say("    пользовательские файлы из data сохраните отдельно.")
        else:
            say("  * проверить интернет: зависимости и база карт скачиваются;")
            say("  * удалить папку .venv и запустить run.bat заново — окружение")
            say("    соберётся с нуля (папку data не трогайте, в ней ваши колоды);")
        say("  * если ругается антивирус или прокси — они любят обрывать pip.")
        say("")
        say("Подробности записаны в %s" % LOG)
        return 1
    except KeyboardInterrupt:
        say("[setup] прервано")
        return 1

    try:
        check_for_update()
    except SystemExit:
        raise
    except Exception as exc:                     # обновление не ломает запуск
        say("[обновление] пропускаю: %s" % exc)

    try:
        check_forge_update()
    except Exception as exc:
        say("[Forge] проверку обновления пропускаю: %s" % exc)

    try:
        code = serve(host, port, ssl, open_browser=open_browser)
    except Setback as stop:
        say("")
        say("[не получилось] %s" % stop)
        say("Подробности записаны в %s" % LOG)
        return 1
    if code and code not in STOPPED_BY_HAND:
        say("")
        say("[не получилось] сервер остановился с ошибкой (код %d)." % code)
        say("Чаще всего порт %s уже занят другой копией программы." % port)
        say("Подробности записаны в %s" % LOG)
        return code
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
