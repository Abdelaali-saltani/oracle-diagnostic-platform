-- T4 blocker session: run in SQL*Plus window 1 as SYS.
-- Run t4_blocking_cleanup.sql first, then run this script.

BEGIN
    IF SYS_CONTEXT('USERENV', 'CON_ID') = '1' THEN
        EXECUTE IMMEDIATE 'ALTER SESSION SET CONTAINER = ORCLPDB';
    END IF;
END;
/

DECLARE
    v_count NUMBER;
BEGIN
    SELECT COUNT(*) INTO v_count FROM dba_users WHERE username = 'LOCK_TEST';

    IF v_count = 0 THEN
        EXECUTE IMMEDIATE
            'CREATE USER lock_test IDENTIFIED BY "LockTest2026!" ' ||
            'DEFAULT TABLESPACE USERS QUOTA 10M ON USERS ACCOUNT UNLOCK';
    ELSE
        EXECUTE IMMEDIATE 'ALTER USER lock_test ACCOUNT UNLOCK';
    END IF;

    EXECUTE IMMEDIATE 'ALTER USER lock_test DEFAULT TABLESPACE USERS';
    EXECUTE IMMEDIATE 'GRANT CREATE SESSION, CREATE TABLE TO lock_test';
END;
/

BEGIN
    BEGIN
        EXECUTE IMMEDIATE 'DROP TABLE lock_test.lock_demo PURGE';
    EXCEPTION
        WHEN OTHERS THEN
            IF SQLCODE != -942 THEN RAISE; END IF;
    END;
END;
/

CREATE TABLE lock_test.lock_demo (
    id  NUMBER PRIMARY KEY,
    val VARCHAR2(20)
);

INSERT INTO lock_test.lock_demo VALUES (1, 'original');
COMMIT;

SELECT SYS_CONTEXT('USERENV', 'SID') AS blocker_sid FROM dual;

UPDATE lock_test.lock_demo
SET val = 'S1 change'
WHERE id = 1;

PROMPT
PROMPT Blocker lock held. Keep this SQL*Plus session open.
PROMPT Do NOT enter COMMIT or ROLLBACK in this window.
PROMPT Open a SECOND SQL*Plus window and connect as SYSDBA.
PROMPT Then run t4_blocking_session2.sql there.
PROMPT
