# Deploy with Docker and Nginx

Use a VPS with Docker Compose, Nginx, and a public DNS record pointing at the VPS. Issue a certificate for the domain through your ACME client, using its DNS validation flow or its temporary HTTP listener before enabling the included HTTPS configuration.

1. Copy `.env.example` to `.env.prod`. Generate a unique `DJANGO_SECRET_KEY` with `openssl rand -hex 32`. Set `DJANGO_ALLOWED_HOSTS` to your public hostname and include `127.0.0.1` for the container health check. Supply model credentials only when using the fallback.
2. Run `docker compose -f docker-compose.prod.yaml up -d --build`.
3. Copy [the Nginx configuration](../deployment/nginx.conf) to your site configuration directory. Replace the example hostname and certificate paths, then run `nginx -t` and reload Nginx.
4. Run `uv run python scripts/smoke_test.py https://YOUR_DOMAIN`, then `uv run python scripts/replay_night.py --url https://YOUR_DOMAIN` on a fresh instance before submission.
5. Record the exact deployed commit and keep the deployment available and unchanged throughout evaluation. The problem statement specifies a 48-hour evaluation window beginning at 10:00 PM on 10 December in Bangladesh time.

Compose exposes the API process only on the host loopback interface. Nginx supplies the forwarded HTTPS header and permits responses through the grader's eight-second timeout. Keep a single Uvicorn worker. Container restarts recover readiness but lose session state, pending requests, and cached responses. Size memory for all replayed nights since state is retained for the process lifetime.

Use the new production secret. The original repository revision included a populated Django secret in the tracked `.env` file. Its working-tree replacement contains no secret, but earlier commits may still contain the prior value.
