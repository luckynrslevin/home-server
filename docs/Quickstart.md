# Quickstart

This guide takes you from an empty mini PC to a running home server: photos,
documents, ad blocking and single sign-on, on your own domain, with
valid certificates and a backup every night. It assumes that you have never
done this before. Follow the steps in order.

| | Step | Your time | Waiting |
|---|---|---|---|
| 1 | [Check what you need](#1-check-what-you-need) | 5 min | |
| 2 | [Choose the server's address](#2-choose-the-servers-address) | 5 min | |
| 3 | [Get a domain and a token](#3-get-a-domain-and-a-token) | 15 min | |
| 4 | [Get a mail password](#4-get-a-mail-password) | 5 min | |
| 5 | [Prepare the storage for the backup](#5-prepare-the-storage-for-the-backup) (optional) | 15 min | |
| 6 | [Prepare your computer](#6-prepare-your-computer) | 5 min | download, 2 GB |
| 7 | [Describe your server](#7-describe-your-server) | 10 min | |
| 8 | [Write the USB stick](#8-write-the-usb-stick) | 2 min | about 10 min |
| 9 | [Install the server](#9-install-the-server) | 5 min | about 30 min |
| 10 | [Sign in](#10-sign-in) | 5 min | |
| 11 | [Turn on ad blocking for the whole network](#11-turn-on-ad-blocking-for-the-whole-network) | 5 min | |
| 12 | [Make the first backup](#12-make-the-first-backup) | 2 min | |
| 13 | [Connect your phones](#13-connect-your-phones) | 5 min each | |

Is AlmaLinux installed already, or do you rent a server? Then do steps 1 to 7
here and go on with [Install on an existing system](Install-Existing-System.md).

## 1. Check what you need

**The server**

- A PC of its own: mini PC, thin client or old laptop with an Intel or AMD
  processor (64 bit) that starts through UEFI. **Its disk will be erased.**
- 8 GB of memory recommended, 4 GB at least.
- A disk with room for your photos and documents, better 500 GB than 100 GB.
- A network cable to your router. The installation does not set up Wi-Fi.
- A monitor and a keyboard, only for the installation.

**Besides that**

- A computer with Linux (Ubuntu, Mint, Debian, ...) to prepare the stick. On
  Windows or a Mac, start it from an Ubuntu USB stick ("Try Ubuntu") or use a
  virtual machine that can reach a USB stick.
- An empty USB stick with 4 GB or more. **It will be erased.**
- A password manager. It will keep the file that describes your server, and the
  password of that file.
- Access to the settings of your router.
- Recommended: storage in your network for the backup, for example a NAS or
  another Linux computer with a large disk. Without it there is no backup.

## 2. Choose the server's address

The server needs an address in your home network that never changes.

1. Open the page of your router and find the network settings (DHCP). Note the
   address of the router, for example `192.168.1.1`, and the range it gives to
   devices, for example `192.168.1.100` to `192.168.1.200`.
2. Choose a free address **outside** that range, for example `192.168.1.10`.

Write it down; the next steps call it the **server address**.

## 3. Get a domain and a token

Your server gets a name such as `home.example.com`, and each app a name below
it, such as `photos.home.example.com`. With a real domain, every phone and
every browser accepts the certificates without any setup. Nothing is opened to
the internet: the names lead to the address in your home network.

1. Choose a provider from the list in [DNS provider](DNS-Provider.md) and
   register a domain there, or use one you have. Duck DNS is free.
2. Create two entries of type **A**, both with the server address:

   | Name | Value |
   |---|---|
   | `home` | `192.168.1.10` |
   | `*.home` | `192.168.1.10` |

   Some providers show the names in full, as `home.example.com`. With Duck DNS,
   enter the server address for your name; names below it follow by themselves.
3. Create an **API token**. The server uses it to prove to Let's Encrypt that
   the domain is yours. [Where to find it](DNS-Provider.md#3-create-the-api-token)
4. Save the domain and the token in your password manager.
5. Many routers block names that lead into the home network ("DNS rebind
   protection"). Allow your domain there;
   [this is where](DNS-Provider.md#rebind-protection-of-the-router).

## 4. Get a mail password

The server writes to you when a backup or an upgrade fails. It sends through
your normal mail provider. Create an **app password** there, a second password
only for the server, and save it in your password manager.

[Mail providers, servers and where to find the app password](SMTP-Setup.md)

## 5. Prepare the storage for the backup

Skip this step if you have no such storage. You can add the backup later.

Any device that offers a folder through NFS will do. You need a
shared folder named `backup-` plus the name of the server, for example
`backup-homeserver`, which the server address may write to.
[What to set, with an example](Backup-Storage.md)

Note the address of the storage and the path above the folder, for example
`/srv/storage`. The storage needs a fixed address as well.

## 6. Prepare your computer

Open a terminal on the Linux computer:

```bash
sudo apt install git xorriso isomd5sum mtools python3-yaml openssl ansible-core
git clone https://github.com/luckynrslevin/home-server.git
cd home-server/scripts/alma10-iso
```

You sign in to the server with an SSH key. See whether you have one:

```bash
ls ~/.ssh/id_ed25519.pub
```

"No such file"? Then create one and press Enter at each question:

```bash
ssh-keygen -t ed25519
```

Now download **AlmaLinux 10, Minimal ISO** from
<https://almalinux.org/get-almalinux/>. Take the build for **x86_64_v2**: it
runs on every PC this guide is meant for, also on small ones that the normal
build refuses. The file is called
`AlmaLinux-10.x-x86_64_v2-minimal.iso`.

## 7. Describe your server

One file describes the whole server: address, apps, accounts and all passwords.
A script asks for everything and writes it:

```bash
./homeserver-config.sh ~/homeserver.yml
```

Enter takes the answer in brackets. These questions need your attention:

| Question | Your answer |
|---|---|
| Hostname | `homeserver`, or another name. It is part of the backup folder (step 5). |
| Only install if the DMI model name contains | Enter. |
| Target disk | `auto` takes the first internal disk. **It is erased.** |
| Admin user, console password | Your login on the server itself. Not `root`. |
| SSH public key | Your key from step 6 is offered. |
| Network | `static`, then the server address, `255.255.255.0`, and the router's address for gateway and DNS server. |
| Release | Enter. |
| Deploy technitium? | `y`: DNS server with ad blocking. |
| Deploy backup? | **`y` if you did step 5. Enter means no.** |
| Deploy authelia? | **`y`: one login for most apps. Enter means no.** |
| Deploy immich? paperless-ngx? | `y`: photos; documents. |
| Deploy syncthing? shairportsync? jellyfin? | `y` if you want them: files in sync between devices; AirPlay speaker; music and films. |
| Add a NAS folder? | Asked with jellyfin: films or music that stay on your NAS, mounted read-only. Enter for none. |
| DNS provider, domain, API token | From step 3. The token stays invisible while you paste it. |
| Let's Encrypt STAGING? | Enter (no). |
| Skip Caddy's own DNS propagation check? | Enter. |
| LAN subnet, router | Usually found by itself, for example `192.168.1.0/24` and `192.168.1.1`. |
| Add a device? | Links on the dashboard to your router or NAS, if you like. |
| SMTP ... | From step 4. |
| Single sign-on accounts | A password for `admin`, who looks after the server. Then **add an account for yourself** and for each person, for everyday use. Enter generates a password. |
| NAS hostname, IP address, path | From step 5; "NAS" stands for any storage. The host name is a short name of your choice. |

The script writes two files: `~/homeserver.yml`, which is **encrypted**, and
`~/homeserver.yml.key` with its password.

> [!IMPORTANT]
> **Save BOTH files in your password manager now**, as attachments! With them you
> can install the server again at any time. Without them, nobody can read the
> backups.

To read the file later:
`ansible-vault view --vault-password-file ~/homeserver.yml.key ~/homeserver.yml`

A wrong answer is no problem: run the script again, it offers your answers.
[What the finished file looks like](config.example.yml)

## 8. Write the USB stick

Plug in the stick and find its name:

```bash
lsblk -o NAME,SIZE,TRAN,MODEL
```

It is the line with `usb`, for example `sdb`. Take the whole stick (`sdb`), not
a part of it (`sdb1`). Then, with your file name and your stick:

```bash
./build-iso.sh ~/homeserver.yml ~/Downloads/AlmaLinux-10.1-x86_64_v2-minimal.iso -w /dev/sdb
```

The script asks you to type the name of the stick once more, because everything
on it is erased.

> [!CAUTION]
> **The stick now holds ALL your passwords, together with the key that opens
> them!** Anybody who has it can read them! Do not lend it, do not leave it lying around, and use it for the
> installation right away!
>
> At the end of the installation the installer removes them from the stick. **If
> it says it could not, or if you do not install after all, overwrite the stick!**
> In the same folder on your computer: `./build-iso.sh --wipe /dev/sdb`

## 9. Install the server

1. Connect the server to the router, the monitor and the keyboard. Plug in the
   stick.
2. Turn it on and open the boot menu. The key depends on the maker, often F12,
   F11, F10 or Esc. Choose the USB stick.
3. Wait. The installation starts by itself after 5 seconds and asks nothing.
   **At the end the server turns itself off**, after about 10 minutes.
4. Remove the stick and turn the server on again. It now downloads and sets up
   all apps, which takes about 20 minutes.

You no longer need the monitor. To watch, sign in from your computer, with your
admin user and the server address:

```bash
ssh admin@192.168.1.10
journalctl -fu homeserver-firstboot
```

The server is ready when it says `first boot finished`. Leave the display with
Ctrl+C.

**It stopped with `ERROR`?** The lines above it name the reason. See
[If something does not work](#if-something-does-not-work).

## 10. Sign in

1. Open `https://home.example.com` (your domain) in the browser. The sign-in
   page appears, without a warning about the certificate.
2. Sign in as `admin`, with the password from step 7. Did you have it
   generated? It is in `homeserver.yml` under `sso_users`.
3. You see the dashboard with a card for each app. All of them should say
   *Running*.

Open an app from its card; you are signed in already. In everyday life, use
your own account instead of `admin`.

## 11. Turn on ad blocking for the whole network

Until now only the server itself is set up. To have every device at home use
it, open your router's network settings (DHCP) again and enter the **server
address as the DNS server** that the router gives to its devices. Devices use
it once they have reconnected.

- Fritz!Box: Heimnetz → Netzwerk → Netzwerkeinstellungen → IPv4-Einstellungen
  → Lokaler DNS-Server
- OpenWrt: Network → Interfaces → LAN → DHCP Server → Advanced Settings →
  DHCP-Options: `6,192.168.1.10`

While the server is off, names on the internet do not work in your network. If
you can enter a second DNS server, the router's address keeps the internet
going, but some devices will then see ads from time to time.

## 12. Make the first backup

With the storage from step 5, the server makes a backup every night at 2. Start the first one now
to see that it works:

```bash
ssh admin@192.168.1.10
~/home-server/homeserver.sh backup
```

With single sign-on you can also click *Back up now* on the dashboard. The
section *Backup* there shows whether it succeeded and what is stored.

## 13. Connect your phones

- **Photos:** install *Immich*, enter `https://photos.home.example.com` as the
  server and sign in with your own account. Turn on the backup in the app.
- **Documents:** open `https://paperless.home.example.com` and drop a PDF on the
  page. It is read and can be searched soon after.
- **Documents on the iPhone:** install
  [Swift Paperless](https://apps.apple.com/app/swift-paperless/id6448698521), an
  app of the community. It signs in with a token of your account, once:
  1. On the iPhone, open `https://paperless.home.example.com` and sign in.
  2. Open **My Profile** behind your name at the top right.
  3. At **API token**, create one with the round arrow if there is none, and
     copy it.
  4. In the app, enter the same address as the server, choose to sign in with a
     **token** and paste it.

  Whoever has the token reaches your documents without your password. If you
  lose the phone, create a new one at the same place; the old one stops working.

Both work in your home network and are not reachable from the internet; that is
intended. To use them on the road, connect to your home network through a VPN.
Many routers have one built in. It is not part of this project.

**You are done.** Welcome to owning your data.

## From now on

The server looks after itself: security updates, new versions of the apps and
minor releases of this project install themselves at night. A mail arrives when
something fails. The dashboard tells you about a major release, and an
administrator installs it with a button ([Releases](Releases.md)).

| I want to ... | |
|---|---|
| add a person | form *Add a user* at the end of the dashboard ([accounts](SSO-Bootstrap.md)) |
| add an app or change a password | run `homeserver-config.sh ~/homeserver.yml` again, save the file in the password manager, copy it to the server (`scp ~/homeserver.yml admin@192.168.1.10:`) and run there `~/home-server/homeserver.sh apply ~/homeserver.yml && rm ~/homeserver.yml`. The server has the password already |
| remove an app | `~/home-server/homeserver.sh remove <app>`; its data stays unless you add `--purge` |
| get data back | [Restore](../roles/platform/backup/README.md#restore) |
| install everything again, e.g. after a broken disk | steps 8 and 9 with the same two files, then `~/home-server/homeserver.sh restore --with-media` **before** the next night |
| see all commands | `~/home-server/homeserver.sh --help` |

> [!NOTE]
> `remove`, upgrades and new users on the dashboard change the file **on the
> server** (`~/.config/homeserver/config.yml`). Copy it to your password manager
> afterwards: `scp admin@192.168.1.10:.config/homeserver/config.yml ~/homeserver.yml`.
> Its password stays the same.

## If something does not work

After an error in step 9, correct the cause and start the setup again. It goes
on where that is possible and may be repeated as often as you like:

```bash
sudo systemctl restart homeserver-firstboot
journalctl -fu homeserver-firstboot
```

A wrong value, for example a token with a typing error, can be corrected on the
server with `~/home-server/homeserver.sh edit`. Copy the file to your password
manager afterwards (see above).

| What you see | What to do |
|---|---|
| The server does not start from the stick | Choose the stick in the boot menu again, in its UEFI form. Boot from USB may be turned off in the BIOS. |
| The installer does not start on an old PC | Did you take the ISO with `x86_64_v2` in its name? |
| `ssh` finds no server | Is the network cable plugged in? Does the server address belong to your network, and does no other device use it? |
| `GitHub not reachable` | The server has no internet: check the router's address (gateway, DNS server). |
| `DNS records still missing` | The two entries of step 3 are missing or have another address. New entries can take some minutes. |
| The browser does not find the page, but the installation finished | DNS rebind protection of the router: allow your domain ([where](DNS-Provider.md#rebind-protection-of-the-router)). |
| Warning about the certificate | Wait a few minutes and load the page again. If it stays: is the token right, and did you answer *no* to STAGING? |
| No mail arrives | [SMTP-Setup](SMTP-Setup.md#verification) |

Each app has a page of its own with settings and hints, see the
[list of services](../README.md#services). If you are stuck, open an
[issue](https://github.com/luckynrslevin/home-server/issues). Do not post your
config file or passwords there.
