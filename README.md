# Тесты корзины Yupe

Автотесты проверяют гостевую корзину [демомагазина Yupe](https://demo.yupe.ru/store/smartfony). HTTP-тесты проверяют добавление и удаление смартфонов, количество и стоимость позиций. Браузерный тест на Playwright проверяет, как меняются эти значения при нажатии кнопок «+» и «−» без перезагрузки страницы.

## Ошибка счётчика «Итого»

Если добавить по одному iPhone и Samsung, а затем нажать «+» у каждого, в корзине будет четыре смартфона. Счётчик в шапке показывает **4**, сумма пересчитывается до **215 960 ₽**, но в нижней строке остаётся **«Итого: 2 товар(ов)»**. Ошибка воспроизведена в Microsoft Edge.

[Шаги воспроизведения](report/ui-opencode.md) · [Скриншот корзины](https://github.com/annabondarenko1/qa-harness/releases/download/submission-2026-12-14/04-full-cart.png)

## Запуск

Для HTTP-тестов нужен Python 3.11 или новее. Для браузерного теста дополнительно нужны Microsoft Edge и Playwright. Команды для PowerShell:

~~~powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python tests/cart.py live
python tests/cart.py gate
~~~

`live` выполняет семь шагов в новой гостевой корзине. `gate` сверяет результат с YAML-контрактами и проверяет, что с начала прогона прошло не больше 30 минут.

~~~powershell
python -m pip install "playwright>=1.50,<2"
python tests/test_ui_opencode.py
~~~

Браузерный тест возвращает код `0`, если значения совпали, `1` при расхождении и `2`, если проверку не удалось завершить. Команда `python tests/ui_browser_controls.py` запускает тот же тест на двух локальных версиях корзины. На исправной версии ожидается код `0`, на версии с зависшим счётчиком — `1`.

## OpenCode и результаты

В проекте использован OpenCode 1.19.6. Для него настроены три роли: изучение источников, подготовка тестов и независимое ревью. Командой `/star-ui` OpenCode создал и запустил тест кнопок количества. Исходники и протоколы собраны в [results/](results/README.md).

[Правила](docs/test-rules.md) · [Контракты](checks/) · [Чек-лист проекта](docs/checklist.md) · [Результаты прогонов и скриншоты](https://github.com/annabondarenko1/qa-harness/releases/tag/submission-2026-12-14)
