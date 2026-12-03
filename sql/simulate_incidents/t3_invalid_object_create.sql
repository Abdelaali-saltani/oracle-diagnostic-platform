CREATE OR REPLACE PROCEDURE bad_proc AS
BEGIN
  v_missing := 1;
END;
/
SHOW ERRORS PROCEDURE bad_proc
SELECT object_name, object_type, status FROM user_objects WHERE object_name = 'BAD_PROC';
SELECT line, position, text FROM user_errors WHERE name = 'BAD_PROC';
