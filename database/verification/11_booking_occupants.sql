-- Участники дополняют основного гостя, а не дублируют его. Имена и даты рождения не выводятся. Вторая выборка должна быть пустой: несовпадение числа участников.
-- Выполняйте файл целиком. Все выборки используют один снимок данных.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT current_database() AS "Проверяемая база";
SELECT bron_id AS "Бронь",occupant_number AS "Позиция",occupant_kind AS "Тип",
 birth_date IS NOT NULL AS "Дата рождения заполнена",age_at_arrival AS "Возраст ребёнка при заезде"
FROM public.booking_occupants ORDER BY bron_id,occupant_number;
WITH counts AS (SELECT bron_id,count(*) FILTER(WHERE occupant_kind='adult') AS adults,
 count(*) FILTER(WHERE occupant_kind='child') AS children FROM public.booking_occupants GROUP BY bron_id)
SELECT b.bron_id AS "Бронь",b.vzroslye AS "Всего взрослых",b.deti AS "Детей",
 COALESCE(c.adults,0) AS "Дополнительных взрослых",COALESCE(c.children,0) AS "Записей детей"
FROM public.bookings b LEFT JOIN counts c ON c.bron_id=b.bron_id
WHERE COALESCE(c.adults,0)<>b.vzroslye-1 OR COALESCE(c.children,0)<>b.deti ORDER BY 1;
COMMIT;
