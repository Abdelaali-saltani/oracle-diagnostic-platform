BEGIN
    IF SYS_CONTEXT('USERENV', 'CON_ID') = '1' THEN
        EXECUTE IMMEDIATE 'ALTER SESSION SET CONTAINER = ORCLPDB';
    END IF;
END;
/

DECLARE
    v_user_count NUMBER;
BEGIN
    SELECT COUNT(*)
      INTO v_user_count
      FROM dba_users
     WHERE username = 'APP_TEST';

    IF v_user_count > 0 THEN
        BEGIN
            EXECUTE IMMEDIATE 'DROP PROCEDURE app_test.bad_proc';
        EXCEPTION
            WHEN OTHERS THEN
                IF SQLCODE != -4043 THEN
                    RAISE;
                END IF;
        END;

        EXECUTE IMMEDIATE 'DROP USER app_test CASCADE';
    END IF;
END;
/

PROMPT T3 invalid-object cleanup complete.
