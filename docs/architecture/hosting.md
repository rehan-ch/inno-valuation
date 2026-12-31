# Hosting

How the app runs live, how a release gets there, and how to get the data back. Phase 8, P8.05. The images themselves are described in `docker.md`.

## The setup

One small server on AWS runs everything, in Docker (`deploy/compose.yml`):

| Service | What it is | Reachable from outside |
|---|---|---|
| `proxy` | Caddy. Holds the HTTPS certificate (from Let's Encrypt, renewed by itself), sends plain http to https, and passes paths under `/api/` to the API and everything else to the website. | Yes: ports 80 and 443 |
| `web` | The website image. | No |
| `api` | The backend image, as the API. | No |
| `worker` | The backend image, as the background worker: one job at a time. | No |
| `postgres` | The database, on the server's disk. | No |
| `redis` | The queue of background jobs and the request limits, kept on disk. | No |

Outside the server, one private S3 bucket holds the report files (`reports/...`) and the database backups (`backups/db/...`). The server's role gives access to it; no AWS key is stored anywhere.

Why one server and not a load balancer with a managed database: the hosting has to fit the AWS free credits (decisions 2026-12-17). What that gives up is named under "Not there yet".

Two things in this setup are easy to get wrong and are checked by the code:

- **One address.** The website and the API share one host (`docker.md`, "One address"). The proxy does the routing; `FRONTEND_ORIGIN` and the website image's `NEXT_PUBLIC_API_BASE_URL` are both `https://<the address>`.
- **Whose word on a visitor's address.** The API trusts only the proxy (`FORWARDED_ALLOW_IPS` is the proxy's fixed address on the Docker network, `10.89.0.2`). The proxy writes `X-Forwarded-For` itself and drops what a visitor sent. The Docker network hands other containers addresses from the upper half only, so nothing else can be given the proxy's address.

## What has to exist on AWS

| Resource | Settings that matter |
|---|---|
| S3 bucket | Same region as the server (see "The region" below). Block all public access. Default encryption. Versioning on. |
| IAM role for the server | `s3:GetObject`, `s3:PutObject`, `s3:DeleteObject` on the bucket's objects and `s3:ListBucket` on the bucket. |
| Security group | In: TCP 80 and 443 from anywhere, TCP 22 from the developer's address only. Out: all. |
| Key pair | For SSH. |
| EC2 server | `t3.small` (2 GB), Ubuntu Server 24.04 LTS (x86_64), 20 GB gp3 disk, encrypted (it can be made larger later without stopping the server). The role, the security group and the key pair attached. Metadata version "V2 only" and **metadata response hop limit 2**: with 1, the containers cannot reach the role and report files fail. |
| Elastic IP | Attached to the server, so its address survives a stop and start. |
| DNS record | An `A` record for the site's address, pointing at the Elastic IP. It must be in place before the first release: the certificate is asked for when the proxy starts. |

Optional: a lifecycle rule on the bucket that deletes objects under `backups/` after 30 days and earlier versions after 30 days; an AWS Budgets alert.

Not needed: a load balancer, RDS, ElastiCache, a NAT gateway, a certificate in ACM, Secrets Manager.

## Preparing a new server, once

1. Copy the `deploy/` folder to the server and run the set-up script. It installs Docker and the AWS command line, adds 2 GB of swap, makes `/srv/innovaluation` and sets the nightly backup.

   ```bash
   rsync -a deploy/ ubuntu@<server>:deploy/
   ssh ubuntu@<server> 'sudo deploy/server/setup.sh'
   ```

2. Fill in the server's settings, `/srv/innovaluation/settings.env` (owner root, mode 600), from `deploy/settings.example`. Make `SECRET_KEY` and `POSTGRES_PASSWORD` on the server with `openssl rand -hex 32`; they are written nowhere else. `POSTGRES_PASSWORD` is fixed once the database has been made.

3. Check that the server reaches the bucket through its role: `aws s3 ls s3://<bucket>/` on the server answers without an error.

## Releasing

From a developer's machine, on a clean checkout of `main`:

```bash
RELEASE_HOST=ubuntu@<server> RELEASE_DOMAIN=<the address> bin/release
```

It builds both images from the commit that is checked out (the tag is the commit's id), sends them and the `deploy/` folder over SSH, and runs `deploy/server/release.sh` on the server, which:

1. backs up the database to S3 (skipped on the very first release);
2. runs the database updates (`alembic upgrade head`); if they fail, nothing is replaced and the release before stays in use;
3. replaces the API, the worker and the website and waits until each answers its health check;
4. keeps the images of this release and the one before it, and removes older ones.

Then `bin/smoke-test` runs against the live address: the website and the API answer on the one address, the API reaches its database and its queue, plain http goes to https, the API docs are not served, the security headers are on, and the API allows no other site's origin. It signs in nowhere and changes nothing. Run it by hand at any time: `bin/smoke-test https://<the address>`.

A release replaces the containers one after another, so the site is away for some seconds. Deploying a release that changes `SECRET_KEY` signs everyone out.

### Going back

```bash
RELEASE_HOST=ubuntu@<server> RELEASE_DOMAIN=<the address> bin/release --rollback
```

starts the images of the release before. It does not undo a database update. If the newer release changed the database in a way the older code cannot read, restore the backup that was made just before that release (below); everything written since is lost, so prefer fixing forward.

### Changing the site's address

The site answers on one address, `SITE_DOMAIN`. Other addresses can send a visitor on to it: `SITE_REDIRECT_DOMAINS` in the settings file lists them (`www.<the address>`, or the address the site had before), and the proxy answers each with a permanent redirect that keeps the path and the query. Nothing is served under another name, so the session's cookies and the content policy still know one host.

To move the site to a new address:

1. Point the new address's DNS record at the server (and that of every address in `SITE_REDIRECT_DOMAINS`). The proxy asks for a certificate per address when it starts; a name that does not reach the server yet gets none until it does.
2. In the settings file, set `SITE_DOMAIN` to the new address and put the old one in `SITE_REDIRECT_DOMAINS`.
3. Release with the new `RELEASE_DOMAIN`: the website image carries the address. `SMOKE_REDIRECT_FROM="<old address> www.<new address>"` in front of `bin/release` makes the smoke test check the redirects too.

Everyone signs in again after a move (the cookies belong to the old host), and links in emails sent before it arrive through the redirect. The site sends `Strict-Transport-Security` with `includeSubDomains`, so once it is on a bare domain a browser that has visited it will open every name under that domain over HTTPS only, for a year.

## Backups and restore

- **When:** every night at 02:30 UTC (a systemd timer, `innovaluation-backup.timer`) and before every release. By hand: `sudo /srv/innovaluation/deploy/server/backup.sh`.
- **What:** the whole database, in Postgres's own format, to `s3://<bucket>/backups/db/<year>/<month>/`. The script lists the file's contents before uploading and refuses a dump with no table data. The newest backup also stays on the server.
- **Report files** are not in the backup: they are in the same bucket already, and with versioning on, a deleted file can be brought back. A report whose file is lost can be made again from its stored snapshot.
- **Proving a backup restores**, without touching live data:

  ```bash
  sudo /srv/innovaluation/deploy/server/restore.sh --check latest
  ```

  restores into a scratch database, prints how many rows each table holds, and drops it again. Do this after the first release and now and then after.
- **Restoring for real:**

  ```bash
  sudo /srv/innovaluation/deploy/server/restore.sh --replace latest
  ```

  (or a key in the bucket, or a file). It asks for the site's address to be typed, stops the API and the worker, replaces the database and starts them again. Everything written since the backup is lost.
- **If the server itself is lost:** make a new one as above with the same settings file contents, release, then restore the newest backup. The certificate is asked for again by itself. So keep a copy of the settings file's secrets somewhere safe that is not the server; without `SECRET_KEY` everyone is signed out, which is the only loss.

## Looking at the running app

On the server, `dc` below stands for `sudo /srv/innovaluation/deploy/server/dc`, which is `docker compose` with the live setup's settings and the release in use:

- `dc ps`: each service and whether it is healthy.
- `dc logs --tail 100 api` (or `worker`, `web`, `proxy`): the latest log lines. Each container keeps about 50 MB of log and drops the oldest.
- `systemctl list-timers innovaluation-backup.timer` and `journalctl -u innovaluation-backup`: when the backup last ran and what it said.

The app's own logs name records by id and never carry a client's text (`log_privacy.py`); the proxy's access log leaves out cookies and the request token.

## Watching the site from outside

Two addresses say whether the site works. Each answers without signing in, and its status alone is the answer, so any monitor can read it:

| Address | 200 means | When it is not 200 |
|---|---|---|
| `https://innovaluation.enterprises/` | The proxy and the website answer. | The server, the proxy or the website is away. |
| `https://innovaluation.enterprises/api/v1/health/ready` | The proxy and the API answer, and the API reaches its database and its queue (Redis). | 503 says in its message which of the two did not answer; anything else means the server, the proxy or the API is away. |

`/api/v1/health` is not the one to watch: it answers 200 whenever the API process runs, also with the database away (its body says `"database":"error"`). The API container's own health check uses it, so that a database away for a moment does not mark the API as broken. Neither address asks the background worker; Docker restarts a worker that stops, and the admin panel's health page shows whether one answers.

### The scheduled check

GitHub runs `bin/site-check` against the live address (`.github/workflows/site-check.yml`). It does two things:

1. The smoke test, `bin/smoke-test`: both addresses above, the security headers, the redirects from `www` and `app`, the API docs not served. A failure counts only when a second try a minute later fails too.
2. The certificate of each of the three names must be good for at least 10 more days. The proxy renews a certificate about a month before it ends, so fewer than 10 days left means the renewal has been failing, with time left to find out why.

When it fails, GitHub emails the person who last changed the schedule in the workflow file (their GitHub notification settings must keep "failed workflows" on), and the run under the repository's Actions tab shows which check failed. By hand: "Run workflow" on that tab, or

```bash
bin/site-check https://innovaluation.enterprises www.innovaluation.enterprises app.innovaluation.enterprises
```

What it cannot do is notice a short outage. The workflow asks for a run every 30 minutes, but GitHub starts scheduled runs when it has room: the hourly job of this repository ran about every 6 hours between 2026-12-19 and 2026-12-30 (40 runs; the longest gap was 11.8 hours). So this check finds a site that has been away for hours, a setting that came undone and a certificate that is not being renewed. GitHub also switches schedules off in a repository that has had no commit for 60 days (it sends an email first); they are switched on again on the Actions tab.

### A check every few minutes

Not there yet. It needs an account at an uptime service, which asks both addresses in the table above every few minutes from several places and emails when one stops answering 200. Set it to alert after two failed tries in a row, and to whoever should be told. Nothing in the app has to change for it.

### When a check says the site is down

1. `bin/smoke-test https://innovaluation.enterprises` from your own machine says which part fails.
2. On the server, `dc ps` shows which service is not healthy and `dc logs --tail 100 <service>` what it said last (see "Looking at the running app").
3. If the server does not answer at all, not even over SSH, look at it in the AWS console. SSH is open to one address only (see "The server as it is").
4. If it began right after a release: `bin/release --rollback` (see "Going back").
5. A certificate that is not renewed: `dc logs proxy` says why. The usual cause is a DNS record that no longer points at the server.

## Trying all of this on a developer's machine

```bash
deploy/trial up     # build, release, smoke test, backup, restore check
deploy/trial down   # remove it
```

runs the same compose file, proxy and server scripts as "production", with an S3 stand-in in place of AWS and a certificate the proxy signs itself. The top of `deploy/trial` says how to open it in a browser. Checked this way on 2026-12-17, with the demo company's data copied in by `restore.sh --replace`: sign-in, a saved change and a PDF report (drawn by the worker, stored in the bucket, downloaded through the API) all worked in a browser on the one address, with no console error and no failed request; a forged `X-Forwarded-For` did not reach the API; a second release on top of the first backed up first, and releasing the earlier tag again brought it back. The whole app used about 560 MB of memory after that light use.

## The region

Asia Pacific (Sydney), `ap-southeast-2`, and it is not a choice. The account is on AWS's newer sign-up, where the console has no region menu: AWS picked the region from the account's contact address when it was opened, and it stays. A different region needs the account moved to a paid plan and its "advanced features" switched on, which cannot be undone; not worth it for this. `AWS_DEFAULT_REGION` in the settings file is `ap-southeast-2`.

## Cost and the credits

About 25 US dollars a month in Sydney (server about 19.30, a 20 GB disk about 1.90, public address about 3.65, S3 cents). The server's hourly price, 0.0264, is from two price-comparison sites on 2026-12-17; the disk and address prices are from memory. The console showed 100 US dollars of credits and 127 days remaining on 2026-12-17; at this rate the credits last about 122 days. AWS closes an account on its free plan when the credits or the period run out, whichever comes first, unless it is moved to a paid plan, and keeps the data for 90 days after; so before mid-April 2027 the account has to be upgraded, or the app moved.

## The server as it is

Made by hand in the AWS console on 2026-12-17 and first released on 2026-12-18: one `t3.small` in Sydney with the Elastic IP `16.178.105.21`, the role `innovaluation-server` and the bucket `innovaluation-storage`.

- **The address is `https://innovaluation.enterprises`** since 2026-12-22: the `A` record for `@` in the domain's DNS at GoDaddy points at the Elastic IP (it pointed at GoDaddy's own page before), `www` is a `CNAME` that follows it, and `www` and `app` only send visitors on (`SITE_REDIRECT_DOMAINS`). Release `1029ce2746be` from `main` made the move; each of the three names has its own certificate, and the smoke test passed with both redirects. Its first run failed because the developer's machine still had the old DNS answer and reached GoDaddy's page: check with `SMOKE_CURL_ARGS="--resolve <address>:443:<server IP>"` before suspecting the release. The settings file from before is kept as `settings.env.before-main-address`.
- **The address before it was `https://app.innovaluation.enterprises`**, from 2026-12-18 to 2026-12-22: an `A` record for `app` on `innovaluation.enterprises`, in that domain's DNS at GoDaddy, points at the Elastic IP. For its first hours the site answered on a stand-in, `16-178-105-21.sslip.io` (sslip.io is a public service that turns an address written into a name back into that address, which is enough for Let's Encrypt to issue a certificate); that name no longer serves the app. The move was one DNS record, `SITE_DOMAIN` in the settings file and one release with the new `RELEASE_DOMAIN` (the website image carries the address); the proxy asked for the new certificate by itself, and the settings file from before is kept beside the new one as `settings.env.before-domain`. Everyone signs in again after such a move, and links in emails sent before it stop working.
- **Seen working on the server on 2026-12-18:** the set-up script and the whole of `bin/release`; the certificate; the smoke test (16 checks); the role reaching the bucket from the server and from inside a container; a backup to the bucket and `restore.sh --check latest` (23 tables); the API logging a visitor's real address and not a forged `X-Forwarded-For`; the public pages in a browser without an error. A PDF report went through the real bucket the same day, once the demo company was in. Two more releases followed the same day, both from `main` (`1fdfaac6ddec`): the second with its backup before the database updates, and the third to move the site to its real address, after which the smoke test passed there and the API took a request from the new address.
- **It holds no company, neither the demo company nor a client's.** Looked up on the live database on 2026-12-31: two accounts, the platform admin's and one ordinary account made through sign-up on 2026-12-22, and no organisation, idea, assessment, result or report. It stays that way for Amy's testing, which starts from sign-up (decisions 2026-12-31). Do not load the demo company with `restore.sh --replace`: it replaces the whole database, accounts included.
- **It held the demo company at first.** With no email there was no way to make an account, so on 2026-12-18 the demo company (Northwind Outfitters, `docs/demo.md`) was seeded into a scratch database on a developer's machine, where the seed is allowed to run, and loaded into the then empty live database with `restore.sh --replace`. A platform admin account was added the same way. Their passwords were then set to new random ones on the server (the seed's password is public in this repository) and kept only there, in `/srv/innovaluation/demo-accounts.txt` (root only). Later that day the seven accounts' addresses were moved to `innovaluation.enterprises` (`dana.northwind@innovaluation.enterprises` and so on, `admin@innovaluation.enterprises`), after a backup: the demo accounts had been seeded on `.example` addresses and the admin on `innovaluation.com`, which is not the team's domain. Sign-in with the new addresses was checked for the owner, the consultant and the admin. The demo company was gone by 2026-12-31. When it was removed was not written down; the oldest entry in the live activity log, the grant of the platform admin on 2026-12-22 at 16:19 UTC, suggests the database was emptied shortly before that. The demo passwords in that file open nothing any more, and the admin's was changed on 2026-12-23.
- **Email works since 2026-12-22**, through Resend, from `no-reply@innovaluation.enterprises` (the only domain the team holds). Three records in the domain's DNS at GoDaddy verify it there: a `TXT` record `resend._domainkey` with the DKIM key, and `CNAME` records `send` and `rsend` pointing at Resend. The names are easy to mix up: the key belongs at `resend._domainkey`, and a `CNAME` left at that name keeps the `TXT` record out. The domain's DMARC record says quarantine, so mail that failed the check would land in spam. `RESEND_API_KEY` in the settings file is a key that may only send (it starts with `re_`; the long text starting `p=` on Resend's domain page is the DKIM record, not a key), and the settings file from before is kept as `settings.env.before-email`. Seen working: an account made on the live site with a real address got its verification email. The admin panel's test email goes to the admin's own address, which on the demo's admin account has no mailbox; the same holds for every demo account, so do not send to them.
- **Not seen yet on the server:** a rollback. (The nightly timer has fired by itself: 02:34 UTC on 2026-12-18, and its backup is in the bucket.) `bin/release --rollback` would not work as things stand: the release the server names as the one before is `522510ea9752`, whose website image was built for `app.innovaluation.enterprises`. It is of use again after the next release.
- **SSH is open to one address only.** The security group lets port 22 in from the developer's IPv4 address at the time; when that address changes, the rule has to be replaced in the console (an IPv6 rule cannot be edited into an IPv4 one: delete it and add a new one).
- **The first release was made from the branch before its changes were committed** (its name ends in `-uncommitted`); every release since has come from a clean checkout of `main`. `bin/release` counts files git does not track as changes, so a working folder that holds any needs a separate clean checkout (`git worktree add <folder> main`).

## Not there yet

- A separate staging server: there is none on this budget. The live server before it is announced is the staging, and `deploy/trial` is the rehearsal.
- A check from outside every few minutes: the scheduled check runs a few times a day (see "Watching the site from outside"), so a short outage goes unnoticed until an uptime service is set up.
- An error tracker: nothing collects the API's errors. They are in the server's logs only.
- Releases are run from a developer's machine, not by GitHub on its own.
- The AI needs `ANTHROPIC_API_KEY`; until it is set everything that needs the AI stays hidden.
