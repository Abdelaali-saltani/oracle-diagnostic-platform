ROLLBACK;
-- DROP TABLE lock_demo PURGE;

-- T4 cleanup: terminate LOCK_TEST sessions, remove table and test user.
-- Run as SYS in CDB$ROOT or directly in ORCLPDB.

BEGIN
    IF SYS_CONTEXT('USERENV', 'CON_ID') = '1' THEN
        EXECUTE IMMEDIATE 'ALTER SESSION SET CONTAINER = ORCLPDB';
    END IF;
END;
/

BEGIN
    FOR r IN (
        SELECT sid, serial#
        FROM v$session
        WHERE username = 'LOCK_TEST'
    ) LOOP
        BEGIN
            EXECUTE IMMEDIATE
                'ALTER SYSTEM KILL SESSION ''' || r.sid || ',' || r.serial# || ''' IMMEDIATE';
        EXCEPTION
            WHEN OTHERS THEN
                NULL;
        END;
    END LOOP;
END;
/

BEGIN
    BEGIN
        EXECUTE IMMEDIATE 'DROP TABLE lock_test.lock_demo PURGE';
    EXCEPTION
        WHEN OTHERS THEN
            IF SQLCODE != -942 THEN RAISE; END IF;
    END;

    BEGIN
        EXECUTE IMMEDIATE 'DROP USER lock_test CASCADE';
    EXCEPTION
        WHEN OTHERS THEN
            IF SQLCODE != -1918 THEN RAISE; END IF;
    END;
END;
/

PROMPT T4 blocking-session cleanup complete.
