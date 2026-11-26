-- Все реальные колонки: точный тип, обязательность, default, identity. Здесь только метаданные, не значения аккаунтов.
-- Выполняйте файл целиком. Все выборки используют один снимок данных.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT current_database() AS "Проверяемая база";
SELECT t.relname AS "Таблица",a.attnum AS "Порядок",a.attname AS "Колонка",
 format_type(a.atttypid,a.atttypmod) AS "Тип PostgreSQL",a.attnotnull AS "NOT NULL",
 pg_get_expr(d.adbin,d.adrelid) AS "Значение по умолчанию",
 CASE a.attidentity WHEN 'a' THEN 'ALWAYS' WHEN 'd' THEN 'BY DEFAULT' ELSE 'нет' END AS "Identity"
FROM pg_attribute a JOIN pg_class t ON t.oid=a.attrelid JOIN pg_namespace n ON n.oid=t.relnamespace
LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
WHERE n.nspname='public' AND t.relkind IN ('r','p') AND a.attnum>0 AND NOT a.attisdropped
ORDER BY t.relname,a.attnum;
COMMIT;
