-- Предпочтения связаны по bron_id. Произвольные пожелания могут содержать личные данные: показаны только наличие и длина.
-- Выполняйте файл целиком. Все выборки используют один снимок данных.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT current_database() AS "Проверяемая база";
SELECT b.bron_id AS "Бронь",p.bron_id IS NOT NULL AS "Есть запись предпочтений",p.bed_preference AS "Кровать",
 p.child_separate_sleeping_place AS "Отдельное место ребёнку",
 char_length(COALESCE(p.sleeping_arrangement,'')) AS "Длина пожеланий размещения",
 char_length(COALESCE(p.requested_services,'')) AS "Длина пожеланий услуг"
FROM public.bookings b LEFT JOIN public.booking_preferences p ON p.bron_id=b.bron_id ORDER BY b.bron_id;
COMMIT;
