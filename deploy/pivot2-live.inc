# Pivot2 only. Do not overwrite the legacy /pivot/ or other projects' /api/.
location = /pivot2 { return 302 /pivot2/; }
location = /pivot2/ {
    alias /data/workspace/TencentProject/pivot2/frontend/dist/;
    try_files /index.html =404;
    add_header Content-Security-Policy "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-src 'self'; frame-ancestors 'none'" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header Referrer-Policy "same-origin" always;
    add_header Cache-Control "no-store" always;
}
location ^~ /pivot2/assets/ {
    alias /data/workspace/TencentProject/pivot2/frontend/dist/assets/;
    add_header Cache-Control "public, max-age=31536000, immutable" always;
    add_header X-Content-Type-Options "nosniff" always;
}
location ^~ /pivot2/api/ {
    proxy_pass http://127.0.0.1:8441/api/;
    proxy_http_version 1.1;
    proxy_set_header Host $http_host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $dsh_fwd_proto;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection $connection_upgrade;
    proxy_buffering off;
    proxy_read_timeout 3600s;
    add_header Cache-Control "no-store" always;
    add_header X-Accel-Buffering "no" always;
}
