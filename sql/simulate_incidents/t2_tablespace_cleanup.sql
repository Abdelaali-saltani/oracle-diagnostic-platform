-- T2 cleanup: switch to ORCLPDB when launched from CDB$ROOT.
BEGIN
    IF SYS_CONTEXT('USERENV', 'CON_ID') = '1' THEN
        EXECUTE IMMEDIATE 'ALTER SESSION SET CONTAINER = ORCLPDB';
    END IF;
END;
/

BEGIN
    BEGIN
        EXECUTE IMMEDIATE 'DROP TABLE diag_test.fill_t PURGE';
    EXCEPTION
        WHEN OTHERS THEN
            IF SQLCODE != -942 THEN
                RAISE;
            END IF;
    END;

    BEGIN
        EXECUTE IMMEDIATE 'DROP USER diag_test CASCADE';
    EXCEPTION
        WHEN OTHERS THEN
            IF SQLCODE != -1918 THEN
                RAISE;
            END IF;
    END;

    BEGIN
        EXECUTE IMMEDIATE 'DROP TABLESPACE diag_ts INCLUDING CONTENTS AND DATAFILES';
    EXCEPTION
        WHEN OTHERS THEN
            IF SQLCODE != -959 THEN
                RAISE;
            END IF;
    END;
END;
/

PROMPT T2 tablespace cleanup complete.
