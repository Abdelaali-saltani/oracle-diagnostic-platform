BEGIN
  -- R5 warns at 300 seconds, so keep this SQL execution active past that threshold.
  DBMS_SESSION.SLEEP(600);
END;
/
