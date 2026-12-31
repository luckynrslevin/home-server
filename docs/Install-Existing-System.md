# Install on an existing system

The [Quickstart](Quickstart.md) installs AlmaLinux and the home server from one
USB stick. Use this page instead when the operating system is there already: on
a rented server, in a virtual machine, or because you installed it by hand.

Do steps 1 to 7 of the Quickstart first. In step 7, the questions about disk,
keyboard and network do not matter here; answer them with Enter.

## What the system needs

- **AlmaLinux 10**, minimal installation. The end-to-end test runs on it.
  AlmaLinux 9.4 or newer, its relatives (Rocky, CentOS Stream, RHEL) and Fedora
  should work as well, but are not tested regularly.
- A user of its own, not `root`, that may use `sudo` **without a password**, and
  your SSH key.
- An address that does not change, directly in your home network. Give a
  virtual machine **bridged networking**: AirPlay and DNS do not work behind
  NAT.

[`scripts/bootstrap-host.sh`](Bootstrap.md) sets up the user, `sudo` and SSH. By
hand, it is this on the server:

```bash
echo "$USER ALL=(ALL) NOPASSWD:ALL" | sudo tee /etc/sudoers.d/90-$USER
sudo chmod 0440 /etc/sudoers.d/90-$USER
sudo -n true && echo OK
```

and this on your computer: `ssh-copy-id <user>@<server>`.

## Install

On your computer:

```bash
scp ~/homeserver.yml ~/homeserver.yml.key <user>@<server>:
ssh <user>@<server>
```

On the server:

```bash
curl -fsSL https://raw.githubusercontent.com/luckynrslevin/home-server/main/homeserver.sh -o /tmp/homeserver.sh
bash /tmp/homeserver.sh apply ~/homeserver.yml && rm ~/homeserver.yml ~/homeserver.yml.key
```

This asks nothing and takes about 20 minutes. If it stops, correct the cause and
start it again. Then go on with [step 10 of the Quickstart](Quickstart.md#10-sign-in).

The server keeps the file, still encrypted, and its password in
`~/.config/homeserver/`.

## On a rented server

- Leave out what needs your home: AirPlay (`shairportsync`), the backup to a NAS
  in your network, and `technitium`. **Never offer DNS to the internet.**
- This project is made for a home network. Do not open the web ports to the
  internet: connect to the server through a VPN of your own, let the A records
  point to its address in that VPN, and allow only the VPN and SSH in the firewall
  of the provider.
- 4 GB of memory and 2 processors are the minimum for Immich and Paperless.

## Remove it again

`~/home-server/homeserver.sh uninstall` removes the containers, their users with
**all their data**, and the checkout. System packages and your own user stay.
