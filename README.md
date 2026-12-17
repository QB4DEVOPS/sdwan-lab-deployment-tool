---
title: Catalyst SD-WAN Lab Deployment Tool
description: Deploy Catalyst SD-WAN labs in Cisco Modeling Labs from the command line.
---

[![Tests](https://github.com/cisco-open/sdwan-lab-deployment-tool/actions/workflows/test.yml/badge.svg)](https://github.com/cisco-open/sdwan-lab-deployment-tool/actions/workflows/test.yml)
![Python Support](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-informational "Python Support: 3.11, 3.12, 3.13, 3.14")

# Catalyst SD-WAN Lab Deployment Tool for Cisco Modeling Labs

This tool automates [Cisco Catalyst SD-WAN](https://www.cisco.com/site/us/en/solutions/networking/sdwan/index.html) lab deployment inside [Cisco Modeling Labs (CML)](https://www.cisco.com/c/en/us/products/cloud-systems-management/modeling-labs/index.html).

It deploys a complete SD-WAN control plane (Manager, Validator, Controller) and lets you add SD-WAN and SD-Routing edges on demand — all fully automated.

## Requirements

- Python 3.11 or newer
- CML 2.9 or newer
- Cisco Catalyst SD-WAN Manager 20.15 or newer

## Installing

The recommended way to install is via [uv](https://docs.astral.sh/uv/):

```sh
uv tool install catalyst-sdwan-lab
```

Or using pip in a virtual environment:

```sh
python3 -m venv venv
source venv/bin/activate
pip install catalyst-sdwan-lab
```

Verify the installation:

```sh
csdwan --version
```

Both `sdwan-lab` and `csdwan` are available as CLI entry points.

## Upgrading

If you installed with uv:

```sh
uv tool upgrade catalyst-sdwan-lab
```

This keeps any extras you installed with, such as `[mcp]`.

If you installed with pip, activate the same virtual environment and upgrade:

```sh
source venv/bin/activate
pip install --upgrade catalyst-sdwan-lab
```

If you installed with MCP support, upgrade with `pip install --upgrade "catalyst-sdwan-lab[mcp]"` instead, so the MCP dependencies are upgraded too.

Check the new version, then run `setup` once before running other tasks:

```sh
csdwan --version
csdwan setup
```

See [CHANGELOG.md](CHANGELOG.md) for what changed between versions.

## Usage

```
csdwan [OPTIONS] COMMAND [ARGS]...
```

### Global Options

| Option | Env var | Description |
|---|---|---|
| `--cml, -c` | `CML_IP` | CML hostname or IP |
| `--user, -u` | `CML_USER` | CML username |
| `--password, -p` | `CML_PASSWORD` | CML password |
| `--env-file` | `CSDWAN_ENV_FILE` | Opt-in path to a `lab.env` or `.env` file. No file is read unless this flag or `CSDWAN_ENV_FILE` is set. Existing environment variables win. Place the flag before the command. Leave `LAB_NAME` and `PAT_PORT` off a shared file. Pass `--lab` and `--pat-port` on each command. Two deploys need different names and ports. Those flags win over the file |
| `--verbose, -v` | | Show INFO-level output |
| `--debug` | | Show DEBUG-level output including HTTP requests |
| `--version` | | Show version and exit |

### Environment Variables

All credentials and lab settings can be provided via environment variables. `csdwan` reads those variables directly.

`--env-file` is an opt-in path to a `lab.env` or `.env` file. No file is read unless this flag or `CSDWAN_ENV_FILE` is set. Existing environment variables win. Place the flag before the command. Both file names are gitignored. Values are not printed. If the path you point at does not exist, `csdwan` exits.

Leave `LAB_NAME` and `PAT_PORT` off a shared file. Pass `--lab` and `--pat-port` on each command. Two deploys need different names and ports. Those flags win over the file. One CML host cannot publish the same external port twice.

```sh
csdwan --env-file /secure/sdwan.env deploy 20.15.1 --lab lab-a --pat-port 4000
csdwan --env-file /secure/sdwan.env deploy 20.15.1 --lab lab-b --pat-port 4100
```

```sh
# /secure/sdwan.env
export CML_IP='cml.example.com'
export CML_USER='admin'
export CML_PASSWORD='your-password'
export MANAGER_USER='sdwan'
export MANAGER_PASSWORD='your-manager-password'
```

`csdwan-mcp` follows the same rule. It reads `CSDWAN_ENV_FILE` and does not take `--env-file`.

Available environment variables:

| Variable | Used by |
|---|---|
| `CML_IP` | All commands |
| `CML_USER` | All commands |
| `CML_PASSWORD` | All commands |
| `LAB_NAME` | `deploy`, `add`, `backup`, `restore`, `delete`. Pass `--lab` per command. Leave it out of a shared env file |
| `MANAGER_IP` | `deploy`, `restore` (direct mode) |
| `MANAGER_PORT` | `deploy`, `restore` (PATty mode; same starting port as `PAT_PORT`) |
| `PAT_PORT` | `deploy`, `restore` (PATty mode). Pass `--pat-port` per command. Two deploys on one CML host need different ports |
| `MANAGER_MASK` | `deploy`, `restore` (direct mode) |
| `MANAGER_GATEWAY` | `deploy`, `restore` (direct mode) |
| `MANAGER_USER` | `deploy`, `add`, `backup`, `restore` |
| `MANAGER_PASSWORD` | `deploy`, `add`, `backup`, `restore` |
| `PROXY_IP` | `deploy`, `restore` |
| `PROXY_PORT` | `deploy`, `restore` |
| `NO_PROXY` | `deploy`, `restore` |
| `CSDWAN_ENV_FILE` | All commands, including `csdwan-mcp`. Opt-in path to an env file. Unset means no file is read |

---

## Commands

### `setup`

Prepares CML for SD-WAN lab deployment. Creates the required node definitions. Run once after install and after tool upgrades.

```sh
csdwan setup
```

---

### `images`

Manages SD-WAN software images in CML.

#### `images list`

Lists installed SD-WAN software versions per node type.

```sh
csdwan images list
```

#### `images upload`

Uploads `.qcow2` image files from a directory to CML and creates image definitions.

```sh
csdwan images upload              # searches current directory
csdwan images upload --dir /path/to/images
```

#### `images delete`

Deletes image definitions and files for the specified version(s).

```sh
csdwan images delete 20.12.1
csdwan images delete 20.12.1 20.9.4 --dry-run
```

---

### `deploy`

Deploys a complete Catalyst SD-WAN lab in CML. This task:

1. Creates the CML topology with INET and MPLS underlay networks, Manager, Validator, Controller, and a Gateway router.
2. Waits for all nodes to boot and configures the SD-WAN control plane (certificates, onboarding, etc.).
3. Imports basic feature templates and configuration groups so you can immediately start adding edges.

```
csdwan deploy [OPTIONS] <version>
```

**Positional arguments:**

| Argument | Description |
|---|---|
| `version` | SD-WAN software version, e.g. `20.15.1` |

**Options:**

| Option | Env var | Description |
|---|---|---|
| `--manager-ip` | `MANAGER_IP` | Manager IP address (direct mode) |
| `--manager-mask` | `MANAGER_MASK` | Subnet mask, e.g. `/24` (direct mode) |
| `--manager-gateway` | `MANAGER_GATEWAY` | Default gateway (direct mode) |
| `--pat-port` | `PAT_PORT` | Starting PATty port, 2000-7988. Publishes Manager HTTPS on this port. External connects directly to the Manager. Pass it on each command. Two deploys on one CML host need different ports |
| `--share-nat` | | Requires `--pat-port`. Connects Manager, Validator, Controller, and Jump eth0 to NAT through a Mgmt switch and publishes their ports. Jump eth1 is 172.16.1.250 on INET. Off unless set |
| `--manager-port` | `MANAGER_PORT` | Same starting port as `--pat-port` |
| `--manager-user` | `MANAGER_USER` | Manager username (default: `admin`) |
| `--manager-pass` | `MANAGER_PASSWORD` | Manager password |
| `--lab` | `LAB_NAME` | CML lab name. Pass it on each command. Leave `LAB_NAME` out of a shared env file so two deploys can use different names |
| `--ip-type` | | Overlay IP type: `v4` (default), `v6`, or `dual` |
| `--bridge` | | Custom CML bridge for Manager (default: System Bridge) |
| `--dns` | | DNS server for lab nodes |
| `--retry` | | Resume Manager onboarding without recreating the lab |
| `--print-lab-url` | | Print the CML lab page when the lab is created and again when deploy finishes. Off unless this flag is set |
| `--open-lab` | | Open the CML lab page when the lab is created, and open the Manager website when Manager login succeeds. Both URLs are printed. Off unless this flag is set |
| `--staging` | | Start the lab with CML node staging. Requires CML 2.10 or later. One start command starts every server. Higher priority boots first: underlay and Gateway 400, Manager01 300, extra Managers 250, Validator 200, Controller 100, edges 50. A node that fails to boot aborts the start. Not repeated with `--retry`. Off unless set |
| `--serial-file` | | Custom `.viptela` serial file |
| `--pki` | | Certificate signing mode: `enterprise` (default) or `cisco` (requires 20.18.2+) |
| `--proxy-ip` | `PROXY_IP` | HTTP proxy hostname or IP for Manager's outbound connections |
| `--proxy-port` | `PROXY_PORT` | HTTP proxy port (default: `80`) |
| `--no-proxy` | `NO_PROXY` | Additional no-proxy entries; RFC1918 ranges are always excluded |
| `--manager-cpus` | `MANAGER_CPUS` | Override CPU count for the Manager node |
| `--manager-ram` | `MANAGER_RAM` | Override RAM in MB for the Manager node |
| `--controller-cpus` | `CONTROLLER_CPUS` | Override CPU count for the Controller node |
| `--controller-ram` | `CONTROLLER_RAM` | Override RAM in MB for the Controller node |
| `--validator-cpus` | `VALIDATOR_CPUS` | Override CPU count for the Validator node |
| `--validator-ram` | `VALIDATOR_RAM` | Override RAM in MB for the Validator node |

**Manager connectivity modes:**

*Direct mode* — Manager is reachable on its own IP address (requires `--manager-ip`, `--manager-mask`, `--manager-gateway`):

```sh
csdwan deploy 20.15.1 \
  --manager-ip 10.0.0.10 --manager-mask /24 --manager-gateway 10.0.0.254 \
  --lab my-lab
```

*PATty mode* — External NAT connects directly to the Manager (requires `--pat-port`). That port is the Manager website. Validator, Controller, and Jump are not published.

```sh
csdwan deploy 20.15.1 --pat-port 2930 --lab my-lab
```

Manager HTTPS is on 2930. `--manager-port` sets the same starting port.

*Shared NAT* — `--share-nat` requires `--pat-port`. Deploy inserts a Mgmt switch between External and the servers, and publishes the rest of the control plane:

| Offset | Port with `--pat-port 2930` | Service |
|---|---|---|
| +0 | 2930 | Manager HTTPS |
| +1 | 2931 | Validator SSH |
| +2 | 2932 | Controller SSH |
| +3 | 2933 | Jump SSH (`cisco`) |
| +4 | 2934 | Jump VNC |
| +5 | 2935 | Manager SSH |

```sh
csdwan deploy 20.15.1 --pat-port 2930 --lab my-lab --share-nat
```

Jump has two cables. `eth0` is on the Mgmt switch. `eth1` is `172.16.1.250` on the INET switch.

**PATty port range:**

CML's PATty service only allows external ports 2000-7999 ([PATty tool overview](https://developer.cisco.com/docs/modeling-labs/patty-tool-overview/)). The tool applies that range to every PAT port it assigns:

- `--pat-port` (and `--manager-port`) must be from 2000 to 7988, for `deploy` and `restore`, in the CLI and the MCP tools. The ceiling leaves room for a full cluster of 12 ports at the top of the range: 3 Managers (HTTPS and SSH each), 2 Controllers, 2 Validators, and Jump (SSH and VNC). A start of 7988 uses 7988-7999. A plain 6-port `--share-nat` deploy needs only 6 ports, but it is held to the same limit.
- `add` and `restore` give each later Manager, Validator, or Controller the next free port above the highest `pat:` tag. A port past 7999 is refused. `add` checks before it creates any nodes, and counts two ports for each Manager and one for each Validator or Controller. Edges and SD-Routing nodes do not use a PAT.
- The range comes from the Cisco documentation and is built into the tool. A CML host configured with a different range is not detected.
- Two deploys on one CML host need non-overlapping ports. Check the `pat:<external>:<internal>` tags on the nodes in CML to see which ports are taken.

**Lab page:**

`--open-lab` opens the CML lab page in your browser as soon as the lab exists, and prints that page. When the Manager login succeeds, it opens the Manager website and prints that URL too. `--print-lab-url` prints the lab page without opening the browser, once when the lab exists and again when deploy finishes. It does not open the Manager. Without either flag, deploy does neither.

```sh
csdwan deploy 20.15.1 --pat-port 2930 --lab my-lab --open-lab
```

**Resource overrides:**

Each control-plane node keeps its image default unless overridden. Any subset of the six options can be used:

```sh
csdwan deploy 20.15.1 --manager-port 2000 --lab my-lab \
  --manager-cpus 8 --manager-ram 32768 \
  --controller-ram 4096
```

The same values can be set with their environment variables, or in a file you pass with `--env-file`. Overrides only apply when the lab is created, so they are ignored with `--retry`.

---

### `add`

Adds and automatically onboards SD-WAN devices to an existing lab. The command detects the lab's IP type (v4/v6/dual) and uses it automatically.

```
csdwan add [OPTIONS] <count> <device-type> <version>
```

**Positional arguments:**

| Argument | Description |
|---|---|
| `count` | Number of devices to add |
| `device-type` | `manager(s)`, `controller(s)`, `validator(s)`, `edge(s)`, `sdrouting`, `edge-manual` |
| `version` | SD-WAN software version |

**Options:**

| Option | Env var | Description |
|---|---|---|
| `--lab` | `LAB_NAME` | CML lab name. Pass it on each command. Leave `LAB_NAME` out of a shared env file so two deploys can use different names |
| `--manager-user` | `MANAGER_USER` | Manager username (default: `admin`) |
| `--manager-pass` | `MANAGER_PASSWORD` | Manager password |
| `--persona` | | Manager cluster persona: `compute-and-data` (default), `compute`, `data` — only for `manager(s)` |
| `--cpus` | | Override CPU count for each added node |
| `--ram` | | Override RAM in MB for each added node |

**Examples:**

```sh
csdwan add 2 managers 20.15.1
csdwan add 2 managers 20.15.1 --persona data
csdwan add 1 validator 20.15.1
csdwan add 2 controllers 20.15.1
csdwan add 3 edges 20.15.1
csdwan add 2 sdrouting 17.15.1
csdwan add 3 edge-manual 17.18.02 --lab test-man-cut
```

Adding managers deploys additional Manager nodes, sets up the cluster interface, enrolls them into the existing Manager cluster, and signs their certificates. The cluster switch is created automatically in the CML topology.

**PATty ports for added servers:**

On a lab deployed with `--share-nat`, each added Manager, Validator, or Controller is cabled to the Mgmt switch and given the next free PAT. The external port is one higher than the highest `pat:` tag already in the lab. An added Manager takes that port for HTTPS and the next one for SSH, so its website is published. A Validator or Controller takes the next port for SSH. With `--pat-port 3900 --share-nat`, the original nodes use 3900–3905. After those and any later servers, the next Manager might be HTTPS on 3909 and SSH on 3910. The add command prints the ports, for example `HTTPS Manager03 port 3909 SSH Manager03 port 3910`. Edges and SD-Routing nodes are not given a PAT. A lab deployed with only `--pat-port`, or in direct mode, has no Mgmt switch, so `add` leaves the new nodes without a PAT.

### Manual cutover

`edge-manual` is a regular Catalyst 8000v (`cat8000v`). CML stores its day-0 config as `iosxe_config.txt`. That file is the IOS config: hostname, INET and MPLS addresses, a default route, and SSH. It does not call the Manager. The router comes up in autonomous mode. `edge` and `sdrouting` use the SD-WAN node, and CML stores their day-0 config as `ciscosdwan_cloud_init.cfg`.

Cutover is a later step, after the router is passing traffic. The router login is `admin` / `admin`. Jump is `cisco` / `cisco`.

From the CML console, before any Manager work, confirm the autonomous router can reach the gateway and an existing edge:

```text
ping 172.16.1.254
ping 172.16.2.254
ping 172.16.1.1
ping 172.16.2.1 source 172.16.2.{n}
```

`172.16.1.254` and `172.16.2.254` are the gateway. `172.16.1.1` and `172.16.2.1` are Edge01, and the source on the last ping is this router's MPLS address. `!!!!!` (5/5) passes. A first echo lost while ARP resolves, `.!!!!` (4/5), passes too. On EdgeManual04 those four pings passed. The Smart License hostname failure and the insecure-config notices on this autonomous boot are separate from the ping test.

The Manager prepares a free controller-mode C8000V chassis. Ten chassis in the serial file are SD-Routing (`device_mode` `AUTONOMOUS`, device model `vedge-C8000V-SD-ROUTING`). The other twenty are the controller-mode pool (`vedge-C8000V`), shared with normal edges. Skip the SD-Routing rows. Attach the next free controller-mode chassis to `edge_basic`. The deploy page draws three bars, top to bottom.

`edge_basic_system` (system), then `edge_basic_aaa` (aaa) inside that same bar:

1. System IP `10.0.0.{n}`
2. Host Name `EdgeManual{n}`
3. Site Id `{n}`
4. Dual Stack IPv6 Default `False` (`ipv6_strict_control`). Leave it on False.
5. `aaa_password` `admin`

The system bar shows one optional field (`pseudo_commit_timer`). Leave it unset.

`edge_basic_wan` (transport). MPLS is above INET:

6. `vpn0_gi2_mpls_ip` `172.16.2.{n}`
7. `vpn0_gi2_mpls_mask` `255.255.255.0`
8. `vpn0_gi1_inet_ip` `172.16.1.{n}`
9. `vpn0_gi1_inet_mask` `255.255.255.0`

`edge_basic_lan` (service):

10. `vpn1_gi3_lan_ip` `192.168.{n}.1`
11. `vpn1_gi3_lan_mask` `255.255.255.0`
12. `vpn1_gi3_dhcp_network` `192.168.{n}.0`
13. `vpn1_gi3_dhcp_address_exclude` `192.168.{n}.1`
14. `vpn1_gi3_dhcp_default_gateway` `192.168.{n}.1`

Leave devices that are already associated checked. Deploy the group. The push can fail because the router is still autonomous. The values stay saved.

Generate the bootstrap from that chassis: **Configuration > Devices > WAN Edge list**, **Generate Bootstrap Configuration**, **Cloud-Init**, with **Include Default Root Certificate** off. The file is a two-part MIME document. The cloud-config part carries the UUID, the one-time token, `validator.sdwan.local`, and the organization. The cloud-boothook part carries the `edge_basic` config. That is the same shape as the file CML stores for a normal edge as `ciscosdwan_cloud_init.cfg`.

On this virtual C8000v, save that same file as `bootflash:ciscosdwan_cloud_init.cfg` before `controller-mode enable`. Copy it from the PC to Jump with `scp -P <jump-ssh-port>`. Jump SSH is the deploy `--pat-port` plus 3, so this lab is:

```sh
ssh -p 4103 cisco@cml.example.com
scp -O "C8K-27148AFE-7160-69D3-ACC5-F77560530D63.cfg" admin@172.16.1.3:ciscosdwan_cloud_init.cfg
ssh admin@172.16.1.3
```

The Jump password is `cisco`. The router password is `admin`. The `scp -O` command saves the file as `ciscosdwan_cloud_init.cfg` on the router at `172.16.1.{n}`. The router closes a copy that does not use `-O`. From the router shell, confirm both the name and the size with `dir bootflash:ciscosdwan_cloud_init.cfg`. `controller-mode enable` erases the saved config and reloads. Stay on the CML console. At GRUB, boot **C8000V - packages.conf**, not the golden image. The reload reads `bootflash:ciscosdwan_cloud_init.cfg`.

The first controller-mode boot takes about 10 minutes. On EdgeManual02 it was 537 seconds. `Failed to initialize nvram`, a `.sdwaninstallerfs` decrypt failure and reformat, and `ncsshd` returning 255 are normal on that first boot. An early `show sdwan control local-properties` can still show hostname `Router`, system IP `0.0.0.0`, site 0, and certificate status Not-Installed. The ready line is `%SDWAN_BOOTSTRAP-5-SYSTEM_READY: R0/0: vip-confd-startup: All daemons up`. `show logging | include UP` misses it, because the words are `All daemons up`. Use `show logging | include SDWAN_BOOTSTRAP-5-SYSTEM_READY`. After that line, run the checks. Control connections and BFD can take another few minutes.

`bootflash:ciscosdwan.cfg` by itself left this router with a generated chassis, an empty organization, site 0, and system IP `0.0.0.0`. The INET address was erased with the autonomous config. A later reload does not read the bootstrap again. `controller-mode disable`, then `controller-mode enable` with `ciscosdwan_cloud_init.cfg` already on bootflash, is the sequence that onboarded EdgeManual02. License status Unlicensed matches a normal edge in this lab and does not block the control connections.

The onboarded router shows the chassis selected in the Manager, system IP `10.0.0.{n}`, site `{n}`, organization `cml-sdwan-lab-tool`, and certificate status Installed. `show sdwan control connections` shows the Validator and the Controller up on `biz-internet` and `mpls`. The Manager site tile for the Controller is site 100. The edge site is the site in `show sdwan control local-properties`.

INET has 32 ports. The gateway uses one, and Jump uses one when the lab is deployed with `--share-nat`, so 30 routers fit on that switch. This serial file allows 20 manual edges. Those 20 chassis are shared with normal edges. The other 10 are SD-Routing. A CML server has to have the CPU and RAM to boot them. A smaller server cannot run the full set.

The test lab is `test-manual-cutover`. That string is the lab name and the start of the lab description. Deploy it with `--share-nat` so the Jump desktop exists. `test-no-staging` is a different lab.

This cutover was tested on CML `2.10.1+build.21`. The Manager image was `20.18.2.1`. The WAN edge was a virtual C8000v running IOS XE `17.18.2`, image `cat8000v-17-18-02`, booted from `bootflash:packages.conf`. `show version` reported `Router operating mode: Controller-Managed` and `Last reload reason: Enabling controller-mode`. The tool still accepts CML 2.9. Staging is the feature that requires 2.10.

```sh
csdwan deploy 20.18.2.1 --pat-port 4100 --lab test-manual-cutover --share-nat
csdwan add 1 edge-manual 17.18.02 --lab test-manual-cutover
```

Jump is on the Mgmt switch with the Manager and on INET at `172.16.1.250` with the router, so that file can go from the Manager to Jump and then onto the router. The router has no published port.

---

### `backup`

Backs up a running SD-WAN lab to a zip archive (or directory). Captures:

- CML topology with running configs extracted via SSH from all nodes
- SD-WAN Manager configuration (templates, config groups, policies, feature profiles) via Sastre
- Network hierarchy (MRF regions)
- Cluster configuration including node personas

The lab must be running. Configs are extracted live over SSH — shut-down nodes are skipped with a warning.

```
csdwan backup [OPTIONS]
```

| Option | Env var | Description |
|---|---|---|
| `--lab` | `LAB_NAME` | CML lab name. Pass it on each command. Leave `LAB_NAME` out of a shared env file so two deploys can use different names |
| `--manager-user` | `MANAGER_USER` | Manager username (default: `admin`) |
| `--manager-pass` | `MANAGER_PASSWORD` | Manager password |
| `--output, -o` | | Output path (default: `<lab>-<YYYYMMDD>.zip`) |
| `--directory, -d` | | Save as unpacked directory instead of zip |

**Examples:**

```sh
csdwan backup --lab my-lab --manager-pass secret
csdwan backup --lab my-lab --manager-pass secret -o /backups/my-lab.zip
csdwan backup --lab my-lab --manager-pass secret --directory -o /backups/my-lab
```

> **Note:** If the lab was deployed with a custom serial file, restore requires the same serial file to re-authorise edge devices.

---

### `restore`

Restores a Catalyst SD-WAN lab from a backup archive. Recreates the CML lab, boots the control plane, restores Manager configuration via Sastre, then onboards edges using fresh bootstrap configs from Manager.

```
csdwan restore [OPTIONS] <backup>
```

**Positional arguments:**

| Argument | Description |
|---|---|
| `backup` | Path to backup zip file or directory |

**Options:**

| Option | Env var | Description |
|---|---|---|
| `--lab` | `LAB_NAME` | CML lab name. Pass it on each command. Leave `LAB_NAME` out of a shared env file so two deploys can use different names |
| `--manager-ip` | `MANAGER_IP` | Manager IP address (direct mode) |
| `--pat-port` | `PAT_PORT` | Starting PATty port, 2000-7988. Manager HTTPS uses this port. If the backup already has the shared NAT switch, Validator SSH is +1, Controller SSH +2, Jump SSH +3, Jump VNC +4, and Manager SSH +5. Each extra Manager on that switch gets the next free HTTPS port. Pass it on each command. Two deploys on one CML host need different ports |
| `--manager-port` | `MANAGER_PORT` | Same starting port as `--pat-port` |
| `--manager-mask` | `MANAGER_MASK` | Manager subnet mask (direct mode) |
| `--manager-gateway` | `MANAGER_GATEWAY` | Manager default gateway (direct mode) |
| `--manager-user` | `MANAGER_USER` | Manager username (default: `admin`) |
| `--manager-pass` | `MANAGER_PASSWORD` | Manager password |
| `--serial-file` | | Custom `.viptela` serial file (required if backup used one) |
| `--contr-version` | | Override control plane image version |
| `--edge-version` | | Override edge image version |
| `--delete-existing` | | Delete existing lab with the same name before restoring |
| `--retry` | | Resume from Manager boot, skipping lab import |
| `--pki` | | Certificate signing mode: `enterprise` (default) or `cisco` (requires 20.18.2+) |
| `--proxy-ip` | `PROXY_IP` | HTTP proxy hostname or IP for Manager's outbound connections |
| `--proxy-port` | `PROXY_PORT` | HTTP proxy port (default: `80`) |
| `--no-proxy` | `NO_PROXY` | Additional no-proxy entries; RFC1918 ranges are always excluded |

**Examples:**

```sh
csdwan restore my-lab-20240601.zip --manager-port 2000
csdwan restore my-lab-20240601.zip --delete-existing --manager-port 2000
csdwan restore /backups/my-lab --manager-ip 10.0.0.10 --manager-mask /24 --manager-gateway 10.0.0.254
```

---

### `repair`

Puts Manager state back on a lab whose nodes are already there. A wipe, or a later import of the same topology, brings the nodes, cables, addresses, and day-0 config back and drops the Manager disk. Repair replays what that drop removes. It does not create or delete nodes.

The lab has to already exist, and its notes have to carry the Manager address this tool wrote at deploy time. The Manager has to be up. The default Manager password `admin` is refused.

Repair does this, in order:

1. Waits for Manager and restores its settings: organization, certificate, PKI mode, and proxy.
2. Repairs the cluster when the lab has a Cluster switch and a Manager other than Manager01. Manager01 gets its cluster address back. Each other Manager is enrolled at `172.16.254.N` unless that address is already Ready. No Cluster switch skips this step. A Cluster switch with only Manager01 skips it too.
3. Signs the Validator and Controller certificates.
4. Uploads the serial file.
5. Imports the basic configuration. On Manager 20.18 or later it applies controller network settings. On older versions it imports the controller templates and attaches them.
6. Restores the Validator addresses on the Gateway DNS.
7. Rebuilds each SD-WAN and SD-Routing edge. This is the same step as [`repair-edges`](#repair-edges). Manual C8000v routers are left as they are.
8. Triggers network rediscovery.

```
csdwan repair [OPTIONS] <version>
```

**Positional arguments:**

| Argument | Description |
|---|---|
| `version` | SD-WAN Manager version, for example `20.18.2.1` |

**Options:**

| Option | Env var | Description |
|---|---|---|
| `--lab` | `LAB_NAME` | CML lab name. Pass it on each command. Leave `LAB_NAME` out of a shared env file so two deploys can use different names |
| `--manager-user` | `MANAGER_USER` | Manager username (default: `admin`) |
| `--manager-pass` | `MANAGER_PASSWORD` | Manager password |
| `--serial-file` | | Custom `.viptela` serial file. The organization name is read from this file |
| `--pki` | | Certificate signing mode: `enterprise` (default) or `cisco` (requires 20.18.2+) |
| `--proxy-ip` | `PROXY_IP` | HTTP proxy hostname or IP for Manager's outbound connections |
| `--proxy-port` | `PROXY_PORT` | HTTP proxy port (default: `80`) |
| `--no-proxy` | `NO_PROXY` | Additional no-proxy entries; RFC1918 ranges are always excluded |
| `--rebootstrap` | | Decommission every SD-WAN edge chassis for a new bootstrap token, even one the Manager already shows as ready. Without it, only a chassis that still has a certificate installed is decommissioned |

**Example:**

```sh
csdwan repair 20.18.2.1 --lab sdwan-20edge --pki enterprise
```

---

### `repair-edges`

Rebuilds only the SD-WAN and SD-Routing edges. Use it when the control plane is fine and one or more edges were wiped in CML. It does not create or delete nodes. Manual C8000v routers are left as they are.

Before it touches any edge, it checks the control plane and exits if any check fails:

- Every Validator and Controller node is `BOOTED` in CML.
- The Manager lists a Validator and a Controller with a certificate installed.
- The config group each edge uses exists: `edge_basic`, or `sdrouting_basic` for an `SD-Edge`.

It does steps 1 to 4 for every edge on the Manager first, then step 5 for every edge, so the edges boot together instead of one after another:

1. Reads the chassis UUID from the bootstrap stored on the CML node. A wipe keeps that file.
2. Reads the chassis certificate state on the Manager. The Manager issues a bootstrap only while the chassis is Token Generated or Bootstrap Config Generated. An edge wiped after it onboarded is still Certificate Installed, and the token in its stored file is spent. That chassis is decommissioned (**Decommission WAN Edge**). The Manager keeps the UUID, drops the old certificate, and issues a new token.
3. Associates the config group, sets the edge's variables, and deploys the group. Decommissioning clears that association.
4. Fetches the new bootstrap. The `uuid`, `org`, and `vbond` stay the same. The `otp` is new.
5. Stops the edge if it is running, wipes it, writes the bootstrap, and starts it without waiting for it to boot. CML accepts that write only while the node is wiped.

One failed edge does not stop the others. When every edge has been started, the command waits once for all the repaired ones to onboard: certificate installed and reachable on the Manager. The Manager signs edge certificates one at a time, so a large batch takes longer than a small one. Any edge changing state (reachable, CSR generated, certificate installed) restarts a 10-minute timer. The wait gives up only after 10 minutes with no change, or after 10 minutes plus 2 minutes per edge in total, and the error lists each pending edge with its state. An edge still pending then counts as failed, and the command carries on with the edges that onboarded. Ten edges booting together on `sdwan-2edge` took about 19 minutes to onboard. The edges onboard in the order they finish booting, not the order they were started.

When two or more SD-WAN edges were rebuilt, it then runs `clear sdwan omp all` on each of them through the CML console server, logging in with the edge `admin` account that the config group sets. The Controller keeps a wiped edge's old TLOCs. An edge rebuilt while its peer is down learns the peer's old IPsec key and keeps sending with it after the peer comes back with a new one, so BFD never comes up. On the receiving edge this shows as `%IPSEC-3-HMAC_ERROR`, and a capture shows ICMP port unreachable replies to UDP 12346 while the receiver is still booting. A fresh OMP session makes each edge build its tunnels from the current TLOCs.

The clear runs on every rebuilt edge. The command does not look for HMAC errors or stale keys first. It waits until every edge has onboarded, so the Controller has each edge's new TLOC, and until the edges have a control connection to the Controller. It then waits 30 seconds and clears OMP on each edge, about 8 seconds per edge. Next it waits up to 5 minutes for every BFD session on those edges to come up. It clears OMP once more on an edge that is still down, and counts that edge as failed if BFD stays down. On `sdwan-2edge` all 10 edges had 18 of 18 BFD sessions up within a minute of the last clear.

To watch a rebuild, start a CML packet capture on the edge links once they come up. A wipe stops the links and ends any capture on them. The IOL switches send DTP inside ISL frames, so `not stp` alone still captures DTP every 30 seconds. This capture filter drops STP and every frame sent to a Cisco multicast address (DTP, CDP, VTP, PVST+, ISL):

```
not stp and not (ether[0:4] & 0xffffff00 = 0x01000c00)
```

Last, it triggers rediscovery, lists any edge that failed, and exits 1 if one did.

This is for a virtual edge whose chassis is still on the WAN Edge list. A replaced (RMA) router is a new chassis and is not handled here.

```
csdwan repair-edges [OPTIONS] <version>
```

| Option | Env var | Description |
|---|---|---|
| `--lab` | `LAB_NAME` | CML lab name |
| `--manager-user` | `MANAGER_USER` | Manager username (default: `admin`) |
| `--manager-pass` | `MANAGER_PASSWORD` | Manager password |
| `--rebootstrap` | | Decommission every edge chassis for a new token, even one the Manager already shows as ready |

**Example:**

```sh
csdwan repair-edges 20.18.2.1 --lab sdwan-2edge
csdwan repair-edges 20.18.2.1 --lab sdwan-2edge --rebootstrap
```

---

### Cisco PKI

By default, control-plane certificates are signed by the included Enterprise CA. Cisco PKI uses Cisco's cloud signing infrastructure instead and requires Manager 20.18.2 or later.

To use Cisco PKI, pass `--pki cisco` to `deploy`, `restore`, or `repair`. If Manager needs a proxy to reach Cisco's cloud, also pass `--proxy-ip`.

**Authentication flow:**

On first use, the tool initiates a device code flow and prints an activation URL:

```
Cisco account registration required. Open this URL in your browser:
  https://id.cisco.com/activate?user_code=XXXXXXXX
```

Open the URL, log in with your Cisco.com account, and approve the request. The tool polls automatically and continues once confirmed.

**Example:**

```sh
csdwan deploy 26.1.1 --manager-port 2000 --lab my-lab --pki cisco --proxy-ip proxy.example.com
```

```sh
csdwan restore my-lab-20240601.zip --manager-port 2000 --pki cisco --proxy-ip proxy.example.com
```

**Notes:**
- Cisco PKI requires **Virtual Account Administrator** access to the organization name you are deploying. Always use `--serial-file` to provide a serial file from the organization to which you have VA admin access — the org name is read from the serial file and must match your Cisco.com account's VA.
- Cisco limits the number of certificates that can be issued per Smart Account. For lab use, **Enterprise PKI (the default) is recommended** — it has no such limit and does not require internet connectivity.
- RFC1918 ranges (`10.*`, `172.*`, `192.168.*`) are always excluded from the proxy automatically.
- Use `--no-proxy` to add extra no-proxy entries on top of the built-in exclusions.
- The `add` command detects the PKI mode from Manager automatically — no flag needed.

---

### `delete`

Deletes a CML lab and all its data. This operation is irreversible.

```
csdwan delete [OPTIONS]
```

| Option | Env var | Description |
|---|---|---|
| `--lab` | `LAB_NAME` | CML lab name. Pass it on each command. Leave `LAB_NAME` out of a shared env file so two deploys can use different names |
| `--force, -f` | | Skip confirmation prompt |

---

### `sign`

Signs a Certificate Signing Request (CSR) using the SD-WAN Lab Deployment Tool Root CA.

```
csdwan sign [OPTIONS] <csr-file>
```

| Argument/Option | Description |
|---|---|
| `csr-file` | Path to the CSR file (`.pem` or `.txt`) |
| `--output, -o` | Write signed certificate to a file instead of stdout |

---

## MCP Server (optional)

An optional [Model Context Protocol](https://modelcontextprotocol.io) server lets an LLM agent (VS Code Copilot, opencode, Claude Desktop, …) drive your SD-WAN lab conversationally — deploy a lab, add devices, run a backup, all through natural language.

### Installing with MCP support

```sh
uv tool install "catalyst-sdwan-lab[mcp]"
```

Or with pip:

```sh
pip install "catalyst-sdwan-lab[mcp]"
```

### Starting the server

```sh
csdwan-mcp
```

The server reads credentials from the same environment variables as the CLI (`CML_IP`, `CML_USER`, `CML_PASSWORD`, `LAB_NAME`, `MANAGER_USER`, `MANAGER_PASSWORD`). It does not read a file unless `CSDWAN_ENV_FILE` points at one.

### Configuring VS Code Copilot

Add to your `.vscode/mcp.json` (or user settings):

```json
{
  "servers": {
    "sdwan-lab": {
      "type": "stdio",
      "command": "csdwan-mcp",
      "env": {
        "CML_IP": "your-cml-host",
        "CML_USER": "admin",
        "CML_PASSWORD": "...",
        "LAB_NAME": "my-lab",
        "MANAGER_USER": "sdwan",
        "MANAGER_PASSWORD": "..."
      }
    }
  }
}
```

### Configuring OpenCode

Add to your `opencode.json` (`~/.config/opencode/opencode.json` globally, or `<project>/.opencode/opencode.json` per-project):

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "sdwan-lab": {
      "type": "local",
      "command": ["csdwan-mcp"],
      "enabled": true,
      "environment": {
        "CML_IP": "your-cml-host",
        "CML_USER": "admin",
        "CML_PASSWORD": "...",
        "LAB_NAME": "my-lab",
        "MANAGER_USER": "sdwan",
        "MANAGER_PASSWORD": "..."
      }
    }
  }
}
```

### Background jobs

Long-running tools (`deploy`, `add_devices`, `restore_lab`, `images_upload`) return a `job_id` immediately. Use `job_status(job_id=...)` to poll for progress events and the final result. Short operations (`setup`, `delete_lab`, `backup_lab`, `sign_csr`) block until complete and stream progress inline.

---

## Limitations and Scale

Per CML lab:

- 6 SD-WAN Managers
- 8 SD-WAN Validators
- 12 SD-WAN Controllers
- 20 SD-WAN Edges
- 10 SD-Routing Edges

The full topology requires at least 9 nodes and is not supported on CML Free. Before `deploy`, `add`, or `restore` starts nodes, the tool checks CML's node license and stops if those nodes do not fit.

PATty only publishes ports 2000-7999, and each Manager uses two of them. The per-lab maximums above need more ports than the 12 that the 7988 `--pat-port` ceiling reserves. `add` refuses a node whose port would pass 7999, so choose a lower start port if you plan to grow the lab toward those maximums.

## Offline Installation

To install in an air-gapped environment, on a machine with internet access download the package and all dependencies:

```sh
pip download catalyst-sdwan-lab -d ./catalyst_sdwan_lab_packages
```

Transfer the `catalyst_sdwan_lab_packages` folder to the air-gapped machine, then install:

```sh
python3 -m venv venv
source venv/bin/activate
pip install --no-index --find-links=/path/to/catalyst_sdwan_lab_packages catalyst-sdwan-lab
```

To upgrade later, download the new version the same way, transfer the folder, and run the same `pip install` command with `--upgrade` added.

## Windows (WSL)

This tool requires Linux or macOS. On Windows, use [WSL](https://learn.microsoft.com/en-us/windows/wsl/install).

Make sure hardware virtualization is enabled in BIOS or your VM configuration. On Windows Server, enable the WSL feature first:

```powershell
Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Windows-Subsystem-Linux
```

Then install WSL with the default (Ubuntu) distribution:

```powershell
wsl --install
```

After restarting Windows, follow the standard [installation steps](#installing) from inside the WSL terminal.

## FAQ

**Q: My devices' consoles stopped working after creating custom configuration groups.**

A: Always include `platform console serial` in a CLI add-on feature parcel. A WAN Edge reboot is required after adding it.

**Q: Can I SSH directly to the Manager?**

A: Yes in direct IP mode. With only `--pat-port`, the published service is Manager HTTPS on that port. With `--share-nat` the ports are Manager HTTPS +0, Validator SSH +1, Controller SSH +2, Jump SSH +3, Jump VNC +4, and Manager SSH +5. On a `--share-nat` lab, a Manager added later gets the next HTTPS port and the SSH port after that. A Validator or Controller added later gets the next SSH port.

## Authors

Tomasz Zarski (tzarski@cisco.com)

## License

BSD-3-Clause

## Acknowledgments

- Marcelo Reis and [Sastre](https://github.com/CiscoDevNet/sastre)
- Inigo Alonso
- Lars Granberg