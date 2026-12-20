# Pivot2 only. Do not overwrite the legacy /pivot/ or other projects' /api/.
#
# Front gateway authentication (REVIEW REQUIRED, not enabled here; no shared Nginx was changed).
# The shared dsh gateway defines `location = /__dsh_gate { internal; ... }` and
# `location @dsh_gate_login { return 302 /dsh-go; }` in 10-dsh.inc. After separate
# authorization, protect every Pivot2 and Magpie entry with that gate so an anonymous
# or cross-site request can never reach the automatic workbench session:
#
#   auth_request /__dsh_gate;
#   error_page 403 = @dsh_gate_login;
#
# Apply it to: location = /pivot2/, location ^~ /pivot2/api/ (above), and, in the
# Magpie include, location ^~ /magpie/ and location ^~ /_magpie/ (the official login
# POST target). auth_request is an internal subrequest, so /__dsh_gate itself is never
# exposed. Keep the existing Cache-Control "no-store" on /pivot2/api/: it stops proxies
# from caching a Set-Cookie response. The backend additionally refuses any workbench
# request that is not a deliberate same-origin navigation and returns 403 without a
# cookie; this Nginx gate is defence in depth, not a replacement for it.
auth_basic off;

location = /pivot2 { return 302 /pivot2/; }
location = /pivot2/ {
    alias /data/workspace/TencentProject/pivot2/.artifacts/production/current/frontend/dist/;
    try_files /index.html =404;
    add_header Content-Security-Policy "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self' ws: wss:; object-src 'none'; base-uri 'self'; form-action 'self'; frame-src 'self'; frame-ancestors 'none'" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header Referrer-Policy "same-origin" always;
    add_header Cache-Control "no-store" always;
}
location ^~ /pivot2/assets/ {
    alias /data/workspace/TencentProject/pivot2/.artifacts/production/current/frontend/dist/assets/;
    add_header Cache-Control "public, max-age=31536000, immutable" always;
    add_header X-Content-Type-Options "nosniff" always;
}
location ^~ /pivot2/api/ {
    auth_basic off;
    proxy_pass http://127.0.0.1:8441/api/;
    proxy_http_version 1.1;
    proxy_set_header Host $http_host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $dsh_fwd_proto;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection $connection_upgrade;
    proxy_buffering off;
    proxy_read_timeout 3600s;
    proxy_hide_header WWW-Authenticate;
    add_header Cache-Control "no-store" always;
    add_header X-Accel-Buffering "no" always;
}
