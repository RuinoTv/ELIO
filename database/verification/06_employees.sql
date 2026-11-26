-- Сотрудники и связанные роли приложения. Зарплаты, контакты и даты рождения исключены. Отсутствие аккаунта допустимо.
-- Выполняйте файл целиком. Все выборки используют один снимок данных.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT current_database() AS "Проверяемая база";
SELECT e.sotrudnik_id AS "ID сотрудника",concat_ws(' ',e.familiya,e.imya) AS "Сотрудник",
 e.dolzhnost AS "Должность",e.status_sotrudnika AS "Состояние сотрудника",
 u.user_role AS "Роль приложения",u.is_active AS "Аккаунт активен"
FROM public.employees e LEFT JOIN public.elio_users u ON u.employee_id=e.sotrudnik_id ORDER BY e.sotrudnik_id;
SELECT dolzhnost AS "Должность",status_sotrudnika AS "Состояние",count(*) AS "Количество"
FROM public.employees GROUP BY 1,2 ORDER BY 1,2;
COMMIT;
