-- =====================================================================
-- Oracle Diagnostic Platform - monitoring account (run as SYSDBA)
-- =====================================================================
-- The platform only needs read access.  It never runs corrective SQL.
--
-- Usage (SQL*Plus / SQLcl):
--   sqlplus sys/<password>@//host:port/service as sysdba
--   SQL> @sql/00_create_users.sql
--
-- The script asks for the monitoring password once interactively and does not
-- store it.  Put the same password in ORACLE_PASSWORD in the platform .env.
-- =====================================================================

SET DEFINE ON
SET ECHO OFF
SET SERVEROUTPUT ON

DEFINE monitor_user = DIAG_MONITOR

-- Prompt once.  The && substitution stores the first value for the rest
-- of this SQL*Plus session, avoiding a second or empty password prompt.
UNDEFINE monitor_password
ACCEPT monitor_password PROMPT 'Enter the DIAG_MONITOR password: '

-- Create the account if it does not exist yet.
DECLARE
    v_count NUMBER;
BEGIN
    SELECT COUNT(*)
      INTO v_count
      FROM dba_users
     WHERE username = UPPER('&monitor_user');

    IF v_count = 0 THEN
        EXECUTE IMMEDIATE
            'CREATE USER &monitor_user IDENTIFIED BY "&&monitor_password" ' ||
            'DEFAULT TABLESPACE USERS QUOTA 0 ON USERS ACCOUNT UNLOCK';
        DBMS_OUTPUT.PUT_LINE('Created user &monitor_user');
    ELSE
        EXECUTE IMMEDIATE
            'ALTER USER &monitor_user IDENTIFIED BY "&&monitor_password" ACCOUNT UNLOCK';
        DBMS_OUTPUT.PUT_LINE('Updated password for existing user &monitor_user');
    END IF;
END;
/

-- Session-level privileges.
GRANT CREATE SESSION TO &monitor_user;

-- Dictionary access (DBA_* views used by the collectors).
GRANT SELECT_CATALOG_ROLE TO &monitor_user;

-- Dynamic performance views (V$ views are not fully covered by the role on
-- every Oracle edition/version, so grant the exact views explicitly).
GRANT SELECT ON sys.v_$sysmetric_history        TO &monitor_user;
GRANT SELECT ON sys.v_$con_sysmetric_history    TO &monitor_user;
GRANT SELECT ON sys.v_$parameter                TO &monitor_user;
GRANT SELECT ON sys.v_$session                  TO &monitor_user;
GRANT SELECT ON sys.v_$sql                      TO &monitor_user;
GRANT SELECT ON sys.v_$version                  TO &monitor_user;

-- Explicit dictionary grants as a belt-and-braces measure for environments
-- where SELECT_CATALOG_ROLE is restricted.
GRANT SELECT ON sys.dba_objects                 TO &monitor_user;
GRANT SELECT ON sys.dba_errors                  TO &monitor_user;
GRANT SELECT ON sys.dba_tablespaces             TO &monitor_user;
GRANT SELECT ON sys.dba_data_files              TO &monitor_user;
GRANT SELECT ON sys.dba_temp_files              TO &monitor_user;
GRANT SELECT ON sys.dba_tablespace_usage_metrics TO &monitor_user;

-- The account is restricted by its privileges: it has no write grants.
ALTER USER &monitor_user PROFILE DEFAULT;

PROMPT
PROMPT Monitoring account ready. Verify it with:
PROMPT   sqlplus &monitor_user/<password>@//<host>:<port>/<service> @sql/01_verify_views.sql
PROMPT
