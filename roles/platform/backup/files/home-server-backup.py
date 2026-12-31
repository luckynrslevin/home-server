#!/usr/bin/python3 -I
"""Backup of the home server with restic, to a folder on the NAS.

  home-server-backup run                     back up every app (nightly timer)
  home-server-backup restic <arguments>      run restic on the backups, e.g.
                                             snapshots, find, dump, restore
Used by the playbooks:
  home-server-backup check                   is the share there, is the password right?
  home-server-backup find [--date D] [--release R] <app>..
                                             newest snapshot (up to that day) as JSON;
                                             only of the same major release as R
  home-server-backup restore <snapshot> <app> [--with-media] [--volume V] [--to DIR]
  home-server-backup dump-db <snapshot> <container>
Used by scripts/releases.py:
  home-server-backup keep <release>          the newest snapshots, made before the upgrade to
                                             that release, are not removed until the next one

Every app has its own snapshots, tagged with its name. One snapshot holds the
app's volumes, its database dumps, the versions of its images and the release
of this project, so they always belong together. Settings: /etc/home-server-backup.json.
"""
import argparse
import contextlib
import datetime
import fcntl
import json
import os
import pwd
import re
import shutil
import signal
import smtplib
import socket
import ssl
import subprocess
import sys
from email.message import EmailMessage

CONFIG = "/etc/home-server-backup.json"
# The last run, for the dashboard: readable by everybody on the host, no secrets.
STATUS = "/var/lib/home-server-backup-status.json"
LOG = "/var/log/home-server-backup.log"
LOCK = "/run/home-server-backup.lock"
MOUNT = "/mnt/backup"
STAGING = "/var/lib/home-server-backup"  # database dumps and meta.json, during a run
CHECK_PARTS = 26  # the weekly check reads one of these parts of all data
NO_REPOSITORY, WRONG_PASSWORD, INCOMPLETE = 10, 12, 3  # exit codes of restic


class BackupError(Exception):
    pass


def log(text):
    line = f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {text}"
    print(line, file=sys.stderr, flush=True)
    with open(LOG, "a", encoding="utf-8") as file:
        file.write(line + "\n")


def command(argv, **options):
    """Runs a command; its error output is in the exception."""
    done = subprocess.run(argv, stderr=subprocess.PIPE, text=True, cwd="/tmp", check=False, **options)
    if done.returncode:
        raise BackupError(f"{' '.join(argv[:12])}: exit code {done.returncode}: {done.stderr.strip()[-1500:]}")
    return done.stdout


def as_user(user, *argv, **options):
    runtime = f"/run/user/{pwd.getpwnam(user).pw_uid}"
    return command(["sudo", "-u", user, f"XDG_RUNTIME_DIR={runtime}",
                    f"DBUS_SESSION_BUS_ADDRESS=unix:path={runtime}/bus", *argv], **options)


def volume_path(user, volume):
    return as_user(user, "podman", "volume", "inspect", volume, "--format", "{{.Mountpoint}}",
                   stdout=subprocess.PIPE).strip()


def major(release):
    """'v3.1.0' -> '3'; None for a branch or an unknown release."""
    match = re.match(r"v(\d+)\.", release or "")
    return match and match[1]


def id_ranges(user):
    """The host's IDs for the containers of this user."""
    entry = pwd.getpwnam(user)
    ranges = {"uid": entry.pw_uid, "gid": entry.pw_gid}
    for kind in ("subuid", "subgid"):
        with open(f"/etc/{kind}", encoding="utf-8") as file:
            fields = [line.strip().split(":") for line in file]
        start, count = next((int(f[1]), int(f[2])) for f in fields if f[0] in (user, str(entry.pw_uid)))
        ranges[kind] = [start, count]
    return ranges


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def load_status():
    try:
        with open(STATUS, encoding="utf-8") as file:
            return json.load(file)
    except (OSError, ValueError):
        return {}


def save_status(status):
    with open(STATUS + ".new", "w", encoding="utf-8") as file:
        json.dump(status, file, indent=1)
    os.chmod(STATUS + ".new", 0o644)
    os.replace(STATUS + ".new", STATUS)


class Backup:
    def __init__(self, config):
        self.config = config
        # The backup_manifest of every role, with its name.
        self.apps = {app["_role_name"]: app for app in config["apps"]}
        self.errors = 0
        self.messages = []

    def error(self, text):
        self.errors += 1
        self.messages.append(str(text)[:500])
        log(f"ERROR: {text}")

    @contextlib.contextmanager
    def share(self):
        """Mounts the share; one process at a time."""
        with open(LOCK, "w", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            os.makedirs(MOUNT, exist_ok=True)
            if not os.path.ismount(MOUNT):
                command(["mount", "-t", "nfs", "-o", "noatime,hard,_netdev,vers=4", self.config["share"], MOUNT])
            try:
                yield
            finally:
                command(["umount", MOUNT])

    def restic(self, *argv, ok=(0,), **options):
        env = {**os.environ, "RESTIC_REPOSITORY": f"{MOUNT}/restic", "RESTIC_PASSWORD": self.config["password"],
               "RESTIC_CACHE_DIR": "/var/cache/home-server-backup"}
        done = subprocess.run(["restic", *argv], env=env, text=True, check=False, cwd="/tmp",
                              **{"stderr": subprocess.PIPE, **options})
        if done.returncode == WRONG_PASSWORD:
            raise BackupError("backup_restic_password of the config file does not open the existing backups on "
                              f"the NAS ({self.config['share']}/restic)")
        if done.returncode not in ok:
            raise BackupError(f"restic {argv[0]}: exit code {done.returncode}: {(done.stderr or '').strip()[-1500:]}")
        return done

    def repository_exists(self):
        return self.restic("cat", "config", "--no-lock", "-q", ok=(0, NO_REPOSITORY),
                           stdout=subprocess.DEVNULL).returncode == 0

    def snapshots(self, app):
        out = self.restic("snapshots", "--json", "--no-lock", "--host", self.config["host"], "--tag", app,
                          stdout=subprocess.PIPE).stdout
        return sorted(json.loads(out) or [], key=lambda snapshot: snapshot["time"])

    # ----------------------------------------------------------------- backup
    def images(self, user):
        containers = json.loads(as_user(user, "podman", "ps", "--format", "json", stdout=subprocess.PIPE) or "[]")
        names = [c["Names"][0] for c in containers if not c.get("IsInfra") and "infra" not in c["Names"][0]]
        found = []
        for name in names:
            info = json.loads(as_user(user, "podman", "inspect", name, stdout=subprocess.PIPE))[0]
            found.append({"name": name, "image": info.get("ImageName", ""), "image_digest": info.get("ImageDigest", "")})
        return found

    def back_up(self, app):
        name, user = app["_role_name"], app["service_user"]
        staging = os.path.join(STAGING, name)
        shutil.rmtree(staging, ignore_errors=True)
        os.makedirs(staging)
        paths = [volume_path(user, volume["name"]) for volume in app["volumes"]]
        with open(f"{staging}/meta.json", "w", encoding="utf-8") as file:
            json.dump({**id_ranges(user), "images": self.images(user), "release": self.config.get("release", "")},
                      file, indent=1)

        def save(tag, *options):
            return self.restic("backup", "-q", "--host", self.config["host"], "--tag", tag, "--group-by", "host,tags",
                               *options, staging, *paths, ok=(0, INCOMPLETE))
        prepared = []
        try:
            if not self.snapshots(name):
                # The first backup copies everything and can take hours. Do
                # that while the app runs; the real one is then quick.
                log("  First backup, copying the data while the app is running")
                save(f"prepare-{name}")
                prepared = ["--parent", self.snapshots(f"prepare-{name}")[-1]["id"]]
            # A dump is consistent in itself, the app may run.
            for db in app.get("databases", []):
                with open(f"{staging}/{db['container']}.sql", "w", encoding="utf-8") as file:
                    as_user(user, "podman", "exec", db["container"], "pg_dump", "-U", db["db_user"], db["db_name"],
                            stdout=file)
            stopped = datetime.datetime.now()
            try:
                as_user(user, "systemctl", "--user", "stop", app["service_unit"])
                done = save(name, *prepared)
            finally:
                as_user(user, "systemctl", "--user", "start", app["service_unit"])
            log(f"  Done, stopped for {(datetime.datetime.now() - stopped).seconds} s")
            if done.returncode == INCOMPLETE:
                self.error(f"{name}: some files could not be read: {done.stderr.strip()[-1500:]}")
            self.restic("forget", "-q", "--host", self.config["host"], "--tag", f"prepare-{name}",
                        "--group-by", "host,tags", "--unsafe-allow-remove-all")
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def summarize(self, status):
        """Per app: the backups kept, newest first, and the newest one that succeeded."""
        for name, entry in status["apps"].items():
            try:
                snapshots = self.snapshots(name)
                kept = [{"time": s["time"], "size": s.get("summary", {}).get("total_bytes_processed")}
                        for s in snapshots]
                entry["snapshots"] = len(kept)
                entry["kept"] = kept[::-1]
                if entry.get("ok") and kept:
                    entry["last_success"] = kept[-1]
            except (BackupError, OSError, ValueError) as error:
                self.error(f"{name}: {error}")
        space = shutil.disk_usage(MOUNT)
        status.update(free=space.free, total=space.total)

    def run(self):
        before = load_status().get("apps", {})
        status = {"running": True, "current": "", "started": now(), "finished": None, "errors": [],
                  "apps": {name: {**before.get(name, {}), "ok": None} for name in self.apps}}
        save_status(status)
        try:
            with self.share():
                log("=== Backup started ===")
                os.chmod(LOG, 0o644)  # the dashboard reads it
                if not self.repository_exists():
                    log(f"New repository {self.config['share']}/restic")
                    self.restic("init", "-q")
                self.restic("unlock", "-q")  # locks of runs that were killed
                for name, app in self.apps.items():
                    log(f"--- {name.capitalize()} ---")
                    save_status({**status, "current": name})
                    errors = self.errors
                    try:
                        self.back_up(app)
                    except (BackupError, OSError, KeyError, StopIteration) as error:
                        self.error(f"{name}: {error or type(error).__name__}")
                    status["apps"][name]["ok"] = self.errors == errors
                self.clean_up()
                self.summarize(status)
        except (BackupError, OSError) as error:
            self.error(str(error))
        except SystemExit:
            self.error("the backup was cancelled")
        finally:
            log(f"=== Backup finished ({self.errors} errors) ===")
            save_status({**status, "running": False, "finished": now(), "errors": self.messages[:20]})
            if self.errors:
                self.mail()
        return 1 if self.errors else 0

    def clean_up(self):
        keep = [f"--keep-{period}={count}" for period, count in self.config["keep"].items()]
        today = datetime.date.today()
        weekly = today.isoweekday() == 7
        try:
            self.restic("forget", "-q", "--host", self.config["host"], "--group-by", "host,tags", *keep,
                        *(["--prune"] if weekly else []))
            if weekly:
                part = today.isocalendar().week % CHECK_PARTS + 1
                log(f"Weekly check, reading part {part} of {CHECK_PARTS}")
                self.restic("check", "-q", f"--read-data-subset={part}/{CHECK_PARTS}")
        except BackupError as error:
            self.error(str(error))

    def mail(self):
        smtp = self.config.get("smtp")
        if not smtp:
            return
        message = EmailMessage()
        message["Subject"] = f"[home-server backup] FAILED on {socket.gethostname()}"
        message["From"], message["To"] = smtp["from"], smtp["to"]
        with open(LOG, encoding="utf-8") as file:
            message.set_content(file.read()[-8000:])
        try:
            with smtplib.SMTP(smtp["host"], int(smtp["port"]), timeout=60) as server:
                server.starttls(context=ssl.create_default_context())
                server.login(smtp["username"], smtp["password"])
                server.send_message(message)
            log(f"Failure mail sent to {smtp['to']}")
        except (OSError, smtplib.SMTPException) as error:
            log(f"ERROR: failure mail not sent: {error}")

    # ---------------------------------------------------------------- restore
    def meta(self, snapshot, app):
        return json.loads(self.restic("dump", "--no-lock", snapshot, f"{STAGING}/{app}/meta.json",
                                      stdout=subprocess.PIPE).stdout)

    def newest(self, app, date, release):
        """The newest fitting snapshot and its meta data. Data of another major
        release is left out: an app cannot go back to an older version, and
        the way forward is an upgrade."""
        other = None
        for snapshot in reversed([s for s in self.snapshots(app) if not date or s["time"][:10] <= date]):
            meta = self.meta(snapshot["id"], app)
            if not major(release) or not major(meta.get("release")) or major(meta["release"]) == major(release):
                return snapshot, meta, other
            other = other or meta["release"]
        return None, None, other

    def find(self, apps, date, release=None):
        if not self.repository_exists():
            raise BackupError(f"there are no backups in {self.config['share']}/restic")
        found, missing, others = {}, [], set()
        for app in apps:
            snapshot, meta, other = self.newest(app, date, release)
            if other:
                others.add(other)
            if snapshot:
                found[app] = {"id": snapshot["id"], "time": snapshot["time"][:19], "images": meta["images"],
                              "release": meta.get("release", "")}
            else:
                missing.append(app)
        if missing:
            hint = f". There are backups of {', '.join(sorted(others))}: apply that release first" if others else ""
            raise BackupError(f"no backup{f' up to {date}' if date else ''} of: {', '.join(missing)}{hint}")
        return found

    def keep(self, release):
        """Mark the newest snapshots. `forget` treats every set of tags on its
        own, so a marked snapshot is the only one of its kind and stays. The
        mark of the upgrade before is removed."""
        mark = f"before-{release}"
        for app in self.apps:
            snapshots = self.snapshots(app)
            if not snapshots:
                raise BackupError(f"no backup of {app}")
            for snapshot in snapshots:
                old = [tag for tag in snapshot.get("tags", []) if tag.startswith("before-")]
                if old and snapshot is not snapshots[-1]:
                    self.restic("tag", "-q", *(f"--remove={tag}" for tag in old), snapshot["id"])
            if mark not in snapshots[-1].get("tags", []):
                self.restic("tag", "-q", f"--add={mark}", snapshots[-1]["id"])
        print(f"The backups made before {release} are kept.")

    def restore(self, snapshot, name, volume, target, media=False):
        app = self.apps[name]
        info = json.loads(self.restic("snapshots", "--json", "--no-lock", snapshot, stdout=subprocess.PIPE).stdout)[0]
        old, new = self.meta(snapshot, name), id_ranges(app["service_user"])
        volumes = [volume] if volume else [v["name"] for v in app["volumes"] if media or not v.get("restore_opt_in")]
        for vol in volumes:
            source = next((p for p in info["paths"] if p.endswith(f"/volumes/{vol}/_data")), None)
            if not source:
                raise BackupError(f"the volume {vol} is not in this backup")
            path = target or volume_path(app["service_user"], vol)
            # The SELinux label belongs to the container on this host.
            self.restic("restore", "-q", f"{snapshot}:{source}", "--target", path, "--delete",
                        "--exclude-xattr", "security.selinux", stdout=subprocess.DEVNULL)
            change_owners(path, old, new)
            print(f"{vol}: restored from {info['time'][:19]}")


def change_owners(top, old, new):
    """A user can have another ID range on this host than on the one of the
    backup, because useradd assigns the ranges in the order of creation."""
    maps = {}
    for one, sub in (("uid", "subuid"), ("gid", "subgid")):
        (start, count), (new_start, new_count) = old[sub], new[sub]
        if start != new_start and start < new_start + new_count and new_start < start + count:
            raise BackupError(f"the {sub} range {start} of the backup overlaps with {new_start} of this host")

        def convert(value, one=one, start=start, count=count, new_start=new_start):
            if value == old[one]:
                return new[one]
            return value - start + new_start if start <= value < start + count else value
        maps[one] = convert
    if all(old[key] == new[key] for key in ("uid", "gid", "subuid", "subgid")):
        return

    def change(path):
        info = os.lstat(path)
        owner = maps["uid"](info.st_uid), maps["gid"](info.st_gid)
        if owner != (info.st_uid, info.st_gid):
            os.lchown(path, *owner)
            if not os.path.islink(path):
                os.chmod(path, info.st_mode & 0o7777)  # chown clears setuid and setgid
    change(top)
    for folder, folders, files in os.walk(top):
        for entry in folders + files:
            change(os.path.join(folder, entry))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")
    commands.add_parser("run")
    commands.add_parser("check")
    sub = commands.add_parser("find")
    sub.add_argument("--date", type=lambda text: datetime.date.fromisoformat(text).isoformat())
    sub.add_argument("--release")
    sub.add_argument("apps", nargs="+")
    sub = commands.add_parser("keep")
    sub.add_argument("release")
    sub = commands.add_parser("restore")
    sub.add_argument("snapshot")
    sub.add_argument("app")
    sub.add_argument("--volume")
    sub.add_argument("--with-media", action="store_true",
                     help="also the volumes marked restore_opt_in")
    sub.add_argument("--to")
    sub = commands.add_parser("dump-db")
    sub.add_argument("snapshot")
    sub.add_argument("container")
    commands.add_parser("restic", add_help=False)
    args, rest = parser.parse_known_args()
    if rest and args.command != "restic":
        parser.error(f"unknown arguments: {' '.join(rest)}")
    if os.geteuid() != 0:
        sys.exit("ERROR: run it with sudo")
    if getattr(args, "to", None) and not args.volume:
        parser.error("--to needs --volume")

    os.umask(0o077)
    # So that a stopped app is started again when the run is cancelled.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit("cancelled"))
    with open(CONFIG, encoding="utf-8") as file:
        backup = Backup(json.load(file))
    if args.command == "run":
        return backup.run()
    try:
        with backup.share():
            if args.command == "check":
                print("backups found" if backup.repository_exists() else "no backups yet")
            elif args.command == "find":
                print(json.dumps(backup.find(args.apps, args.date, args.release)))
            elif args.command == "keep":
                backup.keep(args.release)
            elif args.command == "restore":
                backup.restore(args.snapshot, args.app, args.volume, args.to, args.with_media)
            elif args.command == "dump-db":
                app = next(name for name, a in backup.apps.items()
                           if args.container in [db["container"] for db in a.get("databases", [])])
                backup.restic("dump", "--no-lock", args.snapshot, f"{STAGING}/{app}/{args.container}.sql")
            else:
                return backup.restic(*rest, ok=range(256), stderr=None).returncode
    except (BackupError, OSError) as error:
        sys.exit(f"ERROR: {error}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
