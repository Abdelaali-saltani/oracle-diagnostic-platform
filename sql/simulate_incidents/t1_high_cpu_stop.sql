SELECT sid, serial#, status
FROM v$session
WHERE username = 'DIAG_TEST';
