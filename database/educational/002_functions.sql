-- Только пустая изолированная демонстрационная база. Никогда не запускать на рабочей базе.
DO $guard$ BEGIN
 IF current_database() NOT IN ('elio_demo','elio_github_setup_test') THEN
  RAISE EXCEPTION 'Setup permitted only on isolated demo databases';
 END IF;
END $guard$;
SET LOCAL search_path = public, pg_catalog;

CREATE OR REPLACE FUNCTION public.bagany_anyqtau(ball integer)
 RETURNS text
 LANGUAGE plpgsql
AS $function$
BEGIN
    IF ball >= 90 THEN
        RETURN 'Өте жақсы';
    ELSIF ball >= 70 THEN
        RETURN 'Жақсы';
    ELSIF ball >= 50 THEN
        RETURN 'Қанағаттанарлық';
    ELSE
        RETURN 'Қайта тапсыру';
    END IF;
END;
$function$
;
CREATE OR REPLACE FUNCTION public.sandar_kosyndysy(n integer)
 RETURNS integer
 LANGUAGE plpgsql
AS $function$
DECLARE
    i INTEGER;
    summa INTEGER := 0;
BEGIN
    FOR i IN 1..n LOOP
        summa := summa + i;
    END LOOP;

    RETURN summa;
END;
$function$
;
CREATE OR REPLACE FUNCTION public.shitat_so_skidkoi(price numeric, quantity integer)
 RETURNS numeric
 LANGUAGE plpgsql
AS $function$
DECLARE
    total_amount NUMERIC;
BEGIN
    total_amount := price * quantity;
    RETURN total_amount * 0.90;
END;
$function$
;
CREATE OR REPLACE FUNCTION public.ulken_san(a integer, b integer)
 RETURNS text
 LANGUAGE plpgsql
AS $function$
BEGIN
    IF a > b THEN
        RETURN a;
	ELSIF a = b THEN
		RETURN 'екеуіде тең';
    ELSE
        RETURN b;
    END IF;
END;
$function$
;