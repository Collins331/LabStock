# LabStock

LabStock tracks stock, lot expiry, opened containers, and reordering for diagnostic laboratories. Each client uses a separate workspace with its own inventory, staff, display name, color theme, and expiry warning window.

## Run locally

Use Python 3.12 or newer. Create a virtual environment, activate it, and copy `.env.example` to `.env` if you do not already have local settings.

```bash
python -m venv .venv
source .venv/bin/activate
cp -n .env.example .env
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py runserver 127.0.0.1:8731
```

In PowerShell, activate with `.\.venv\Scripts\Activate.ps1` and copy with `if (-not (Test-Path .env)) { Copy-Item .env.example .env }`. Open [LabStock on localhost](http://127.0.0.1:8731/).

To try the demo, run `python manage.py seed_demo` against a local SQLite database with `DJANGO_DEBUG=1`. Sign in as `admin`, `storekeeper`, `tech`, or `viewer` with the password `labstockdemo`. The demo administrator belongs to two workspaces so you can try switching between them.

The public homepage lives at `/`. **Request a demo** opens the contact section, and form submissions appear under **Inventory → Contact inquiries** in Django Admin. Override the public contact details with `LABSTOCK_DEMO_EMAIL`, `LABSTOCK_CONTACT_PHONE`, and `LABSTOCK_CONTACT_WHATSAPP`. Use international format for phone numbers. Existing users can sign in at `/login/` and open their workspace at `/dashboard/`.

## Set up a client workspace

1. Run `python manage.py createsuperuser` once to create an operator account. In Django Admin at `/admin/`, create an ordinary user for the client’s first workspace administrator. Set their email address and share initial credentials through your approved channel.
2. Create the workspace and its initial membership.

   ```bash
   python manage.py provision_workspace "Ridgeway Diagnostics" --slug ridgeway --admin ridgeway-admin
   ```

3. Ask the client administrator to sign in and open **Settings**. They can set the workspace name, select a theme, set the expiry warning window, and generate a single-use invitation link with a staff role. Share each link privately with its intended recipient. Links expire after seven days, and administrators can revoke them in Settings.
4. The recipient can create an account from the link or sign in to an existing account with the invited email address. Administrators can change roles and deactivate workspace access on the Team list.
5. Add a **Location** and an **Item** to start receiving stock. Add **Suppliers** to record order lead times and preferred vendors. Item units are fixed after creation to preserve the meaning of recorded quantities.

| Role | Access |
| --- | --- |
| Admin | Workspace branding, staff, warning preferences, catalog, and stock workflows |
| Storekeeper | Warning preferences, catalog, and stock workflows |
| Technician | Stock workflows and inventory views |
| Viewer | Read-only inventory views |

## Send invitations and inquiry notifications with Resend

1. [Verify a sending domain in Resend](https://resend.com/docs/dashboard/domains/introduction) and create a sending-only API key.
2. Set `RESEND_API_KEY` and `DEFAULT_FROM_EMAIL` in the hosting environment or your local `.env`. Use a sender on your verified domain, such as `LabStock <invitations@mail.example.com>`.
3. After reloading the app, open **Settings → Invite member**, create the link, and select **Email invitation**. Create invitations from the public HTTPS address so the recipient can open the emailed link.

LabStock uses [Resend’s SMTP service](https://resend.com/docs/send-with-smtp) over STARTTLS on port 587. You can copy and share the same link manually when email is unconfigured or a send fails.

New homepage inquiries are saved in Django Admin and emailed to `LABSTOCK_DEMO_EMAIL`. Set `LABSTOCK_INQUIRY_EMAIL` to route these notifications to a different inbox. The visitor’s email is the reply address. If a send fails, select the pending inquiry in Django Admin and choose **Email selected pending inquiries** to retry delivery.

## Deploy with PostgreSQL and HTTPS

Configure these variables in the hosting environment.

| Variable | Example or purpose |
| --- | --- |
| `DJANGO_SETTINGS_MODULE` | `config.production` |
| `DJANGO_SECRET_KEY` | A stable random secret of at least 50 characters. Generate one with `python -c "import secrets; print(secrets.token_urlsafe(64))"`. |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated hostnames such as `inventory.example.com`. |
| `DATABASE_URL` | A PostgreSQL connection URL from your provider. Percent-encode reserved characters in credentials. Production defaults to `sslmode=require`. Pass your provider’s certificate-verification settings when available. |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Optional comma-separated HTTPS origins when a deployment requires cross-origin form submissions. |

You can also configure PostgreSQL with `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, and `POSTGRES_PORT`. Use a managed PostgreSQL instance or configure regular backups and test restoration separately.

```bash
python -m pip install -r requirements.txt
python manage.py check --deploy
python manage.py migrate
python manage.py collectstatic --noinput
waitress-serve --listen=127.0.0.1:8731 --url-scheme=https config.wsgi:application
```

The Waitress example assumes an HTTPS-terminating reverse proxy on the same machine. Have the proxy redirect public HTTP to HTTPS, preserve the public Host header, and forward only HTTPS requests to the private Waitress listener. For a hosting platform that relies on `X-Forwarded-Proto`, use `DJANGO_TRUST_PROXY_HTTPS=1` only if the platform strips client-supplied values and sets its own trusted header. WhiteNoise serves collected static files. Configure the load balancer to probe `GET /healthz/` over HTTPS with the deployment hostname. Apply rate limits at the edge for sign-in and invitation endpoints.

Django’s deployment check reports warnings for optional HSTS subdomain coverage and preload. Evaluate those domain-wide policies separately before opting in.

Production disables demo seeding. If a deployment database contains demo accounts from an earlier install, disable them before accepting clients. Rotate any database credentials previously stored in source control.

See [Django’s deployment checklist](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/) and [WhiteNoise’s Django configuration guide](https://whitenoise.readthedocs.io/en/stable/django.html).

### Deploy on Vercel

Use the Django framework preset and enable Vercel’s system environment variables so the build and function both use `config.production`. Set `DJANGO_SECRET_KEY` and `DATABASE_URL` for each environment you deploy. LabStock accepts the deployment, branch, and production hostnames Vercel supplies. Use `DJANGO_ALLOWED_HOSTS` for any additional domains.

If a build reports `DJANGO_SETTINGS_FAILED` for `DJANGO_SECRET_KEY`, check the failed deployment’s environment in Vercel. A push to a branch other than the configured production branch normally uses **Preview**. Add or update `DJANGO_SECRET_KEY` under **Settings → Environment Variables** for that environment. For a Preview deployment, check whether the branch has an override for that key. Redeploy after saving the change. [Vercel environment scopes](https://vercel.com/docs/environment-variables#environments)

Vercel runs `collectstatic` during the build. If an invocation returns a 500, open the failed request in Runtime Logs to see its exception. [Vercel’s Django guide](https://vercel.com/docs/frameworks/full-stack/django)

## Verify changes locally

Run the test suite with `.env` loading disabled so it uses SQLite whenever no database variables are exported.

```bash
PYTHON_DOTENV_DISABLED=1 python manage.py test
```

In PowerShell, set `$env:PYTHON_DOTENV_DISABLED = '1'` before running `python manage.py test`.
