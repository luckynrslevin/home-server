# Testing

| Test | Where it runs | What it covers |
|---|---|---|
| `python3 scripts/test_service_defaults.py` | anywhere with Ansible | users, routes and OIDC clients of all roles; the example config is complete |
| `python3 scripts/test_accounts.py` | anywhere with Ansible | rules for accounts, the form *Add a user* and its worker |
| `python3 scripts/test_check_images.py` | anywhere | the daily check for newer container images, without network |
| `python3 scripts/test_releases.py` | anywhere | finding and installing new releases, the button on the dashboard, choice of the backup |
| `scripts/check-role-boundaries.sh`, `ansible-lint`, `bash -n homeserver.sh` | anywhere | role boundaries, style, syntax |
| `ansible-playbook playbooks/site.yml --tags verify` | installed host | every service answers and works; changes nothing |
| [`scripts/proxmox-test/run.sh`](../scripts/proxmox-test/README.md) | workstation + Proxmox | unattended install of a fresh VM, second apply, all checks, web UIs from outside |
| `scripts/proxmox-test/restore-test.sh` | that VM | backup, loss of the data, restore |
| `scripts/proxmox-test/upgrade-test.sh` | that VM, with data | made-up releases: at night, failing, cut off, by the dashboard's button, and back |

GitHub runs the tests that need no server for every pull request, and builds the
website from these files (`website/build.py`), which finds dead links.

The `verify` tasks (`roles/*/*/tasks/verify.yml`) also run at the end of every
deploy and stop it when a service does not work. A new role should bring one;
the Proxmox test fails for services without.
