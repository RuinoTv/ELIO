-- Текущий операционный статус номера не заменяет календарь доступности. Будущая бронь не обязана менять статус комнаты.
-- Выполняйте файл целиком. Все выборки используют один снимок данных.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT current_database() AS "Проверяемая база";
SELECT status AS "Статус",count(*) AS "Количество" FROM public.rooms GROUP BY status ORDER BY status;
SELECT komnata_id AS "ID",nomer_komnaty AS "Номер",kategoriya AS "Категория",etazh AS "Этаж",
 vmestimost AS "Вместимость",cena_za_noch AS "За ночь",status AS "Статус",
 data_poslednei_uborki AS "Последняя уборка" FROM public.rooms ORDER BY nomer_komnaty;
COMMIT;
