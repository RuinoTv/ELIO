-- Запустите после регистрации гостя через Reception. Новые ID находятся сверху.
-- Номера документов и даты рождения намеренно не выбираются.
BEGIN READ ONLY;
SELECT current_database() AS database_name;
SELECT gost_id, concat_ws(' ', familiya, imya) AS guest_name,
       telefon, pochta, grazhdanstvo, gorod, data_registracii
FROM public.guests ORDER BY gost_id DESC LIMIT 50;
COMMIT;
