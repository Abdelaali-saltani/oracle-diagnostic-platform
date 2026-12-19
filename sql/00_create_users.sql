-- Oracle Diagnostic Platform — monitoring account (Person 1)
-- Run as SYSDBA against the PDB where the application collects metrics:
--   sqlplus sys/<sys_password>@localhost:1521/ORCLPDB as sysdba
--   @sql/00_create_users.sql
--
-- CHANGE THE PASSWORD BEFORE RUNNING. Never commit a real password.
-- The account is read-only: no CREATE TABLE, no quota, no DML grants.

DEFINE diag_password = "ChangeMe_Str0ng!"

PROMPT Creating read-only account DIAG_MONITOR ...
CREATE USER DIAG_MONITOR IDENTIFIED BY "&diag_password"
    DEFAULT TABLESPACE USERS
    QUOTA 0 ON USERS;

-- Connect and use the data dictionary / dynamic performance views.
GRANT CREATE SESSION TO DIAG_MONITOR;
GRANT SELECT_CATALOG_ROLE TO DIAG_MONITOR;

-- Explicit grants for the views queried by the collectors and rules.
GRANT SELECT ON V_$DATABASE                   TO DIAG_MONITOR;
GRANT SELECT ON V_$INSTANCE                   TO DIAG_MONITOR;
GRANT SELECT ON V_$PARAMETER                  TO DIAG_MONITOR;
GRANT SELECT ON V_$SYSMETRIC                  TO DIAG_MONITOR;
GRANT SELECT ON V_$SYSMETRIC_HISTORY          TO DIAG_MONITOR;
GRANT SELECT ON V_$SESSION                    TO DIAG_MONITOR;
GRANT SELECT ON V_$SQL                        TO DIAG_MONITOR;
GRANT SELECT ON V_$LOCK                       TO DIAG_MONITOR;
GRANT SELECT ON DBA_TABLESPACE_USAGE_METRICS  TO DIAG_MONITOR;
GRANT SELECT ON DBA_TABLESPACES               TO DIAG_MONITOR;
GRANT SELECT ON DBA_DATA_FILES                TO DIAG_MONITOR;
GRANT SELECT ON DBA_FREE_SPACE                TO DIAG_MONITOR;
GRANT SELECT ON DBA_OBJECTS                   TO DIAG_MONITOR;
GRANT SELECT ON DBA_ERRORS                    TO DIAG_MONITOR;

PROMPT Done. Put the same password in ORACLE_PASSWORD in your local .env.
