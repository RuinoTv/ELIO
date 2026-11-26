-- Только пустая изолированная демонстрационная база. Никогда не запускать на рабочей базе.
DO $guard$ BEGIN
 IF current_database() NOT IN ('elio_demo','elio_github_setup_test') THEN
  RAISE EXCEPTION 'Setup permitted only on isolated demo databases';
 END IF;
END $guard$;
SET LOCAL search_path = public, pg_catalog;
-- Структура извлечена из проверенной тестовой копии; строки исходной базы не экспортировались.
CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE TABLE public."rooms" (
    "komnata_id" integer GENERATED ALWAYS AS IDENTITY (START WITH 1 INCREMENT BY 1 MINVALUE 1 MAXVALUE 2147483647 CACHE 1 NO CYCLE) NOT NULL,
    "nomer_komnaty" character varying(10) NOT NULL,
    "etazh" smallint NOT NULL,
    "kategoriya" character varying(20) NOT NULL,
    "vmestimost" smallint NOT NULL,
    "cena_za_noch" numeric(10,2) NOT NULL,
    "status" character varying(20) DEFAULT 'available'::character varying NOT NULL,
    "trebuemyi_uroven_dostupa" smallint NOT NULL,
    "data_poslednei_uborki" date,
    "opisanie" text
);

CREATE TABLE public."guests" (
    "gost_id" integer GENERATED ALWAYS AS IDENTITY (START WITH 1 INCREMENT BY 1 MINVALUE 1 MAXVALUE 2147483647 CACHE 1 NO CYCLE) NOT NULL,
    "imya" character varying(60) NOT NULL,
    "familiya" character varying(60) NOT NULL,
    "data_rozhdeniya" date NOT NULL,
    "telefon" character varying(20) NOT NULL,
    "pochta" character varying(120) NOT NULL,
    "nomer_dokumenta" character varying(40) NOT NULL,
    "grazhdanstvo" character varying(60) NOT NULL,
    "gorod" character varying(80) NOT NULL,
    "data_registracii" date DEFAULT CURRENT_DATE NOT NULL,
    "vip_status" boolean DEFAULT false NOT NULL
);

CREATE TABLE public."employees" (
    "sotrudnik_id" integer GENERATED ALWAYS AS IDENTITY (START WITH 1 INCREMENT BY 1 MINVALUE 1 MAXVALUE 2147483647 CACHE 1 NO CYCLE) NOT NULL,
    "imya" character varying(60) NOT NULL,
    "familiya" character varying(60) NOT NULL,
    "data_rozhdeniya" date NOT NULL,
    "telefon" character varying(20) NOT NULL,
    "pochta" character varying(120) NOT NULL,
    "dolzhnost" character varying(40) NOT NULL,
    "data_priema" date NOT NULL,
    "zarplata" numeric(12,2) NOT NULL,
    "chasov_v_nedelyu" smallint NOT NULL,
    "uroven_dostupa" smallint NOT NULL,
    "status_sotrudnika" character varying(20) DEFAULT 'active'::character varying NOT NULL,
    "telefon_ekstrennogo_kontakta" character varying(20)
);

CREATE TABLE public."elio_users" (
    "user_id" integer GENERATED ALWAYS AS IDENTITY (START WITH 1 INCREMENT BY 1 MINVALUE 1 MAXVALUE 2147483647 CACHE 1 NO CYCLE) NOT NULL,
    "employee_id" integer,
    "username" character varying(50) NOT NULL,
    "password_hash" text NOT NULL,
    "user_role" character varying(20) NOT NULL,
    "is_active" boolean DEFAULT true NOT NULL,
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    "last_login" timestamp with time zone,
    "must_change_password" boolean DEFAULT false NOT NULL,
    "session_version" bigint DEFAULT 0 NOT NULL
);

CREATE TABLE public."bookings" (
    "bron_id" integer GENERATED ALWAYS AS IDENTITY (START WITH 1 INCREMENT BY 1 MINVALUE 1 MAXVALUE 2147483647 CACHE 1 NO CYCLE) NOT NULL,
    "gost_id" integer NOT NULL,
    "komnata_id" integer NOT NULL,
    "data_broni" date DEFAULT CURRENT_DATE NOT NULL,
    "data_zaezda" date NOT NULL,
    "data_viezda" date NOT NULL,
    "vzroslye" smallint DEFAULT 1 NOT NULL,
    "deti" smallint DEFAULT 0 NOT NULL,
    "itogovaya_cena" numeric(12,2) NOT NULL,
    "status_broni" character varying(20) DEFAULT 'reserved'::character varying NOT NULL,
    "osobye_pozhelaniya" text
);

CREATE TABLE public."payments" (
    "platezh_id" integer GENERATED ALWAYS AS IDENTITY (START WITH 1 INCREMENT BY 1 MINVALUE 1 MAXVALUE 2147483647 CACHE 1 NO CYCLE) NOT NULL,
    "bron_id" integer NOT NULL,
    "data_platezha" timestamp without time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    "summa" numeric(12,2) NOT NULL,
    "sposob_oplaty" character varying(20) NOT NULL,
    "status_platezha" character varying(20) NOT NULL,
    "nomer_tranzakcii" character varying(50),
    "primechaniya" text
);

CREATE TABLE public."room_cleaning" (
    "uborka_id" integer GENERATED ALWAYS AS IDENTITY (START WITH 1 INCREMENT BY 1 MINVALUE 1 MAXVALUE 2147483647 CACHE 1 NO CYCLE) NOT NULL,
    "komnata_id" integer NOT NULL,
    "sotrudnik_id" integer NOT NULL,
    "data_uborki" date NOT NULL,
    "vremya_nachala" time without time zone,
    "vremya_okonchaniya" time without time zone,
    "tip_uborki" character varying(20) NOT NULL,
    "status_uborki" character varying(20) DEFAULT 'scheduled'::character varying NOT NULL,
    "primechaniya" text
);

CREATE TABLE public."work_shifts" (
    "smena_id" integer GENERATED ALWAYS AS IDENTITY (START WITH 1 INCREMENT BY 1 MINVALUE 1 MAXVALUE 2147483647 CACHE 1 NO CYCLE) NOT NULL,
    "sotrudnik_id" integer NOT NULL,
    "data_smeny" date NOT NULL,
    "vremya_nachala" time without time zone NOT NULL,
    "vremya_okonchaniya" time without time zone NOT NULL,
    "tip_smeny" character varying(20) NOT NULL,
    "rabochaya_zona" character varying(50) NOT NULL,
    "status_smeny" character varying(20) DEFAULT 'scheduled'::character varying NOT NULL,
    "primechaniya" text
);

CREATE TABLE public."booking_occupants" (
    "bron_id" integer NOT NULL,
    "occupant_number" smallint NOT NULL,
    "occupant_kind" text NOT NULL,
    "first_name" character varying(60) NOT NULL,
    "last_name" character varying(60) NOT NULL,
    "birth_date" date,
    "age_at_arrival" smallint
);

CREATE TABLE public."booking_preferences" (
    "bron_id" integer NOT NULL,
    "bed_preference" text,
    "sleeping_arrangement" character varying(1000),
    "child_separate_sleeping_place" boolean,
    "requested_services" character varying(1000)
);
