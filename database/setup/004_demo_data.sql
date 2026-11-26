-- Все значения созданы заново для демонстрации. Исходные строки не экспортировались.
DO $guard$ BEGIN IF current_database() NOT IN ('elio_demo','elio_github_setup_test') THEN
 RAISE EXCEPTION 'Demo seed requires an isolated demo database'; END IF; END $guard$;
SET LOCAL search_path = public, pg_catalog;

INSERT INTO employees (sotrudnik_id,imya,familiya,data_rozhdeniya,telefon,pochta,dolzhnost,
 data_priema,zarplata,chasov_v_nedelyu,uroven_dostupa,status_sotrudnika,telefon_ekstrennogo_kontakta)
OVERRIDING SYSTEM VALUE
SELECT n,'Employee',n::text,DATE '1985-01-01','+7 799 000 00 '||lpad(n::text,2,'0'),
 'employee'||n||'@example.invalid',position,CURRENT_DATE-180,1.00,40,1,state,NULL
FROM (VALUES (1,'Receptionist','active'),(2,'Housekeeper','active'),
 (3,'Housekeeping Supervisor','active'),(4,'Manager','active'),(5,'Administrator','active'),
 (6,'Maintenance Worker','active'),(7,'Security Guard','active'),(8,'Housekeeper','on_leave'),
 (9,'Receptionist','probation'),(10,'Receptionist','active')) AS demo(n,position,state);

INSERT INTO guests (gost_id,imya,familiya,data_rozhdeniya,telefon,pochta,nomer_dokumenta,
 grazhdanstvo,gorod,data_registracii,vip_status) OVERRIDING SYSTEM VALUE
SELECT n,'Guest',n::text,DATE '1990-01-01','+7 799 100 00 '||lpad(n::text,2,'0'),
 'guest'||n||'@example.invalid','DEMO-DOC-'||lpad(n::text,3,'0'),
 'Demo Country','Demo City',CURRENT_DATE-60,false FROM generate_series(1,5) AS demo(n);

INSERT INTO rooms (komnata_id,nomer_komnaty,etazh,kategoriya,vmestimost,cena_za_noch,status,
 trebuemyi_uroven_dostupa,data_poslednei_uborki,opisanie) OVERRIDING SYSTEM VALUE
SELECT n,(100+n)::text,1+(n-1)/5,CASE WHEN n%3=0 THEN 'Luxury' WHEN n%3=2 THEN 'Business' ELSE 'Economy' END,
 4,10000+((n-1)%5)*2000,
 CASE n WHEN 2 THEN 'reserved' WHEN 3 THEN 'occupied' WHEN 4 THEN 'cleaning'
 WHEN 5 THEN 'maintenance' WHEN 7 THEN 'cleaning' ELSE 'available' END,
 1,CURRENT_DATE-1,'Демонстрационный номер. Только синтетические данные.'
FROM generate_series(1,15) AS demo(n);

INSERT INTO bookings (bron_id,gost_id,komnata_id,data_broni,data_zaezda,data_viezda,vzroslye,deti,
 itogovaya_cena,status_broni,osobye_pozhelaniya) OVERRIDING SYSTEM VALUE VALUES
 (1,1,2,CURRENT_DATE-7,CURRENT_DATE,CURRENT_DATE+2,2,1,24000,'reserved','Демонстрационное пожелание'),
 (2,2,3,CURRENT_DATE-7,CURRENT_DATE-1,CURRENT_DATE+1,1,0,28000,'checked_in',NULL),
 (3,3,4,CURRENT_DATE-7,CURRENT_DATE-3,CURRENT_DATE-1,1,0,32000,'checked_out',NULL),
 (4,4,5,CURRENT_DATE-7,CURRENT_DATE+3,CURRENT_DATE+5,1,0,36000,'cancelled','Учебная отмена; запись сохранена'),
 (5,5,6,CURRENT_DATE-14,CURRENT_DATE-10,CURRENT_DATE-8,1,0,20000,'checked_out',NULL);

INSERT INTO booking_occupants VALUES
 (1,1,'adult','Companion','Demo',DATE '1995-01-01',NULL),
 (1,2,'child','Child','Demo',NULL,8);
INSERT INTO booking_preferences(bron_id,bed_preference,sleeping_arrangement,child_separate_sleeping_place,requested_services)
SELECT bron_id,'double',NULL,false,NULL FROM bookings;

INSERT INTO payments (platezh_id,bron_id,summa,sposob_oplaty,status_platezha,nomer_tranzakcii,primechaniya)
OVERRIDING SYSTEM VALUE VALUES
 (1,1,12000,'card','paid','DEMO-PAY-001','Синтетический платёж'),
 (2,2,28000,'cash','paid',NULL,'Синтетический платёж'),
 (3,3,32000,'online','paid','DEMO-PAY-003','Синтетический платёж'),
 (4,5,5000,'card','pending',NULL,'Учебная запись ожидания');

INSERT INTO room_cleaning(uborka_id,komnata_id,sotrudnik_id,data_uborki,vremya_nachala,vremya_okonchaniya,tip_uborki,status_uborki,primechaniya)
OVERRIDING SYSTEM VALUE VALUES
 (1,4,2,CURRENT_DATE,NULL,NULL,'checkout','scheduled','Демонстрационное задание после выезда'),
 (2,7,2,CURRENT_DATE,TIME '09:00',NULL,'regular','in_progress','Демонстрационное задание'),
 (3,6,2,CURRENT_DATE-1,TIME '10:00',TIME '11:00','regular','completed','Синтетическая история'),
 (4,8,2,CURRENT_DATE-2,NULL,NULL,'deep_cleaning','cancelled','Учебная отмена');

INSERT INTO work_shifts(sotrudnik_id,data_smeny,vremya_nachala,vremya_okonchaniya,tip_smeny,rabochaya_zona,status_smeny,primechaniya)
SELECT e.sotrudnik_id,CURRENT_DATE-1,TIME '09:00',TIME '18:00','day',area,'completed','Синтетическая история смен'
FROM employees e JOIN (VALUES ('Receptionist','Reception'),('Housekeeper','Rooms / Housekeeping'),
 ('Housekeeping Supervisor','Rooms / Housekeeping'),('Manager','Management'),('Administrator','Administration'),
 ('Maintenance Worker','Maintenance'),('Security Guard','Security')) AS mapping(position,area)
 ON e.dolzhnost=mapping.position WHERE e.sotrudnik_id<=7;
INSERT INTO work_shifts(sotrudnik_id,data_smeny,vremya_nachala,vremya_okonchaniya,tip_smeny,rabochaya_zona,status_smeny,primechaniya)
VALUES (10,CURRENT_DATE+1,TIME '22:00',TIME '06:00','night','Reception','scheduled','Ночная смена заканчивается на следующий день');

-- Identity продолжаются после фиксированных демонстрационных идентификаторов.
SELECT setval(pg_get_serial_sequence('employees','sotrudnik_id'),(SELECT max(sotrudnik_id) FROM employees));
SELECT setval(pg_get_serial_sequence('guests','gost_id'),(SELECT max(gost_id) FROM guests));
SELECT setval(pg_get_serial_sequence('rooms','komnata_id'),(SELECT max(komnata_id) FROM rooms));
SELECT setval(pg_get_serial_sequence('bookings','bron_id'),(SELECT max(bron_id) FROM bookings));
SELECT setval(pg_get_serial_sequence('payments','platezh_id'),(SELECT max(platezh_id) FROM payments));
SELECT setval(pg_get_serial_sequence('room_cleaning','uborka_id'),(SELECT max(uborka_id) FROM room_cleaning));
