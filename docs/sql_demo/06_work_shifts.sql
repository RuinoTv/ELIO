-- Запустите после создания/изменения смены через Owner -> Рабочие смены.
-- Окончание раньше начала означает следующий день. Столбцы *_at вычисляются для наглядности.
BEGIN READ ONLY;
SELECT current_database() AS database_name;
SELECT s.smena_id, s.sotrudnik_id, concat_ws(' ', e.familiya, e.imya) AS employee_name,
       e.dolzhnost, s.data_smeny, s.vremya_nachala, s.vremya_okonchaniya,
       s.data_smeny + s.vremya_nachala AS starts_at,
       s.data_smeny + s.vremya_okonchaniya + CASE WHEN s.vremya_okonchaniya < s.vremya_nachala
           THEN interval '1 day' ELSE interval '0 day' END AS ends_at,
       s.tip_smeny, s.rabochaya_zona, s.status_smeny
FROM public.work_shifts s JOIN public.employees e ON e.sotrudnik_id = s.sotrudnik_id
ORDER BY s.smena_id DESC LIMIT 100;
COMMIT;
