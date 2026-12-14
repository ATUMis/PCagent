"""Запуск из корня проекта: python -I -B .github/scripts/run_tests.py"""

import os
import re
import sys
import unittest
from pathlib import Path


class TestResult(unittest.TextTestResult):
    """Дополняет стандартный отчёт списком успешных проверок."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.passed = []

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed.append(test)


def publish(markdown):
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as file:
            print(markdown, file=file)
    else:
        print(markdown)


def no_tests(reason):
    print(reason, file=sys.stderr)
    publish(f"## Тесты не запущены\n\n{reason}")
    return 1


def main():
    if not Path("tests").is_dir():
        return no_tests("Нет каталога `tests/`. Проверьте наличие тестов из PR #12.")

    suite = unittest.defaultTestLoader.discover("tests")
    result = unittest.TextTestRunner(verbosity=2, resultclass=TestResult).run(suite)
    if not result.testsRun and result.wasSuccessful():
        return no_tests("В `tests/` не найдено ни одной проверки.")
    if result.wasSuccessful() and len(result.skipped) == result.testsRun:
        return no_tests(f"Все проверки пропущены (SKIP: {len(result.skipped)}).")

    groups = {
        "FAIL": [test for test, _ in result.failures],
        "ERROR": [test for test, _ in result.errors],
        "UNEXPECTED SUCCESS": result.unexpectedSuccesses,
        "EXPECTED FAILURE": [test for test, _ in result.expectedFailures],
        "SKIP": [test for test, _ in result.skipped],
        "PASS": result.passed,
    }
    lines = [
        f"## PCagent · выполнено тестов: {result.testsRun}",
        "",
        " · ".join(f"**{key}** {len(items)}" for key, items in groups.items()
                   if items or key in {"PASS", "FAIL", "ERROR"}),
        "",
        "| Результат | Тест |",
        "| --- | --- |",
    ]
    for status, tests in groups.items():
        for test in tests:
            # Подробности исключений оставляем в логе, в Markdown выводим только имя.
            name = re.sub(r"[^\w.-]", "_", test.id())
            lines.append(f"| {status} | `{name}` |")
    lines.extend(["", "Повторить локально — `python -I -B .github/scripts/run_tests.py`"])
    publish("\n".join(lines))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
