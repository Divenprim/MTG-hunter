"""Файлы запуска: то, что пользователь видит раньше любой функции программы.

Проверяется не логика, а байты. Поломки здесь не видно ни в одном тесте кода,
и выглядит она так, будто сломана вся программа:

  * **кодировка.** cmd читает .bat в кодировке OEM (866 в русской Windows).
    Русская буква, записанная в батник в UTF-8, превращается на экране в
    «СЃРѕР·РґР°СЋ». Поэтому в батниках только ASCII, а всё читаемое печатает
    start.py -- он говорит с консолью на UTF-8;
  * **переводы строк.** cmd ждёт CRLF. В репозитории всё лежит с LF, и в
    архиве релиза оказывается ровно то, что в репозитории, -- поэтому
    окончания строк закреплены в .gitattributes;
  * **сообщение о ненайденном питоне** должно называть и обычную установку, и
    заглушку Microsoft Store: на Windows 11 «python» по умолчанию ведёт в
    магазин, и без этой подсказки человек ищет причину у себя.
"""

import io
import os
import sys
import subprocess
import unittest

sys.path.insert(
    0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import start  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BATS = ("run.bat", "run-lan.bat", "run-ssl.bat")


def raw(name):
    with io.open(os.path.join(ROOT, name), "rb") as fh:
        return fh.read()


class TestBatchFiles(unittest.TestCase):
    def test_they_are_all_here(self):
        for name in BATS:
            self.assertTrue(os.path.exists(os.path.join(ROOT, name)), name)

    def test_nothing_but_ascii(self):
        """Русская буква в батнике -- это каракули на экране пользователя."""
        for name in BATS:
            bad = [b for b in raw(name) if b > 127]
            self.assertEqual(bad, [], "%s: %d не-ASCII байт" % (name, len(bad)))

    def test_every_line_ends_the_way_cmd_expects(self):
        for name in BATS:
            data = raw(name)
            self.assertEqual(data.count(b"\n"), data.count(b"\r\n"),
                             "%s: есть строки без CR" % name)

    def test_the_line_endings_are_nailed_down_for_the_release(self):
        """Иначе в архиве окажется то, что в репозитории, а там LF."""
        with io.open(os.path.join(ROOT, ".gitattributes"), encoding="utf-8") as fh:
            rules = fh.read()
        self.assertIn("*.bat text eol=crlf", rules)

    def test_the_console_is_told_to_expect_utf8(self):
        self.assertIn(b"chcp 65001", raw("run.bat"))

    def test_the_missing_python_message_names_both_causes(self):
        text = raw("run.bat").decode("ascii").lower()
        self.assertIn("python.org", text)
        self.assertIn("execution aliases", text)

    def test_each_one_works_on_a_fresh_copy(self):
        """«Сначала запустите run.bat» -- не ответ.

        run-ssl.bat именно это и отвечал на свежей распаковке: человек, которому
        нужен планшет, упирался в предложение запустить сначала что-то другое.
        Каждый запускающий файл либо сам умеет искать питон, либо честно
        передаёт работу тому, кто умеет.
        """
        for name in BATS:
            text = raw(name).decode("ascii")
            own = "for %%P in (" in text
            passes_on = "call " in text and "run.bat" in text
            self.assertTrue(own or passes_on, name)
            self.assertNotIn("Run run.bat first", text, name)


    def test_source_launcher_accepts_only_supported_python(self):
        """Source-mode bootstrap must not silently accept 3.13/3.14.

        The Windows OCR dependency currently has wheels for the supported
        3.12 runtime. Accepting a newer interpreter only moves the failure to
        pip and makes it look like a broken release.
        """
        text = raw("run.bat").decode("ascii")
        self.assertIn("sys.version_info[:2] == (3, 12)", text)
        self.assertNotIn('"py -3"', text)

    def test_the_launcher_is_asked_before_the_bare_name(self):
        """«python» на Windows 11 ведёт в магазин, «py» -- в питон.

        Смотреть надо на сам перебор, а не на весь файл: слово «python» есть и
        в пояснении сверху, и оно там стоит раньше.
        """
        line = [s for s in raw("run.bat").decode("ascii").splitlines()
                if s.strip().startswith("for %%P in")]
        self.assertEqual(len(line), 1, "перебор питонов не нашёлся")
        self.assertLess(line[0].index('"py -3'), line[0].index('"python"'))

    def test_a_ready_project_environment_needs_no_system_python(self):
        """After the first setup, moving or reopening the project must work.

        The machine can have Python only inside `.venv`; rejecting that before
        `start.py` gets a chance to inspect it made a healthy checkout refuse
        to launch.
        """
        text = raw("run.bat").decode("ascii")
        ready = text.index('.venv\\Scripts\\python.exe')
        system = text.index('for %%P in ("py -3.12"')
        self.assertLess(ready, system)
        self.assertIn('import fastapi, uvicorn', text)

    def test_uv_managed_python_is_discoverable(self):
        """uv installs may be intentionally absent from PATH and py -3.12."""
        text = raw("run.bat").decode("ascii")
        self.assertIn('py -V:Astral/CPython3.12', text)
        self.assertIn('uv python find 3.12', text)
        self.assertIn('uv python install 3.12', text)

    def test_no_python_message_points_to_the_no_prerequisite_release(self):
        text = raw("run.bat").decode("ascii").lower()
        self.assertIn("self-contained portable release", text)

    def test_api_mode_can_run_without_opening_a_browser(self):
        batch = raw("run.bat").decode("ascii")
        self.assertIn('"api" set "MTGH_EXTRA=no-browser"', batch)
        self.assertIn('"api-lan" set "MTGH_HOST=0.0.0.0"', batch)
        self.assertIn('"api-lan" if not defined MTGH_API_TOKEN', batch)
        with io.open(os.path.join(ROOT, "start.py"), encoding="utf-8") as fh:
            start_text = fh.read()
        self.assertIn('open_browser = "no-browser" not in argv[2:]', start_text)
        self.assertIn('if not ssl and open_browser:', start_text)


class TestStartScript(unittest.TestCase):
    def setUp(self):
        with io.open(os.path.join(ROOT, "start.py"), encoding="utf-8") as fh:
            self.text = fh.read()

    def test_it_settles_the_encoding_before_printing(self):
        self.assertLess(self.text.index("def console_speaks_utf8"),
                        self.text.index("def say"))

    def test_it_keeps_a_log_to_read_afterwards(self):
        """Окно закрылось -- вопрос «что случилось» должен иметь ответ."""
        self.assertIn("setup.log", self.text)

    def test_saying_something_russian_never_kills_the_launch(self):
        """Кодировку вывода выбирает не программа.

        Когда вывод уходит не в консоль, а в канал -- в сборку, в лог, в чужой
        скрипт, -- Python берёт кодировку системы, и на английской Windows это
        cp1252, в которой русского текста нет. Запуск падал ровно на той
        строке, которой рассказывал, что делает: «делаю сертификат» -- и
        UnicodeEncodeError вместо программы.

        Настройка потоков помогает, только если до неё дошли, а половину
        функций зовут напрямую, минуя main. Поэтому печать обязана переживать
        любую кодировку сама.
        """
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "cp1252"
        env.pop("PYTHONUTF8", None)
        done = subprocess.run(
            [sys.executable, "-c",
             "import start; start.say('[setup] delaju: \u0434\u0435\u043b\u0430\u044e');"
             " print('ALIVE')"],
            cwd=ROOT, env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(done.returncode, 0,
                         "запуск умер на собственном сообщении:\n%s"
                         % done.stderr[-600:])
        self.assertIn("ALIVE", done.stdout)

    def test_children_are_told_to_speak_utf8(self):
        """Запуск зовёт другие скрипты, и они тоже говорят по-русски.

        make_cert.py, build_db.py печатают сообщения кириллицей. Если ребёнку
        достанется кодировка системы, он умрёт на первом же сообщении -- уже
        сделав работу, -- а человек увидит «шаг закончился ошибкой» вместо
        самой ошибки. Ровно так и падала сборка: сертификат выписывался, а
        строка «HTTPS готов.» убивала процесс.

        Наследования тут мало: переменные ставит main, а prepare_ssl и
        соседей зовут напрямую. Поэтому окружение для ребёнка собирается
        явно.
        """
        env = start.child_env()
        self.assertEqual(env.get("PYTHONUTF8"), "1")
        self.assertEqual(env.get("PYTHONIOENCODING"), "utf-8")

    def test_the_certificate_script_survives_a_foreign_codepage(self):
        """Его зовут и вручную из README, и из запуска -- умирать ему нельзя."""
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "cp1252"
        env.pop("PYTHONUTF8", None)
        done = subprocess.run(
            [sys.executable, "-c",
             "import make_cert; print('ALIVE')"],
            cwd=ROOT, env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr[-500:])
        self.assertIn("ALIVE", done.stdout)

    def test_the_server_starts_even_when_output_cannot_take_russian(self):
        """Адрес для планшета печатается на импорте -- до того, как сервер жив.

        В режиме «открыт в сеть» app.main печатает адреса ещё при загрузке
        модуля. Если вывод уходит в канал, Python берёт кодировку системы, и
        на английской Windows это cp1252, где кириллицы нет: сообщение об
        адресе роняло сервер целиком, ещё до старта. Со стороны это выглядит
        как «программа не запускается», без единого слова о причине -- так и
        падала проверка готовой сборки.
        """
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "cp1252"
        env.pop("PYTHONUTF8", None)
        env["MTGH_HOST"] = "0.0.0.0"
        env["MTGH_PORT"] = "18765"
        env["MTGH_SCHEME"] = "http"
        done = subprocess.run(
            [sys.executable, "-c", "import app.main; print('ALIVE')"],
            cwd=ROOT, env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=180)
        self.assertEqual(done.returncode, 0,
                         "сервер не пережил собственное приветствие:\n%s"
                         % done.stderr[-700:])
        self.assertIn("ALIVE", done.stdout)

    # Стандартная библиотека, которой здесь можно пользоваться, и свои файлы.
    # Свои -- можно: они лежат рядом с start.py и сами ничего не требуют, что
    # отдельно проверяется ниже. Всё остальное означало бы «сначала поставьте
    # пакет», а ставить его нечем: окружения ещё нет.
    ALLOWED = ("os", "shutil", "subprocess", "sys", "time", "ctypes", "json",
               "urllib")
    OURS = ("app", "netutil")

    def _imports(self, text):
        """Оба вида импорта: `import X` и `from X import ...`.

        Раньше считался только первый, и проверка не видела ровно того, чем
        сторонний пакет обычно и втаскивают: `from requests import get`.
        """
        names = []
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("import "):
                names.append(line.split()[1].split(".")[0])
            elif line.startswith("from ") and " import " in line:
                head = line.split()[1]
                if head.startswith("."):
                    continue
                names.append(head.split(".")[0])
        return names

    def test_it_uses_only_the_standard_library(self):
        """Запускается системным питоном: ставить ему нечего."""
        for name in self._imports(self.text):
            if name == "__future__":
                continue
            self.assertIn(name, self.ALLOWED + self.OURS, name)

    def test_what_it_pulls_in_is_also_plain_python(self):
        """Свой модуль, который тянет start.py, тоже живёт на stdlib.

        Проверка обновлений вынесена в app/update.py ради тестов, и через
        неё в запуск до создания окружения мог бы приехать сторонний пакет.
        Тогда программа не стартовала бы с сообщением про отсутствующий
        модуль -- там, где пользователь ждёт свою коллекцию.
        """
        with open(os.path.join(ROOT, "app", "update.py"), encoding="utf-8") as fh:
            text = fh.read()
        for name in self._imports(text):
            if name == "__future__":
                continue
            self.assertIn(name, self.ALLOWED + ("re", "zipfile", "typing"), name)


if __name__ == "__main__":
    unittest.main()
