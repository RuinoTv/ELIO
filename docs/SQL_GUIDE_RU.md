# ELIO: PostgreSQL на защите проекта

## Установка публичной санитизированной версии

Для новой установки не нужен доступ к исходной рабочей базе или личной резервной копии. Подготовьте новую пустую локальную `elio_demo`, настройте собственный `.env` по `.env.example` и выполните из корня проекта:

```powershell
.\.venv\Scripts\python.exe -B -m scripts.setup_demo --database elio_demo
```

Установщик выполняет в одной транзакции `database/setup/001_schema.sql`, `002_constraints_and_indexes.sql`, `003_views.sql`, `004_demo_data.sql`, `005_demo_accounts.sql`, затем три файла `database/educational/`. Он проверяет реальное имя и пустоту базы, не удаляет существующие объекты и не переустанавливает заполненную базу. При ошибке вся установка откатывается. Разрешены только `elio_demo` и отдельная `elio_github_setup_test`. Исторические миграции после этого **не запускаются**: их изменения уже присутствуют.

Это санитизированная копия **структуры**, а не экспорт реальных строк. Имена и контакты, документы, заметки, описания, ссылки платежей и зарплаты созданы заново. Строки source не публикуются. В `employee_details_view` остаётся поле зарплаты, но во всех демонстрационных записях оно равно условной единице. В аккаунты записаны только новые PBKDF2-хэши; их связь с ролями сохранена. Публичные учебные логины `TR` и `Timur` и пароль указаны в README; не используйте их в реальной эксплуатации.

Набор содержит 15 номеров, 5 гостей, 10 сотрудников, 5 бронирований, 4 платежа, 4 задания уборки, 8 смен (включая ночную), дополнительных участников и предпочтения. Даты seed вычисляются от дня установки. Для повторной демонстрации через несколько дней выбирайте подходящие текущие даты в приложении; установщик не сдвигает существующие записи автоматически.

### Учебная часть

Учебные объекты сохранены по решению автора отдельно от гостиничной схемы:

| Файл / объект | Назначение |
|---|---|
| `database/educational/001_student_demo_table.sql` | Исходная структура sql_studentter_demo и три вымышленных студента |
| `ulken_san(a integer,b integer)` | Возвращает больший аргумент как text, при равенстве — сообщение |
| `bagany_anyqtau(ball integer)` | Текстовая оценка по порогам 90/70/50 |
| `sandar_kosyndysy(n integer)` | Сумма целых от 1 до n циклом |
| `shitat_so_skidkoi(price numeric,quantity integer)` | price × quantity × 0.90; учебный расчёт скидки, не функция расчёта ELIO |
| `bagany_zhangartu(p_student_id integer,p_zhana_baga integer)` | Обновляет только bagasy строки sql_studentter_demo; не изменяет гостиничные таблицы |

Четыре функции находятся в `002_functions.sql`, процедура — в `003_procedures.sql`. Тела перенесены из проверенной тестовой схемы без изменения алгоритмов. Они не вызываются приложением. Для учебного показа процедуры используйте только собственную демонстрационную базу; не путайте её с readonly-файлами наблюдения ниже.

## 1. Что проверено и где проходит демонстрация

Документ подготовлен по фактическим запросам и сервисам проекта и по метаданным **только `RRRT_reservation_service_test`**, проверенным 20 ноября 2026 года в транзакции READ ONLY. Обнаружены **11 обычных таблиц в public (10 таблиц ELIO и одна дополнительная учебная)** и **2 представления**. Перечень ниже не угадан по интерфейсу.

**База публичной демонстрации — `elio_demo`, созданная из нового санитизированного комплекта.** Рабочая база не нужна для установки и не должна использовать публичные демонстрационные аккаунты. Комплект сохраняет проверенную структуру тестовой копии, но не переносит её строки.

`RRRT_reservation_service_test` — одноразовая интеграционная копия, не база для реальных гостей. Убедитесь, что ELIO и Query Tool наблюдают **одну и ту же** базу. Иначе новые записи закономерно не появятся в результатах.

В `sql_demo/` находятся только запросы наблюдения. Каждый файл обёрнут в `BEGIN READ ONLY; ... COMMIT;`, не меняет таблицы и не создаёт объекты. Вход, регистрацию, бронь, оплату и смену статусов выполняет **ELIO**, а pgAdmin показывает результат. В файлах нет паролей, хэшей или значений документов. Контактные поля гостей выводятся только для необходимой демонстрации; не распространяйте скриншоты с реальными персональными данными.

## 2. Как объяснить устройство базы

| Категория | Объекты | Роль |
|---|---|---|
| Гостиничные справочники | `guests`, `rooms` | Контактные лица и номерной фонд |
| Операционные данные | `bookings`, `payments`, `room_cleaning`, `work_shifts`, `booking_occupants`, `booking_preferences` | Работа гостиницы и история |
| Кадры и доступ | `employees`, `elio_users` | Сотрудник отдельно от аккаунта; роль и активность проверяются сервисами |
| Представления | `booking_details_view`, `employee_details_view` | Сохранённые SELECT, не независимые копии записей |
| Дополнительная учебная таблица | `sql_studentter_demo` | Найдена в тестовой базе, но не используется рабочими модулями ELIO |

### Реальные внешние ключи

```mermaid
erDiagram
    guests ||--o{ bookings : "gost_id"
    rooms ||--o{ bookings : "komnata_id"
    bookings ||--o{ payments : "bron_id"
    bookings ||--o{ booking_occupants : "bron_id"
    bookings ||--o| booking_preferences : "bron_id"
    rooms ||--o{ room_cleaning : "komnata_id"
    employees ||--o{ room_cleaning : "sotrudnik_id"
    employees ||--o{ work_shifts : "sotrudnik_id"
    employees o|--o| elio_users : "employee_id UNIQUE, nullable"
```

Последняя связь необязательна с обеих сторон: сотрудник может не иметь аккаунта; Owner имеет `employee_id=NULL`. Для employee/admin ограничение требует ссылку на сотрудника. Присутствие роли admin в ограничении базы не означает наличие отдельного рабочего Admin-панеля с разрешениями: модель доступа приложения определена в `services/permissions.py`.

У представлений нет собственных внешних ключей; они не добавлены в ER-диаграмму как самостоятельные связи. У `sql_studentter_demo` внешних ключей не обнаружено. Таблицы платежей и участников связаны с гостями **через bookings**, а не через выдуманный `payments.gost_id`.

## 3. Полный справочник таблиц

Ниже `NOT NULL = да` означает обязательное значение. «Нет DEFAULT» не означает разрешённый NULL: смотрите отдельный столбец. `GENERATED ALWAYS AS IDENTITY` — реальный режим идентификаторов, а не придуманное значение по умолчанию. Значения типов получены через `format_type`, включая длины строк и точность numeric. Денежные значения в запросах интерфейса показаны в тенге, однако сама схема не содержит отдельного столбца валюты.

### 3.1. `guests`

Гости — основные взрослые контактные лица бронирований. Дети и сопровождающие хранятся отдельно в booking_occupants.

| Столбец | Фактический тип PostgreSQL | NOT NULL | DEFAULT / identity | Назначение |
|---|---|---|---|---|
| `gost_id` | `integer` | да | `GENERATED ALWAYS AS IDENTITY` | Идентификатор основного гостя |
| `imya` | `character varying(60)` | да | `Нет DEFAULT` | Имя |
| `familiya` | `character varying(60)` | да | `Нет DEFAULT` | Фамилия |
| `data_rozhdeniya` | `date` | да | `Нет DEFAULT` | Дата рождения; не нужна для публичного SQL-показа |
| `telefon` | `character varying(20)` | да | `Нет DEFAULT` | Контактный телефон |
| `pochta` | `character varying(120)` | да | `Нет DEFAULT` | Электронная почта |
| `nomer_dokumenta` | `character varying(40)` | да | `Нет DEFAULT` | Номер документа: чувствительное поле, значения не выводить |
| `grazhdanstvo` | `character varying(60)` | да | `Нет DEFAULT` | Гражданство |
| `gorod` | `character varying(80)` | да | `Нет DEFAULT` | Город |
| `data_registracii` | `date` | да | `CURRENT_DATE` | Дата регистрации гостя |
| `vip_status` | `boolean` | да | `false` | Признак VIP; в текущей форме регистрации не задаётся |

Ограничения (NOT NULL уже отражён в таблице):

- `chk_guest_adult_at_registration`: `CHECK ((data_rozhdeniya <= ((data_registracii - '18 years'::interval))::date))`.
- `chk_guest_phone`: `CHECK (((telefon)::text ~ '^\+7 7[0-9]{2} [0-9]{3} [0-9]{2} [0-9]{2}$'::text))`.
- `guests_nomer_dokumenta_key`: `UNIQUE (nomer_dokumenta)`.
- `guests_pkey`: `PRIMARY KEY (gost_id)`.
- `guests_pochta_key`: `UNIQUE (pochta)`.
- `guests_telefon_key`: `UNIQUE (telefon)`.

### 3.2. `rooms`

Номерной фонд и текущий операционный статус каждого номера. Доступность на даты дополнительно рассчитывается по bookings.

| Столбец | Фактический тип PostgreSQL | NOT NULL | DEFAULT / identity | Назначение |
|---|---|---|---|---|
| `komnata_id` | `integer` | да | `GENERATED ALWAYS AS IDENTITY` | Идентификатор номера |
| `nomer_komnaty` | `character varying(10)` | да | `Нет DEFAULT` | Номер комнаты для пользователя |
| `etazh` | `smallint` | да | `Нет DEFAULT` | Этаж |
| `kategoriya` | `character varying(20)` | да | `Нет DEFAULT` | Категория |
| `vmestimost` | `smallint` | да | `Нет DEFAULT` | Вместимость |
| `cena_za_noch` | `numeric(10,2)` | да | `Нет DEFAULT` | Тариф за ночь |
| `status` | `character varying(20)` | да | `'available'::character varying` | Операционный статус номера |
| `trebuemyi_uroven_dostupa` | `smallint` | да | `Нет DEFAULT` | Существующее поле требуемого уровня доступа; не заменяет permissions.py |
| `data_poslednei_uborki` | `date` | нет | `Нет DEFAULT` | Дата последнего подтверждения уборки |
| `opisanie` | `text` | нет | `Нет DEFAULT` | Описание номера |

Ограничения (NOT NULL уже отражён в таблице):

- `rooms_cena_za_noch_check`: `CHECK ((cena_za_noch > (0)::numeric))`.
- `rooms_etazh_check`: `CHECK (((etazh >= 1) AND (etazh <= 3)))`.
- `rooms_kategoriya_check`: `CHECK (((kategoriya)::text = ANY (ARRAY[('Economy'::character varying)::text, ('Business'::character varying)::text, ('Luxury'::character varying)::text])))`.
- `rooms_nomer_komnaty_key`: `UNIQUE (nomer_komnaty)`.
- `rooms_pkey`: `PRIMARY KEY (komnata_id)`.
- `rooms_status_check`: `CHECK (((status)::text = ANY (ARRAY[('available'::character varying)::text, ('occupied'::character varying)::text, ('reserved'::character varying)::text, ('cleaning'::character varying)::text, ('maintenance'::character varying)::text])))`.
- `rooms_trebuemyi_uroven_dostupa_check`: `CHECK (((trebuemyi_uroven_dostupa >= 1) AND (trebuemyi_uroven_dostupa <= 5)))`.
- `rooms_vmestimost_check`: `CHECK (((vmestimost >= 1) AND (vmestimost <= 5)))`.

### 3.3. `bookings`

Бронирования: основной гость, номер, плановые даты, состав группы, стоимость и текущий статус.

| Столбец | Фактический тип PostgreSQL | NOT NULL | DEFAULT / identity | Назначение |
|---|---|---|---|---|
| `bron_id` | `integer` | да | `GENERATED ALWAYS AS IDENTITY` | Идентификатор бронирования |
| `gost_id` | `integer` | да | `Нет DEFAULT` | Идентификатор основного гостя |
| `komnata_id` | `integer` | да | `Нет DEFAULT` | Идентификатор номера |
| `data_broni` | `date` | да | `CURRENT_DATE` | Дата создания бронирования (date, не timestamp) |
| `data_zaezda` | `date` | да | `Нет DEFAULT` | Плановая дата заезда |
| `data_viezda` | `date` | да | `Нет DEFAULT` | Плановая дата выезда; правая граница исключается |
| `vzroslye` | `smallint` | да | `1` | Количество взрослых, включая основного гостя |
| `deti` | `smallint` | да | `0` | Количество детей |
| `itogovaya_cena` | `numeric(12,2)` | да | `Нет DEFAULT` | Итоговая стоимость бронирования |
| `status_broni` | `character varying(20)` | да | `'reserved'::character varying` | Текущий статус бронирования |
| `osobye_pozhelaniya` | `text` | нет | `Нет DEFAULT` | Особые пожелания |

Ограничения (NOT NULL уже отражён в таблице):

- `bookings_deti_check`: `CHECK ((deti >= 0))`.
- `bookings_itogovaya_cena_check`: `CHECK ((itogovaya_cena > (0)::numeric))`.
- `bookings_no_active_room_overlap`: `EXCLUDE USING gist (komnata_id WITH =, daterange(data_zaezda, data_viezda, '[)'::text) WITH &&) WHERE (((status_broni)::text = ANY ((ARRAY['reserved'::character varying, 'checked_in'::character varying])::text[])))`.
- `bookings_pkey`: `PRIMARY KEY (bron_id)`.
- `bookings_status_broni_check`: `CHECK (((status_broni)::text = ANY (ARRAY[('reserved'::character varying)::text, ('checked_in'::character varying)::text, ('checked_out'::character varying)::text, ('cancelled'::character varying)::text])))`.
- `bookings_vzroslye_check`: `CHECK ((vzroslye >= 1))`.
- `chk_booking_date_before_arrival`: `CHECK ((data_broni <= data_zaezda))`.
- `chk_booking_dates`: `CHECK ((data_viezda > data_zaezda))`.
- `fk_booking_guest`: `FOREIGN KEY (gost_id) REFERENCES guests(gost_id)`.
- `fk_booking_room`: `FOREIGN KEY (komnata_id) REFERENCES rooms(komnata_id)`.

`bookings_no_active_room_overlap` использует диапазон `[data_zaezda, data_viezda)`: день выезда не занят. Запрещено пересечение одного номера у `reserved` и `checked_in`; соседние заезды допустимы. Физического удаления при отмене нет: статус `cancelled` сохраняет строку. Ограничение не проверяет текущее состояние комнаты — это дополнительно делает сервис.

### 3.4. `payments`

История платежей, каждый из которых связан с бронированием. Состояние платежа отделено от статуса проживания.

| Столбец | Фактический тип PostgreSQL | NOT NULL | DEFAULT / identity | Назначение |
|---|---|---|---|---|
| `platezh_id` | `integer` | да | `GENERATED ALWAYS AS IDENTITY` | Идентификатор платежа |
| `bron_id` | `integer` | да | `Нет DEFAULT` | Идентификатор бронирования |
| `data_platezha` | `timestamp without time zone` | да | `CURRENT_TIMESTAMP` | Дата и время платежа |
| `summa` | `numeric(12,2)` | да | `Нет DEFAULT` | Сумма платежа |
| `sposob_oplaty` | `character varying(20)` | да | `Нет DEFAULT` | Способ оплаты |
| `status_platezha` | `character varying(20)` | да | `Нет DEFAULT` | Статус платежа |
| `nomer_tranzakcii` | `character varying(50)` | нет | `Нет DEFAULT` | Необязательный уникальный номер транзакции; демонстрационные запросы его не выводят |
| `primechaniya` | `text` | нет | `Нет DEFAULT` | Примечания; не помещайте сюда секреты и данные документов |

Ограничения (NOT NULL уже отражён в таблице):

- `fk_payment_booking`: `FOREIGN KEY (bron_id) REFERENCES bookings(bron_id)`.
- `payments_nomer_tranzakcii_key`: `UNIQUE (nomer_tranzakcii)`.
- `payments_pkey`: `PRIMARY KEY (platezh_id)`.
- `payments_sposob_oplaty_check`: `CHECK (((sposob_oplaty)::text = ANY (ARRAY[('cash'::character varying)::text, ('card'::character varying)::text, ('online'::character varying)::text])))`.
- `payments_status_platezha_check`: `CHECK (((status_platezha)::text = ANY (ARRAY[('pending'::character varying)::text, ('paid'::character varying)::text, ('refunded'::character varying)::text])))`.
- `payments_summa_check`: `CHECK ((summa > (0)::numeric))`.

### 3.5. `employees`

Кадровые сведения о сотрудниках. Наличие записи сотрудника само по себе не создаёт учётную запись приложения.

| Столбец | Фактический тип PostgreSQL | NOT NULL | DEFAULT / identity | Назначение |
|---|---|---|---|---|
| `sotrudnik_id` | `integer` | да | `GENERATED ALWAYS AS IDENTITY` | Идентификатор сотрудника |
| `imya` | `character varying(60)` | да | `Нет DEFAULT` | Имя |
| `familiya` | `character varying(60)` | да | `Нет DEFAULT` | Фамилия |
| `data_rozhdeniya` | `date` | да | `Нет DEFAULT` | Дата рождения; не нужна для публичного SQL-показа |
| `telefon` | `character varying(20)` | да | `Нет DEFAULT` | Контактный телефон |
| `pochta` | `character varying(120)` | да | `Нет DEFAULT` | Электронная почта |
| `dolzhnost` | `character varying(40)` | да | `Нет DEFAULT` | Должность; не равна user_role |
| `data_priema` | `date` | да | `Нет DEFAULT` | Дата приёма |
| `zarplata` | `numeric(12,2)` | да | `Нет DEFAULT` | Зарплата; не показывается демонстрационными запросами |
| `chasov_v_nedelyu` | `smallint` | да | `Нет DEFAULT` | Часы работы в неделю |
| `uroven_dostupa` | `smallint` | да | `Нет DEFAULT` | Существующий числовой уровень; не заменяет авторизацию сервисов |
| `status_sotrudnika` | `character varying(20)` | да | `'active'::character varying` | Кадровый статус |
| `telefon_ekstrennogo_kontakta` | `character varying(20)` | нет | `Нет DEFAULT` | Необязательный телефон экстренного контакта; не выводится в демо |

Ограничения (NOT NULL уже отражён в таблице):

- `chk_employee_adult_at_hire`: `CHECK ((data_rozhdeniya <= ((data_priema - '18 years'::interval))::date))`.
- `chk_employee_emergency_phone`: `CHECK (((telefon_ekstrennogo_kontakta IS NULL) OR ((telefon_ekstrennogo_kontakta)::text ~ '^\+7 7[0-9]{2} [0-9]{3} [0-9]{2} [0-9]{2}$'::text)))`.
- `chk_employee_phone`: `CHECK (((telefon)::text ~ '^\+7 7[0-9]{2} [0-9]{3} [0-9]{2} [0-9]{2}$'::text))`.
- `employees_chasov_v_nedelyu_check`: `CHECK (((chasov_v_nedelyu >= 10) AND (chasov_v_nedelyu <= 60)))`.
- `employees_dolzhnost_check`: `CHECK (((dolzhnost)::text = ANY (ARRAY[('Manager'::character varying)::text, ('Administrator'::character varying)::text, ('Receptionist'::character varying)::text, ('Housekeeper'::character varying)::text, ('Housekeeping Supervisor'::character varying)::text, ('Security Guard'::character varying)::text, ('Maintenance Worker'::character varying)::text])))`.
- `employees_pkey`: `PRIMARY KEY (sotrudnik_id)`.
- `employees_pochta_key`: `UNIQUE (pochta)`.
- `employees_status_sotrudnika_check`: `CHECK (((status_sotrudnika)::text = ANY (ARRAY[('active'::character varying)::text, ('on_leave'::character varying)::text, ('probation'::character varying)::text, ('dismissed'::character varying)::text])))`.
- `employees_telefon_key`: `UNIQUE (telefon)`.
- `employees_uroven_dostupa_check`: `CHECK (((uroven_dostupa >= 1) AND (uroven_dostupa <= 5)))`.
- `employees_zarplata_check`: `CHECK ((zarplata > (0)::numeric))`.

### 3.6. `elio_users`

Учётные записи приложения и поля контроля доступа. Содержимое password_hash и служебные сведения сеанса не демонстрируются.

| Столбец | Фактический тип PostgreSQL | NOT NULL | DEFAULT / identity | Назначение |
|---|---|---|---|---|
| `user_id` | `integer` | да | `GENERATED ALWAYS AS IDENTITY` | Идентификатор учётной записи |
| `employee_id` | `integer` | нет | `Нет DEFAULT` | Связанный сотрудник; для Owner — NULL |
| `username` | `character varying(50)` | да | `Нет DEFAULT` | Имя входа; уникальность без учёта регистра обеспечена индексом |
| `password_hash` | `text` | да | `Нет DEFAULT` | Хэш пароля; это не открытый пароль, значения не показывать |
| `user_role` | `character varying(20)` | да | `Нет DEFAULT` | Роль приложения: owner / employee / admin |
| `is_active` | `boolean` | да | `true` | Активность аккаунта |
| `created_at` | `timestamp with time zone` | да | `CURRENT_TIMESTAMP` | Время создания аккаунта с часовым поясом |
| `last_login` | `timestamp with time zone` | нет | `Нет DEFAULT` | Время последнего успешного входа с часовым поясом |
| `must_change_password` | `boolean` | да | `false` | Необходимость сменить временный пароль |
| `session_version` | `bigint` | да | `0` | Счётчик отзыва старых сеансов; не пользовательская настройка |

Ограничения (NOT NULL уже отражён в таблице):

- `chk_elio_employee_role`: `CHECK (((((user_role)::text = 'owner'::text) AND (employee_id IS NULL)) OR (((user_role)::text = ANY (ARRAY[('employee'::character varying)::text, ('admin'::character varying)::text])) AND (employee_id IS NOT NULL))))`.
- `chk_elio_role`: `CHECK (((user_role)::text = ANY (ARRAY[('employee'::character varying)::text, ('admin'::character varying)::text, ('owner'::character varying)::text])))`.
- `elio_users_employee_id_key`: `UNIQUE (employee_id)`.
- `elio_users_pkey`: `PRIMARY KEY (user_id)`.
- `fk_elio_employee`: `FOREIGN KEY (employee_id) REFERENCES employees(sotrudnik_id) ON DELETE RESTRICT`.

Дополнительные уникальные индексы, не оформленные как UNIQUE-ограничение:

- `uq_elio_username`: `CREATE UNIQUE INDEX uq_elio_username ON public.elio_users USING btree (lower((username)::text))`.

Должность Receptionist и статус active проверяются приложением по текущей строке employees; соответствующего ограничения на эти два поля в elio_users нет. Аккаунт одного сотрудника уникален, имя входа уникально без учёта регистра. Единственность первого Owner обеспечивает сервис bootstrap с транзакционной блокировкой; отдельного UNIQUE по роли owner в проверенной схеме нет. Сами значения password_hash и служебные данные не входят в демонстрационные SELECT.

### 3.7. `room_cleaning`

Задания и история уборки, связанные с номером и назначенным сотрудником.

| Столбец | Фактический тип PostgreSQL | NOT NULL | DEFAULT / identity | Назначение |
|---|---|---|---|---|
| `uborka_id` | `integer` | да | `GENERATED ALWAYS AS IDENTITY` | Идентификатор задания уборки |
| `komnata_id` | `integer` | да | `Нет DEFAULT` | Идентификатор номера |
| `sotrudnik_id` | `integer` | да | `Нет DEFAULT` | Идентификатор сотрудника |
| `data_uborki` | `date` | да | `Нет DEFAULT` | Назначенная дата уборки |
| `vremya_nachala` | `time without time zone` | нет | `Нет DEFAULT` | Время начала |
| `vremya_okonchaniya` | `time without time zone` | нет | `Нет DEFAULT` | Время окончания |
| `tip_uborki` | `character varying(20)` | да | `Нет DEFAULT` | Вид уборки |
| `status_uborki` | `character varying(20)` | да | `'scheduled'::character varying` | Статус задания уборки |
| `primechaniya` | `text` | нет | `Нет DEFAULT` | Примечания; не помещайте сюда секреты и данные документов |

Ограничения (NOT NULL уже отражён в таблице):

- `chk_cleaning_times`: `CHECK (((vremya_nachala IS NULL) OR (vremya_okonchaniya IS NULL) OR (vremya_okonchaniya > vremya_nachala)))`.
- `fk_cleaning_employee`: `FOREIGN KEY (sotrudnik_id) REFERENCES employees(sotrudnik_id)`.
- `fk_cleaning_room`: `FOREIGN KEY (komnata_id) REFERENCES rooms(komnata_id)`.
- `room_cleaning_pkey`: `PRIMARY KEY (uborka_id)`.
- `room_cleaning_status_uborki_check`: `CHECK (((status_uborki)::text = ANY (ARRAY[('scheduled'::character varying)::text, ('in_progress'::character varying)::text, ('completed'::character varying)::text, ('cancelled'::character varying)::text])))`.
- `room_cleaning_tip_uborki_check`: `CHECK (((tip_uborki)::text = ANY (ARRAY[('regular'::character varying)::text, ('checkout'::character varying)::text, ('deep_cleaning'::character varying)::text])))`.

Проверка времени допускает NULL, но при двух заполненных временах требует конец позже начала. При завершении через полночь одно поле конца может остаться NULL: точная отметка подтверждения сохраняется в примечаниях с датой и временем. Переходы статусов и единственность открытого задания контролирует сервис, а не отдельное ограничение этой таблицы.

### 3.8. `work_shifts`

Рабочие смены сотрудников, их назначение в зону, время и статус. Ночной интервал интерпретируется сервисом приложения.

| Столбец | Фактический тип PostgreSQL | NOT NULL | DEFAULT / identity | Назначение |
|---|---|---|---|---|
| `smena_id` | `integer` | да | `GENERATED ALWAYS AS IDENTITY` | Идентификатор смены |
| `sotrudnik_id` | `integer` | да | `Нет DEFAULT` | Идентификатор сотрудника |
| `data_smeny` | `date` | да | `Нет DEFAULT` | Дата начала смены |
| `vremya_nachala` | `time without time zone` | да | `Нет DEFAULT` | Время начала |
| `vremya_okonchaniya` | `time without time zone` | да | `Нет DEFAULT` | Время окончания |
| `tip_smeny` | `character varying(20)` | да | `Нет DEFAULT` | Вид смены |
| `rabochaya_zona` | `character varying(50)` | да | `Нет DEFAULT` | Рабочая зона: текст, не отдельный справочник |
| `status_smeny` | `character varying(20)` | да | `'scheduled'::character varying` | Статус смены |
| `primechaniya` | `text` | нет | `Нет DEFAULT` | Примечания; не помещайте сюда секреты и данные документов |

Ограничения (NOT NULL уже отражён в таблице):

- `chk_shift_nonzero`: `CHECK ((vremya_nachala <> vremya_okonchaniya))`.
- `fk_shift_employee`: `FOREIGN KEY (sotrudnik_id) REFERENCES employees(sotrudnik_id)`.
- `work_shifts_pkey`: `PRIMARY KEY (smena_id)`.
- `work_shifts_status_smeny_check`: `CHECK (((status_smeny)::text = ANY (ARRAY[('scheduled'::character varying)::text, ('completed'::character varying)::text, ('absent'::character varying)::text, ('cancelled'::character varying)::text])))`.
- `work_shifts_tip_smeny_check`: `CHECK (((tip_smeny)::text = ANY (ARRAY[('morning'::character varying)::text, ('day'::character varying)::text, ('evening'::character varying)::text, ('night'::character varying)::text])))`.

Проверка БД запрещает только равные времена. Конец раньше начала означает следующий календарный день в OwnerShiftService. База сама не запрещает наложение смен и не ограничивает назначение по активности/зоне: сервис блокирует строки сотрудников, проверяет актуальное состояние и пересечения интервалов scheduled/completed. Смежные интервалы допустимы.

### 3.9. `booking_occupants`

Дополнительные участники проживания: взрослые сопровождающие и дети. Основной гость уже задан в bookings.gost_id и здесь не дублируется.

| Столбец | Фактический тип PostgreSQL | NOT NULL | DEFAULT / identity | Назначение |
|---|---|---|---|---|
| `bron_id` | `integer` | да | `Нет DEFAULT` | Идентификатор бронирования |
| `occupant_number` | `smallint` | да | `Нет DEFAULT` | Позиция дополнительного участника в бронировании |
| `occupant_kind` | `text` | да | `Нет DEFAULT` | adult или child |
| `first_name` | `character varying(60)` | да | `Нет DEFAULT` | Имя дополнительного участника |
| `last_name` | `character varying(60)` | да | `Нет DEFAULT` | Фамилия дополнительного участника |
| `birth_date` | `date` | нет | `Нет DEFAULT` | Дата рождения взрослого; для ребёнка NULL |
| `age_at_arrival` | `smallint` | нет | `Нет DEFAULT` | Возраст ребёнка на момент заезда, от 0 до 17; для взрослого NULL |

Ограничения (NOT NULL уже отражён в таблице):

- `booking_occupants_bron_id_fkey`: `FOREIGN KEY (bron_id) REFERENCES bookings(bron_id) ON DELETE RESTRICT`.
- `booking_occupants_check`: `CHECK ((((occupant_kind = 'adult'::text) AND (birth_date IS NOT NULL) AND (age_at_arrival IS NULL)) OR ((occupant_kind = 'child'::text) AND (birth_date IS NULL) AND (age_at_arrival IS NOT NULL) AND ((age_at_arrival >= 0) AND (age_at_arrival <= 17)))))`.
- `booking_occupants_first_name_check`: `CHECK ((btrim((first_name)::text) <> ''::text))`.
- `booking_occupants_last_name_check`: `CHECK ((btrim((last_name)::text) <> ''::text))`.
- `booking_occupants_occupant_kind_check`: `CHECK ((occupant_kind = ANY (ARRAY['adult'::text, 'child'::text])))`.
- `booking_occupants_occupant_number_check`: `CHECK ((occupant_number > 0))`.
- `booking_occupants_pkey`: `PRIMARY KEY (bron_id, occupant_number)`.

Число дополнительных взрослых должно соответствовать `bookings.vzroslye - 1`, а число детей — `bookings.deti`. Межтабличного ограничения количества в PostgreSQL нет: согласованность контролирует ReservationService в одной транзакции.

### 3.10. `booking_preferences`

Необязательные пожелания к одному бронированию. Отсутствие строки допустимо.

| Столбец | Фактический тип PostgreSQL | NOT NULL | DEFAULT / identity | Назначение |
|---|---|---|---|---|
| `bron_id` | `integer` | да | `Нет DEFAULT` | Идентификатор бронирования |
| `bed_preference` | `text` | нет | `Нет DEFAULT` | single / double / twin либо NULL |
| `sleeping_arrangement` | `character varying(1000)` | нет | `Нет DEFAULT` | Пожелание к размещению спальных мест |
| `child_separate_sleeping_place` | `boolean` | нет | `Нет DEFAULT` | Пожелание отдельного спального места ребёнку |
| `requested_services` | `character varying(1000)` | нет | `Нет DEFAULT` | Текст пожеланий к услугам; не отдельный каталог оплаченных услуг |

Ограничения (NOT NULL уже отражён в таблице):

- `booking_preferences_bed_preference_check`: `CHECK ((bed_preference = ANY (ARRAY['single'::text, 'double'::text, 'twin'::text])))`.
- `booking_preferences_bron_id_fkey`: `FOREIGN KEY (bron_id) REFERENCES bookings(bron_id) ON DELETE RESTRICT`.
- `booking_preferences_pkey`: `PRIMARY KEY (bron_id)`.

### 3.11. `sql_studentter_demo`

Дополнительная учебная таблица, обнаруженная в тестовой копии. Внешних ключей и обращений из бизнес-кода ELIO не найдено. Она не является частью гостиничного рабочего процесса; её фактическое учебное назначение не подтверждалось.

| Столбец | Фактический тип PostgreSQL | NOT NULL | DEFAULT / identity | Назначение |
|---|---|---|---|---|
| `student_id` | `integer` | да | `Нет DEFAULT` | Первичный ключ дополнительной учебной таблицы |
| `aty` | `text` | нет | `Нет DEFAULT` | Текстовое учебное поле; бизнес-смысл в ELIO не определён |
| `bagasy` | `integer` | нет | `Нет DEFAULT` | Числовое учебное поле; бизнес-смысл в ELIO не определён |

Ограничения (NOT NULL уже отражён в таблице):

- `sql_studentter_demo_pkey`: `PRIMARY KEY (student_id)`.

## 4. Представления

### `booking_details_view`

Объединяет `bookings`, `guests`, `rooms` по реальным FK. Используется списком бронирований и запросом последних бронирований Dashboard; расширенная карточка отдельно запрашивает bookings/guests/rooms и платежи. Даты создания бронирования в самом view нет, поэтому `02_bookings.sql` получает `data_broni` непосредственно из bookings.

| Поле view | Тип из метаданных |
|---|---|
| `bron_id` | `integer` |
| `imya_gostya` | `character varying(60)` |
| `familiya_gostya` | `character varying(60)` |
| `nomer_komnaty` | `character varying(10)` |
| `kategoriya` | `character varying(20)` |
| `data_zaezda` | `date` |
| `data_viezda` | `date` |
| `itogovaya_cena` | `numeric(12,2)` |
| `status_broni` | `character varying(20)` |

Фактическое определение (только SELECT, для объяснения):

```sql
SELECT b.bron_id,
    g.imya AS imya_gostya,
    g.familiya AS familiya_gostya,
    r.nomer_komnaty,
    r.kategoriya,
    b.data_zaezda,
    b.data_viezda,
    b.itogovaya_cena,
    b.status_broni
   FROM ((bookings b
     JOIN guests g ON ((g.gost_id = b.gost_id)))
     JOIN rooms r ON ((r.komnata_id = b.komnata_id)));
```

### `employee_details_view`

Представление над `employees`. Найдено в тестовой базе, но текущие сервисы ELIO не обращаются к нему: список сотрудников запрашивается напрямую с LEFT JOIN elio_users. Оно включает зарплату `zarplata`; не выполняйте `SELECT *` по нему во время публичного показа. В демонстрационные скрипты его данные не включены.

| Поле view | Тип из метаданных |
|---|---|
| `sotrudnik_id` | `integer` |
| `imya` | `character varying(60)` |
| `familiya` | `character varying(60)` |
| `dolzhnost` | `character varying(40)` |
| `zarplata` | `numeric(12,2)` |
| `uroven_dostupa` | `smallint` |
| `data_priema` | `date` |
| `status_sotrudnika` | `character varying(20)` |

Фактическое определение (только SELECT, для объяснения):

Определение проверено в `pg_views`: источник — `employees`, перечисленные поля выбираются непосредственно из него. Исполняемый пример с зарплатой намеренно не приводится.

## 5. Что меняет приложение: карта операций

Все операции ниже проходят через сервисы с проверкой выданного сеанса и актуального состояния аккаунта. Соединение psycopg фиксирует успешную транзакцию и откатывает её при исключении. Параметры пользовательского ввода передаются отдельно от SQL, а имена столбцов сортировки выбираются по разрешённому списку.

| Действие в ELIO | INSERT | UPDATE | Что важно показать |
|---|---|---|---|
| Reception регистрирует гостя | `guests` | — | Новый `gost_id`, контакты и дата; документ в публичном SELECT отсутствует |
| Reception подтверждает бронь для существующего гостя | `bookings`, дополнительные строки `booking_occupants`, при наличии пожеланий `booking_preferences` | — | FK `gost_id`, `komnata_id`; `status_broni='reserved'`; физический статус комнаты не меняется |
| Бронь с новым гостем внутри мастера | Те же таблицы и дополнительно `guests` | — | До финального подтверждения данные формы не равны сохранённой записи; при ошибке вся транзакция откатывается |
| Reception принимает платёж | `payments` | — | Автоматический `bron_id`, сумма, способ, статус `paid`; дата по DEFAULT. Статус брони и комнаты не меняется |
| Reception заселяет гостя | — | `bookings.status_broni='checked_in'`, `rooms.status='occupied'` | Только из `reserved`, не раньше плановой даты заезда, обе строки в одной транзакции |
| Reception оформляет выезд | — | `bookings.status_broni='checked_out'`, `rooms.status='cleaning'` | Только из `checked_in`; платёжная проверка не блокирует заселение/выезд |
| Reception подтверждает уборку | При отсутствии открытого задания создаётся завершённая строка `room_cleaning` | При одном открытом задании оно становится `completed`; также `rooms.status='available'`, дата последней уборки | Назначение существующего задания сохраняется; в примечании указывается подтвердивший сотрудник |
| Owner создаёт уборку | `room_cleaning` со статусом `scheduled` | — | Активная горничная Housekeeper, реальный номер; комната при планировании не освобождается |
| Owner начинает/завершает уборку | — | Задание, время/примечания; комната `cleaning` / `available` | Проверяются текущий статус, дата и бронирования. Отмена scheduled → cancelled не освобождает комнату |
| Owner назначает смену | `work_shifts` со статусом `scheduled` | — | Реальный сотрудник, дата, времена, тип и подтверждённая зона |
| Owner редактирует смену | — | Существующая `work_shifts` | Только scheduled, повторная проверка активности, зоны и пересечений |
| Owner завершает смену/отмечает неявку/отменяет | — | `work_shifts.status_smeny` | Только scheduled → completed / absent / cancelled; строка сохраняется |
| Успешный настоящий вход | — | `elio_users.last_login` | Это техническое изменение учётной записи, не гостиничная операция |

Предпочтения не являются оплаченными услугами. Платёжная схема не хранит ссылку возврата на исходный платёж и не поддерживает полноценный журнал частичных возвратов. Если история содержит `refunded`, достоверный остаток может быть неизвестен; не выдавайте его за нулевой. В текущем сценарии создаётся обычный платёж `paid`, возвраты не демонстрируются.

**Операционный статус комнаты и доступность на даты — разные вещи.** Даже `available` не означает отсутствие будущих броней. Мастер проверяет весь интервал проживания и вместимость. На заезд сегодня выбираются физически доступные комнаты; для будущих дат возможны available/reserved при свободном интервале. Occupied, cleaning и maintenance пока консервативно исключены из поиска: точная дата их готовности не хранится.

При повторных/конкурирующих действиях сервисы блокируют строки и перечитывают состояние. Бронирования защищены также PostgreSQL EXCLUDE; пересечение даёт код `23P01`, который приложение показывает как недоступность номера. Уборка блокирует номер до задания, согласованно с Reception. Смены блокируют сотрудников в стабильном порядке, затем смену; интервалы учитывают следующий день. Эти блокировки не заменяют проверки прав.

## 6. Файлы для Query Tool: что и когда показывать

Все файлы расположены в `docs/sql_demo/` относительно корня проекта. Они запускаются без редактирования. Лимит последних строк защищает экран от длинного списка; идентификатор остаётся главным ориентиром. Для старой записи, не попавшей в лимит, используйте фильтры самой ELIO либо попросите преподавателя отдельно обсудить фильтрацию SELECT — не меняйте данные вручную.

| Файл | Когда запускать | Основной результат |
|---|---|---|
| `00_database_overview.sql` | До показа и при сомнении в подключении | `current_database()`, имена таблиц/view, точные количества строк 10 таблиц ELIO. Для дополнительных таблиц — отдельно помеченная оценка статистики, которая не обновляется мгновенно; их записи не раскрываются |
| `01_guests.sql` | После сохранения нового гостя | 50 последних `gost_id` по убыванию, ФИО, телефон, почта, гражданство, город, дата регистрации |
| `02_bookings.sql` | После подтверждения, заселения и выезда | 50 последних `bron_id`, основной гость, комната, дата создания и проживания, состав группы, сумма, статус |
| `03_rooms.sql` | До и после каждого изменения проживания/уборки | Номер, категория, этаж, вместимость, тариф, текущий физический статус и дата уборки |
| `04_payments.sql` | После успешной регистрации оплаты | Последние 50 платежей, `platezh_id`, связанный `bron_id`, сумма, способ, статус, timestamp |
| `05_cleaning.sql` | После подтверждения уборки или операции Owner | До 100 заданий, их назначение, дата, вид, статус, времена и примечания. Ищите комнату и прежний task ID: существующее задание может обновиться без нового INSERT |
| `06_work_shifts.sql` | После просмотра/назначения/редактирования смены Owner | До 100 смен, сотрудник, должность, дата, времена и вычисленные `starts_at`, `ends_at`. Последние два столбца — выражения SELECT, их нет в таблице |
| `07_booking_details.sql` | После брони и изменений её статуса | Существующее `booking_details_view`; дополнительно количество сопровождающих и пожелания. Основной SELECT view расположен последним |

В некоторых версиях pgAdmin в Data Output после целого файла виден только последний набор строк. Тогда выделите **конкретный готовый SELECT целиком, от SELECT до точки с запятой**, и выполните его отдельно. Это всё ещё только чтение. Чтобы проверить имя базы, выполните отдельный имеющийся в каждом файле `SELECT current_database() AS database_name;`. Не выделяйте случайный фрагмент выражения. Для обычного повторного показа можно выполнить файл целиком; его COMMIT закрывает read-only транзакцию, и следующий запуск получает свежие результаты.

У `07_booking_details.sql` дополнительные запросы не выводят имена и даты рождения сопровождающих, а только их количество и вид. Строка preferences появляется, если сервис получил хотя бы одно заполненное пожелание; отсутствие строки без пожеланий — штатный результат. Для одного взрослого без детей дополнительных occupants может не быть. Количество жильцов на уровне группового бронирования видно в `02_bookings.sql`.

## 7. pgAdmin 4: инструкция для начинающего

### Открыть правильное подключение

1. Запустите **pgAdmin 4**. Слева откройте дерево **Servers**.
2. Если сервер уже зарегистрирован, раскройте существующее подключение. Если нет — правой кнопкой по Servers → **Register → Server…**. На вкладке General задайте понятное имя подключения, например «ELIO — защита». На вкладке Connection укажите **параметры своего сервера, выданные администратором**. Локальная конфигурация может использовать localhost и порт 5432; перед вводом сверьтесь с настройкой вашего ELIO, не с примером из интернета. Пароль не показывайте аудитории и не вставляйте в SQL.
3. Раскройте **Servers → ваше подключение → Databases**.
4. Для публичной демонстрации выберите **elio_demo**, подготовленную комплектом установки. Для репетиции и автоматических проверок выбирайте **RRRT_reservation_service_test** и запускайте ELIO с тем же переопределением `DB_NAME`. Не выбирайте служебную базу `postgres` по привычке.
5. По выбранной базе нажмите правой кнопкой → **Query Tool**. В заголовке/панели подключения проверьте имя базы. Подключение принадлежит вкладке Query Tool: простое нажатие на другую базу в дереве не переключает уже открытую вкладку.

### Открыть файл и выполнить наблюдение

1. В Query Tool нажмите **Open File** (значок папки; Windows: **Ctrl+O**) и откройте нужный файл из `docs/sql_demo/`.
2. Вначале выполните строку с `current_database()` отдельно и убедитесь в правильном имени. Если имя неверно, закройте вкладку и откройте Query Tool из нужной базы. Не исправляйте ситуацию командами изменения схемы.
3. Снимите случайное выделение текста и нажмите **Execute script**, клавиша **F5**, для выполнения всего файла. Либо выделите один полный SELECT и нажмите F5. Эти сочетания сверены с [официальной документацией pgAdmin](https://www.pgadmin.org/docs/pgadmin4/latest/keyboard_shortcuts.html); кнопки описаны в [Query Tool Toolbar](https://www.pgadmin.org/docs/pgadmin4/latest/query_tool_toolbar.html).
4. Посмотрите **Data Output** и **Messages**. Для файлов с несколькими SELECT используйте пояснение предыдущего раздела. Строка COMMIT завершает только транзакцию наблюдения и не изменяет записи.
5. После действия в ELIO снова нажмите F5 для повторного выполнения. Значок Refresh у объекта в дереве обновляет список объектов, но **не заменяет повторный SELECT данных**.
6. Зафиксируйте на бумаге `gost_id`, `bron_id`, номер комнаты и, при оплате, `platezh_id`. Верхняя строка по убыванию ID часто новая, но при нескольких пользователях не полагайтесь только на её положение: сверяйте также имя, комнату и даты.

В pgAdmin не открывайте режим **View/Edit Data** ради демонстрации и не нажимайте сохранение изменений сетки. Не используйте в Query Tool INSERT, UPDATE, DELETE, ALTER, DROP, TRUNCATE и не запускайте migration/rollback-файлы проекта. Read-only обёртка каждого демонстрационного файла дополнительно защищает транзакцию. Таблицы аккаунтов и представление сотрудников с зарплатой для показа не нужны; используйте только подготовленные файлы.

Если ошибка сообщает об aborted transaction, закройте ошибочную транзакцию кнопкой **Rollback** Query Tool, затем повторно откройте готовый файл и выполните его. Не редактируйте данные для «исправления» результатов. Если строка не появилась, проверьте: правильную базу, успешное финальное подтверждение ELIO, повторный SELECT и отсутствие активной старой транзакции. При сомнении остановите показ операции, сохранив её ID, и используйте сообщения приложения.

## 8. Сценарий защиты: ELIO меняет данные, pgAdmin наблюдает

### Подготовка до показа

- Используйте реальные выданные аккаунты, не пароли по умолчанию. Запуск описан в `../README.md`. При выполнении этой задачи никакие учётные записи для защиты не создавались.
- Согласуйте, что на реальной базе допускается создание **явно учебного гостя и брони**. Они сохранятся как история; скрипты их не удаляют. Для свободной репетиции удобнее тестовая копия.
- Выберите одно доступное размещение **с заездом сегодня и выездом завтра**, если хотите показать заселение немедленно. Номер должен иметь достаточную вместимость и не иметь активной пересекающейся брони. Используйте календарь/поиск мастера: один статус available в `03_rooms.sql` не доказывает доступность всех дат.
- При работе на русском названия действий ниже совпадают по смыслу с кнопками. При выбранном казахском языке используйте соответствующие переведённые кнопки; SQL-имена и сохранённые статусы остаются неизменными.
- Запустите `00_database_overview.sql`, проверьте базу и запомните исходные количества. Не обещайте увеличение rooms при бронировании: новая комната не создаётся.

### Шаг 1. Зарегистрировать учебного гостя через Reception

1. Откройте ELIO, войдите как Reception и перейдите **Гости → Зарегистрировать гостя** (кнопка регистрации).
2. Введите явно вымышленные данные. Пример ФИО: имя **Демо**, фамилия **Защита**; дата рождения **01.01.1990**. Гражданство **Казахстан**, город **Демонстрация**.
3. Телефон, почта и документ должны быть уникальны. Для отдельного учебного показа можно использовать телефон по допустимой маске `+7 7XX XXX XX XX`, адрес `elio-demo-<уникальный-суффикс>@example.test` и вымышленный документ с префиксом `DEMO-`. Телефон согласуйте для учебной базы: не вводите чужой настоящий номер. Конкретный уникальный телефон не был зарезервирован или проверен этой документацией.
4. Все поля формы обязательны. Уникальность телефона, почты и документа проверяется базой; повтор сохранения с теми же значениями будет отклонён. Введите все поля и нажмите сохранение один раз.
5. Дождитесь успешного сообщения. Выполните `01_guests.sql`, найдите учебного гостя по фамилии/почте и запишите `gost_id`.

Объяснение преподавателю: «Приложение выполнило INSERT в guests. Это настоящий ID записи PostgreSQL. В публичном запросе я показываю только контакты; номер документа не раскрывается». `data_registracii` имеет точность даты, поэтому сортировка новых гостей идёт по `gost_id`.

### Шаг 2. Создать бронь для этого гостя

1. В Reception откройте **Бронирования → Создать бронирование**.
2. Выберите существующего учебного гостя, которого только что зарегистрировали. Не заполняйте снова форму нового гостя: иначе уникальность контактов закономерно не позволит создать дубль.
3. Укажите заезд сегодня, выезд завтра, одного взрослого и ноль детей для простого показа. Выберите категорию и номер из реально доступных в мастере.
4. Если хотите показать связанные пожелания, заполните одно необязательное пожелание, например расположение кроватей. Не добавляйте услуги, оплату которых проект не рассчитывает.
5. Проверьте итоговую стоимость и финальное подтверждение. Если тариф или доступность изменились, мастер попросит повторно проверить предложение — это защита от устаревшего состояния.
6. После успеха запишите `bron_id`; выполните `02_bookings.sql`, `03_rooms.sql` и при необходимости `07_booking_details.sql`.

Ожидается новая строка bookings: тот же `gost_id`, выбранный `komnata_id`, даты, цена и `reserved`. Вариант с одним взрослым без детей не создаёт дополнительных occupants. С пожеланиями может появиться booking_preferences. **rooms.status при подтверждении брони не меняется**: это не заселение. Если выбран существующий гость, повторного INSERT guests нет.

### Шаг 3. Зарегистрировать оплату

1. Откройте карточку только что созданной брони и её историю платежей.
2. Нажмите действие регистрации платежа. Укажите положительную сумму, например часть текущей стоимости в пределах показанного остатка, и способ `cash`, `card` или `online` через переведённый список интерфейса.
3. Сохраните платёж, дождитесь успеха и обновлённой истории. Выполните `04_payments.sql`.
4. Сверьте `bron_id` с записанным ID и покажите сумму, способ, `paid`, `data_platezha`.

Объяснение: «Платёж связан с бронью внешним ключом. INSERT создаёт payments, а timestamp формируется PostgreSQL по DEFAULT. Сам платёж не заселяет гостя, не освобождает номер и не меняет status_broni». Номер брони в форме вручную вводить не требуется. Оплата в этой версии независима от заселения и выезда.

### Шаг 4. Заселить и затем оформить выезд

1. Найдите учебную бронь, откройте карточку и нажмите **Заселить**, подтвердив действие. Это возможно только для `reserved`, начиная с даты заезда; текущая комната должна быть готова (`available`/допустимый `reserved`) и без конфликтующего проживающего гостя.
2. Повторите `02_bookings.sql` и `03_rooms.sql`: бронь стала `checked_in`, комната — `occupied`.
3. Объясните, что обе записи меняются атомарно; повторное заселение отклоняется.
4. Чтобы показать уборку, **сначала оформите выезд** через карточку этой брони и подтвердите действие. Не пытайтесь завершить уборку комнаты с проживающим гостем.
5. Повторите запросы: бронь стала `checked_out`, комната — `cleaning`. Плановые даты брони при этом не переписываются. В текущем сервисе нет требования дождаться календарной даты планового выезда, поэтому для согласованного учебного сценария можно оформить выезд в тот же день после заселения, если преподаватель понимает учебный характер действий.

### Шаг 5. Подтвердить уборку через Reception

1. Перейдите **Номера**, обновите список, выберите ту же комнату в статусе cleaning.
2. Выполните **Завершить уборку** и подтвердите. Это подтверждение действительной готовности комнаты, а не автоматическая реакция на платёж.
3. Если для комнаты есть ровно одно подходящее открытое задание на сегодня/прошлую дату, сервис обновит его до `completed`, сохранив назначенного сотрудника. Если задания нет, сервис создаст завершённую запись checkout и укажет подтвердившего Reception-сотрудника. Наличие двух подходящих открытых заданий будет отклонено как неоднозначность — не исправляйте это SQL во время показа.
4. Выполните `05_cleaning.sql` и `03_rooms.sql`. Проверьте completed и примечание подтверждения; комната стала available, дата последней уборки — текущая дата БД. При повторном выполнении действие отклоняется, поскольку номер уже не cleaning.

Новая бронь на будущую дату сама по себе не равна проживанию сейчас. Однако checked_in или reserved на текущий день блокируют освобождение комнаты. После нашего выезда checked_out не блокирует завершение уборки.

### Шаг 6. Показать мониторинг Owner

1. Выйдите из Reception и войдите как Owner.
2. Откройте **Гости**, найдите учебную фамилию/почту, откройте карточку и историю бронирований. В Owner нет кнопки регистрации и нет доступной операции регистрации в OwnerGuestService; эта работа остаётся у Reception.
3. Откройте **Бронирования**, **Номера**, **Платежи**, **Уборка** и покажите те же ID и итоговые состояния. Нажимайте «Обновить», если окно было открыто до действий другого пользователя.
4. Откройте **Рабочие смены**, затем выполните `06_work_shifts.sql`. Покажите связь смены с сотрудником и ночные `starts_at`/`ends_at`. Назначение новой смены не является обязательным для сценария брони. Если хотите выполнить его, выбирайте активного сотрудника, доступную ему зону из текущих сочетаний должности/зоны и интервал без другой scheduled/completed смены. После сохранения новый `smena_id` виден в SELECT.
5. Изменять можно только scheduled; допустимые конечные состояния — completed, absent, cancelled. Для ночной смены, например 22:00–06:00, конец интерпретируется следующим днём. Не используйте равные времена и не редактируйте историю завершённых смен.

Завершите словами: «Владелец видит результаты текущей работы и историю. Reception выполняет ежедневные операции; SQL здесь используется для наблюдения, а права и проверки выполняет сервисный слой приложения».

## 9. Проверка и границы достоверности

- Все восемь файлов исполнялись целиком в режиме READ ONLY на проверенной `RRRT_reservation_service_test`; результаты содержимого строк при проверке не публиковались.
- Проверялись имена столбцов, JOIN, выражения ночной смены, существующие view и отсутствие запрещённых выбираемых полей. Сами SQL-файлы не создают гостя, бронирование, платёж или смену.
- Рабочая база в этой задаче не читалась и не изменялась. Существование и идентичность её схемы должен проверить сам пользователь в своём окружении; новые объекты по этой инструкции не создаются.
- Дополнительная `sql_studentter_demo` и `employee_details_view` найдены именно в тестовой копии. Если их нет в другой копии, это различие не означает поломку ELIO; сверяйте основную схему. `00_database_overview.sql` обнаруживает дополнительные таблицы динамически и не требует наличия учебной таблицы. Остальные семь файлов её также не используют.
- Проверка этих файлов подтверждает SQL и структуру копии. Она не означает, что в рамках подготовки уже была создана реальная презентационная бронь или выполнены действия на боевой базе.
