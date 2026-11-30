# Security policy

Please report security problems **privately**: use **Security > Report a vulnerability** on
this repository (GitHub private vulnerability reporting).  Do not open a public issue.

Relevant areas: the standalone app's local web server (it binds to 127.0.0.1 and requires a
per-run token and a matching Host header on every API call), the installers, and file parsing
(scan files, project JSON).

Only the latest release is supported with fixes.
