-- Ключи, связи, проверки и индексы. Проверяйте convalidated=true; FK должны вести к ожидаемым таблицам.
-- Выполняйте файл целиком. Все выборки используют один снимок данных.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT current_database() AS "Проверяемая база";
SELECT co.conrelid::regclass AS "Таблица",co.conname AS "Ограничение",co.contype AS "Тип",
 pg_get_constraintdef(co.oid) AS "Определение",co.convalidated AS "Проверено"
FROM pg_constraint co WHERE co.connamespace='public'::regnamespace ORDER BY 1,2;
SELECT co.conrelid::regclass AS "Дочерняя таблица",a.attname AS "FK колонка",
 co.confrelid::regclass AS "Родительская таблица",b.attname AS "Целевая колонка"
FROM pg_constraint co CROSS JOIN LATERAL unnest(co.conkey,co.confkey) AS k(src,dst)
JOIN pg_attribute a ON a.attrelid=co.conrelid AND a.attnum=k.src
JOIN pg_attribute b ON b.attrelid=co.confrelid AND b.attnum=k.dst
WHERE co.connamespace='public'::regnamespace AND co.contype='f' ORDER BY 1,2;
SELECT tablename AS "Таблица",indexname AS "Индекс",indexdef AS "Определение"
FROM pg_indexes WHERE schemaname='public' ORDER BY 1,2;
COMMIT;
