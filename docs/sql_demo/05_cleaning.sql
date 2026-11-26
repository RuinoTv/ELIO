-- Запустите после выезда и подтверждения уборки через Reception -> Номера.
-- Старое задание может обновиться: не ищите результат только по новому ID.
BEGIN READ ONLY;
SELECT current_database() AS database_name;
SELECT c.uborka_id, c.komnata_id, r.nomer_komnaty, c.sotrudnik_id,
       concat_ws(' ', e.familiya, e.imya) AS assigned_employee,
       c.data_uborki, c.tip_uborki, c.status_uborki,
       c.vremya_nachala, c.vremya_okonchaniya, c.primechaniya
FROM public.room_cleaning c
JOIN public.rooms r ON r.komnata_id = c.komnata_id
JOIN public.employees e ON e.sotrudnik_id = c.sotrudnik_id
ORDER BY c.data_uborki DESC, c.uborka_id DESC LIMIT 100;
COMMIT;
