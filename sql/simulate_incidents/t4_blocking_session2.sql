SELECT SYS_CONTEXT('USERENV','SID') AS my_sid FROM dual;
UPDATE lock_demo SET val = 'S2 change' WHERE id = 1;
