-- Конец раньше начала означает следующий день. Вторая выборка ищет реальные пересечения scheduled/completed для одного сотрудника; смежные интервалы не пересекаются.
-- Выполняйте файл целиком. Все выборки используют один снимок данных.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT current_database() AS "Проверяемая база";
SELECT s.smena_id AS "ID смены",concat_ws(' ',e.familiya,e.imya) AS "Сотрудник",e.dolzhnost AS "Должность",
 s.data_smeny AS "Дата",s.vremya_nachala AS "Начало",s.vremya_okonchaniya AS "Окончание",
 s.data_smeny+s.vremya_okonchaniya+CASE WHEN s.vremya_okonchaniya<s.vremya_nachala THEN interval '1 day' ELSE interval '0 day' END AS "Фактическая дата окончания",
 s.tip_smeny AS "Тип",s.rabochaya_zona AS "Зона",s.status_smeny AS "Статус"
FROM public.work_shifts s JOIN public.employees e ON e.sotrudnik_id=s.sotrudnik_id ORDER BY s.data_smeny DESC,s.smena_id DESC LIMIT 100;
WITH spans AS (SELECT smena_id,sotrudnik_id,data_smeny+vremya_nachala AS begins,
 data_smeny+vremya_okonchaniya+CASE WHEN vremya_okonchaniya<vremya_nachala THEN interval '1 day' ELSE interval '0 day' END AS ends
 FROM public.work_shifts WHERE status_smeny IN ('scheduled','completed'))
SELECT a.sotrudnik_id AS "Сотрудник",a.smena_id AS "Смена 1",b.smena_id AS "Смена 2"
FROM spans a JOIN spans b ON a.sotrudnik_id=b.sotrudnik_id AND a.smena_id<b.smena_id
AND a.begins<b.ends AND b.begins<a.ends ORDER BY 1,2,3;
COMMIT;
