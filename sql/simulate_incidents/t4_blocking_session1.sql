CREATE TABLE lock_demo (id NUMBER PRIMARY KEY, val VARCHAR2(20));
INSERT INTO lock_demo VALUES (1, 'original');
COMMIT;
SELECT SYS_CONTEXT('USERENV','SID') AS my_sid FROM dual;
UPDATE lock_demo SET val = 'S1 change' WHERE id = 1;
