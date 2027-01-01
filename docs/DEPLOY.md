# Putting this on a server

The `deploy` branch holds the server version. It runs the same app, built for
production, behind HTTPS, and asks for an email and a password.

## Where to run it, at no cost

| Choice | Good | Not so good |
| --- | --- | --- |
| **A free cloud server**, such as Oracle Cloud "Always Free" (Arm) | On day and night, so the daily search never misses | Free machines are often out of stock. Free limits were cut in 2026 and can change. Check the current terms, and keep backups elsewhere |
| **Your own computer** | Nothing to sign up for | Searches run only while it is on |

It needs 2 processor cores, 4 GB of memory and 20 GB of disk.

A web address is needed for HTTPS. Use a domain you own, or a free subdomain,
and point it at the server's IP address with an `A` record.

## First time

On the server, with Docker and its Compose plugin installed, and ports 80 and
443 open:

```bash
git clone --branch deploy <this repository> pra && cd pra
ops/make-env.sh
docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build --wait
```

`ops/make-env.sh` asks for the address, your email and a password of at least
14 characters. It makes every other secret itself. Use a new password, not the
one from your own computer.

Then put your search key after `SEARCH_API_KEY=` in `.env.production`, with
`SEARCH_PROVIDER=tavily`, and run the last command again.

## Moving your companies to the server

On your own computer:

```bash
docker compose exec api python -m app.cli backup
ls -t data/backups | head -2
```

Copy those two files to the server with `scp`. There, **instead of** the last
command of "First time":

```bash
ops/load-backup.sh db-....dump evidence-....tar
```

It stops without changing anything if the server already holds companies.

After the move, switch off automatic search on your own computer (Briefs,
Automatic search). Otherwise both copies spend the same monthly searches.

## Updating

```bash
git pull
docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build --wait
```

Database changes are applied on start. Make a backup first:

```bash
docker compose -f docker-compose.prod.yml --env-file .env.production exec api python -m app.cli backup
```

## Backups

Backups are written inside the server's `evidence` volume, under `/data/backups`.
A server that disappears takes them along, so copy them away now and then:

```bash
docker compose -f docker-compose.prod.yml --env-file .env.production cp api:/data/backups ./backups
```

## What protects it

- Only ports 80 and 443 are open. The database and the API are not reachable.
- Every page needs the login. Five wrong tries block that address for 15 minutes.
- Changing the email or the password signs out every device.
- The app refuses to start without a strong password and its own secrets.
- Search engines are told not to list it.
