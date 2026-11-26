-- Назначение, время и история статусов. Содержание заметок скрыто; их наличие показано отдельно. Вторая выборка выявляет несколько открытых задач на комнату.
-- Выполняйте файл целиком. Все выборки используют один снимок данных.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT current_database() AS "Проверяемая база";
SELECT c.uborka_id AS "ID уборки",r.nomer_komnaty AS "Номер",concat_ws(' ',e.familiya,e.imya) AS "Сотрудник",
 c.data_uborki AS "Дата",c.tip_uborki AS "Тип",c.status_uborki AS "Статус",
 c.vremya_nachala AS "Начало",c.vremya_okonchaniya AS "Конец",r.status AS "Статус номера",
 NULLIF(btrim(c.primechaniya),'') IS NOT NULL AS "Есть заметки"
FROM public.room_cleaning c JOIN public.rooms r ON r.komnata_id=c.komnata_id
JOIN public.employees e ON e.sotrudnik_id=c.sotrudnik_id ORDER BY c.data_uborki DESC,c.uborka_id DESC LIMIT 100;
SELECT komnata_id AS "ID номера",count(*) AS "Открытых задач" FROM public.room_cleaning
WHERE status_uborki IN ('scheduled','in_progress') GROUP BY komnata_id HAVING count(*)>1;
COMMIT;
