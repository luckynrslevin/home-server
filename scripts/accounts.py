"""Rules for the accounts in sso_users of a host config file.

Shared by the setup script and by the form on the dashboard
(scripts/accounts_worker.py).
"""
import re

# Accounts the apps create themselves. Apps link an account of sso_users to an
# existing one of the same name, which would hand these over.
APP_ACCOUNTS = {
    "nextcloud_admin_user": "ncadmin",
    "jellyfin_admin_user": "jellyfinadmin",
    "paperless_admin_user": "admin",
}
RESERVED = {"anonymoususer", "consumer", "root"}
PASSWORD_MIN = 8


def email_of(account, domain):
    """The address the roles use: name@domain if none is set."""
    return str(account.get("email") or f"{account.get('name')}@{domain}").lower()


def name_problem(name, config):
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,30}", name):
        return "name: lower case letters, digits, dot, hyphen and underscore, at most 31 characters"
    if name in [str(u.get("name")).lower() for u in config.get("sso_users") or []]:
        return f"name: '{name}' exists already"
    if name in RESERVED | {str(config.get(k) or v).lower() for k, v in APP_ACCOUNTS.items()}:
        return f"name: '{name}' is used by an app itself"
    return None


def email_problem(email, config):
    domain = config.get("caddy_domain")
    if len(email) > 254 or not re.fullmatch(r"[^\s@<>\"',;:]+@[^\s@<>\"',;:]+", email):
        return "e-mail: not a valid address"
    if email.lower() in [email_of(u, domain) for u in config.get("sso_users") or []]:
        return "e-mail: another account has this address; apps match accounts by it"
    if email.lower() == str(config.get("immich_admin_email") or f"admin@{domain}").lower():
        return "e-mail: this address belongs to the local administrator of Immich"
    return None


def password_problem(password):
    if len(password) < PASSWORD_MIN:
        return f"password: at least {PASSWORD_MIN} characters"
    if len(password) > 128 or not password.isprintable():
        return "password: at most 128 characters, no control characters"
    return None


def problem(account, config):
    """What is wrong with a new account, or None."""
    return (name_problem(account["name"], config)
            or email_problem(account["email"], config)
            or password_problem(account["password"]))
