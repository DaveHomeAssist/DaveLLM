# Private Ollama nodes

Ollama listens on `127.0.0.1:11434` on each Windows node. The router reaches it through
an SSH local forward. SSH authenticates the router's user and the node, and encrypts
traffic between them. The DaveLLM API key protects the router only. Local processes on
either computer can still use the corresponding loopback port, so use trusted hosts.

## Set up Windows

Choose one standalone script per node. The two columns use different installers and
model selections. Check the pulls in your chosen script before running it.

| Node | Ollama installer | WinGet | Router port |
| --- | --- | --- | --- |
| GP66 | [GP66](setup-node-gp66.ps1) | [GP66](../scripts/setup-node-gp66.ps1) | 11435 |
| Katana 1 | [Katana 1](setup-node-katana-1.ps1) | [Katana 1](../scripts/setup-node-katana1.ps1) | 11436 |
| Katana 2 | [Katana 2](setup-node-katana-2.ps1) | [Katana 2](../scripts/setup-node-katana2.ps1) | 11437 |
| Duncan | [Duncan](setup-node-duncan.ps1) | [Duncan](../scripts/setup-node-duncan.ps1) | 11438 |

From the repository root, use PowerShell as the Windows user who runs Ollama.
For example, to set up GP66, run

```powershell
.\deploy\setup-node-gp66.ps1
```

Setup sets `OLLAMA_HOST` for this process and future sessions before installation.
After a new install, start Ollama, open a fresh PowerShell window and run the same
script again. Before pulling models, setup requires a single loopback listener.
An existing process keeps its old binding until restarted. If the check fails,
identify the owner and let any work finish. Quit Ollama normally and relaunch it
as the same user. For a manual server, run the following in a separate PowerShell
window and keep it open while you rerun setup.

```powershell
$env:OLLAMA_HOST = "127.0.0.1:11434"
ollama serve
```

Verify on Windows that the only listening address is `127.0.0.1` and the local
inventory lists the expected models.

```powershell
Get-NetTCPConnection -State Listen -LocalPort 11434 | Select-Object LocalAddress, OwningProcess
curl.exe --noproxy "*" -fsS http://127.0.0.1:11434/api/tags
```

Do not open an inbound firewall port for Ollama. Setup leaves existing rules and
services alone. On older installations have the owner review any `Ollama LAN` or
`DaveLLM-Ollama` rules and any separately managed Ollama service before relying on
the new binding.

## Open the tunnels on the router host

Use an existing SSH server on each node with an authorized public key and permission
to forward to `127.0.0.1:11434`. Verify the node's host key independently through its
administrator or console and provision the matching entry in `~/.ssh/known_hosts`
before connecting. Stop on an unknown or changed key. Keep the private key on the
router host.

On macOS or Linux, replace `nodeuser`, the example DNS names and the identity path
with your approved SSH details. Run each needed command in its own terminal.
The SSH process stays in the foreground. If a local port is already taken, choose
another free loopback port and change its inventory URL and check below to match.

```bash
ssh -NT -o StrictHostKeyChecking=yes -o ExitOnForwardFailure=yes -o PreferredAuthentications=publickey -o IdentitiesOnly=yes -i "$HOME/.ssh/id_ed25519" -L 127.0.0.1:11435:127.0.0.1:11434 nodeuser@gp66.example.org
```

```bash
ssh -NT -o StrictHostKeyChecking=yes -o ExitOnForwardFailure=yes -o PreferredAuthentications=publickey -o IdentitiesOnly=yes -i "$HOME/.ssh/id_ed25519" -L 127.0.0.1:11436:127.0.0.1:11434 nodeuser@katana-1.example.org
```

```bash
ssh -NT -o StrictHostKeyChecking=yes -o ExitOnForwardFailure=yes -o PreferredAuthentications=publickey -o IdentitiesOnly=yes -i "$HOME/.ssh/id_ed25519" -L 127.0.0.1:11437:127.0.0.1:11434 nodeuser@katana-2.example.org
```

```bash
ssh -NT -o StrictHostKeyChecking=yes -o ExitOnForwardFailure=yes -o PreferredAuthentications=publickey -o IdentitiesOnly=yes -i "$HOME/.ssh/id_ed25519" -L 127.0.0.1:11438:127.0.0.1:11434 nodeuser@duncan.example.org
```

## Verify and start the router

In another terminal check each active tunnel. A successful SSH login alone cannot
verify the remote listener. Compare each response with that node's local inventory.

```bash
for port in 11435 11436 11437 11438; do
  echo "$port"
  curl --noproxy '*' -fsS "http://127.0.0.1:$port/api/tags"
done
```

Use [browser mode](../README.md#browser-mode) from the repository root. The installed
macOS launcher builds its own inventory from Tailscale. Activate the project virtual
environment, supply your existing `DAVE_API_KEY` privately and keep your usual
`DAVE_DATA_DIR`. Check that port 8000 is free and no other router uses that folder.
The example sets the entire inventory in this shell. Keep only verified tunnels and
merge them with any existing entries and profiles you still need.

```bash
export NO_PROXY="${NO_PROXY:+$NO_PROXY,}${no_proxy:+$no_proxy,}127.0.0.1,localhost"
export no_proxy="$NO_PROXY"
export DAVE_NODES='[{"id":"node-gp66","name":"GP66","url":"http://127.0.0.1:11435"},{"id":"node-katana-1","name":"Katana 1","url":"http://127.0.0.1:11436"},{"id":"node-katana-2","name":"Katana 2","url":"http://127.0.0.1:11437"},{"id":"node-duncan","name":"Duncan","url":"http://127.0.0.1:11438"}]'
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

[Check node status through the authenticated router](../docs/OPERATIONS.md#verify-configured-nodes).
If a tunnel drops, reconnect and verify its inventory again. When finished, stop the
manual router and then press Ctrl+C in each tunnel terminal.
