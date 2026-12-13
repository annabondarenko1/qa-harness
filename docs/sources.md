# Откуда взяты ожидания

## Выбор смартфонов

Для TC-01…07 источник тестовых данных — [категория «Смартфоны» на демостенде](https://demo.yupe.ru/store/smartfony). При подготовке сценария каталог показал iPhone 6 Plus 128 ГБ (ID 7) и Samsung Galaxy S6 Duos 64 ГБ (ID 9). Состав каталога может меняться. Для повторного прогона возьми фактические ID и названия из поля `products` нового отчёта, а цены — из строк корзины.

## Поведение корзины

[Официальная документация](https://docs.yupe.ru/) ведёт в Yupe Brain. Раздел [«Настройка тестового окружения»](https://brain.yupe.ru/books/yupe-web/page/nastroika-testovogo-okruzeniya) описывает Codeception и каталог tests/ самого проекта. Здесь сохранена организация тестов в tests/, а внешний HTTP-клиент позволяет проверить развернутый магазин без развёртывания PHP и БД. Документация не устанавливает формулу суммы. Её проверяем по коду и снимкам стенда.

Использована ревизия [ba08d17](https://github.com/yupe/yupe/tree/ba08d17f4455446e820ffeca408728e8d568b29b). Ревизия демостенда неизвестна.

| Правило | Источник и следствие |
|---|---|
| CART-001 | [CartController.php, строки 48–124](https://github.com/yupe/yupe/blob/ba08d17f4455446e820ffeca408728e8d568b29b/protected/modules/cart/controllers/CartController.php#L48-L124) — actionAdd по умолчанию добавляет единицу, actionUpdate принимает новое количество, actionDelete удаляет позицию по ключу. |
| CART-001, COUNT-001 | [EShoppingCart.php](https://github.com/yupe/yupe/blob/ba08d17f4455446e820ffeca408728e8d568b29b/protected/modules/cart/components/shopping-cart/EShoppingCart.php#L91) — put прибавляет старое количество, getItemsCount суммирует единицы по всем строкам. |
| SUM-001 | В том же файле getCost со строки 199 складывает суммы позиций и учитывает скидку. Для сценария без дополнительной скидки сверяем строки с .js-cart__subtotal из [виджета](https://github.com/yupe/yupe/blob/ba08d17f4455446e820ffeca408728e8d568b29b/themes/shop/views/cart/widgets/ShoppingCartWidget/shoppingCart.php). |
| EMPTY-001, SUM-001 | [Представление корзины](https://github.com/yupe/yupe/blob/ba08d17f4455446e820ffeca408728e8d568b29b/themes/shop/views/cart/cart/index.php#L21) — заголовок пустого состояния и поля position-price, position-count, position-sum-price. |
| SITE-001, EVID-001 | Ограничения этого учебного проекта. |

Для повторной сверки запусти python tools/sources.py. Вывод содержит названия методов и номера строк. Для локального изучения можно клонировать https://github.com/yupe/yupe в соседний каталог и открыть указанную ревизию.
