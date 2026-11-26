-- Ожидаются две строки с правильными ролями и результатом true. LEFT JOIN показывает также отсутствие обязательного аккаунта. Секретные поля не выбираются.
-- Выполняйте файл целиком. Все выборки используют один снимок данных.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT current_database() AS "Проверяемая база";
WITH expected(username,role) AS (VALUES ('TR','owner'),('Timur','employee'))
SELECT x.username AS "Ожидаемый логин",u.username AS "Найденный логин",x.role AS "Ожидаемая роль",u.user_role AS "Роль",
 u.is_active AS "Активен",u.must_change_password AS "Нужна смена пароля",u.employee_id AS "ID сотрудника",
 e.dolzhnost AS "Должность",e.status_sotrudnika AS "Состояние сотрудника",
 COALESCE(u.user_role=x.role AND u.is_active AND NOT u.must_change_password AND
 CASE WHEN x.role='owner' THEN u.employee_id IS NULL
 ELSE e.dolzhnost='Receptionist' AND e.status_sotrudnika='active' END,false) AS "Соответствует готовому demo"
FROM expected x LEFT JOIN public.elio_users u ON u.username=x.username
LEFT JOIN public.employees e ON e.sotrudnik_id=u.employee_id ORDER BY x.username;
SELECT count(*) AS "Всего аккаунтов" FROM public.elio_users;
COMMIT;
