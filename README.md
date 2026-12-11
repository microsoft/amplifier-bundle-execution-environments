# Amplifier Bundle: env-all

Instance-based execution environment toolkit for [Amplifier](https://github.com/microsoft/amplifier).

Provides 11 tools for creating and managing named environment instances on demand. The agent creates Docker containers, SSH connections, or local directories, targets specific instances by name, and destroys them when done.

## Installation

```bash
amplifier bundle add "git+https://github.com/microsoft/amplifier-bundle-execution-environments@main#subdirectory=behaviors/env-all.yaml" --app
```

## Tools Provided (11)

| Tool | Purpose |
|------|---------|
| `env_create` | Create a new environment instance (local, docker, ssh) |
| `env_destroy` | Tear down an environment instance |
| `env_list` | List all active environment instances |
| `env_exec` | Execute command in a named instance |
| `env_read_file` | Read file from a named instance |
| `env_write_file` | Write file to a named instance |
| `env_edit_file` | Edit file in a named instance |
| `env_grep` | Search files in a named instance |
| `env_glob` | Find files in a named instance |
| `env_list_dir` | List directory in a named instance |
| `env_file_exists` | Check path in a named instance |

## How It Works

1. A "local" instance is auto-created at session start
2. Agent calls `env_create(type="docker", name="build")` to spin up more
3. Agent targets instances: `env_exec(instance="build", command="cargo build")`
4. All instances are destroyed at session end (unless persistent)

## Quick Start

```python
# No setup needed — local instance is always available
env_exec(command="ls src/")
env_read_file(path="src/main.py")

# Create an isolated Docker environment
env_create(type="docker", name="build", purpose="python")
env_exec(instance="build", command="pip install -r requirements.txt")
env_exec(instance="build", command="pytest tests/")
env_destroy(instance="build")

# Connect to a remote host
env_create(type="ssh", name="pi", host="192.168.1.100", username="pi")
env_exec(instance="pi", command="uname -a")
env_destroy(instance="pi")
```

### SSH host identity and migration

SSH now verifies server host keys by default, in both `env_create` and the shared
`SSHConnectionConfig` library. Previously these paths disabled verification.
Unknown or changed keys fail the connection; there is no automatic trust-on-first-use
(TOFU), key enrollment, or insecure retry.

Before connecting, provision a known-hosts entry using a host key whose fingerprint
you have verified through a trusted, independent channel (for example, your server
administrator). Do not treat unauthenticated `ssh-keyscan` output as proof of
identity. The default is AsyncSSH's normal lookup (`known_hosts=()`), typically
`~/.ssh/known_hosts`, honoring explicit operator SSH configuration such as
`UserKnownHostsFile` and `HostKeyAlias`. Existing operator exceptions in that
configuration (including `UserKnownHostsFile none`) remain effective; this is not
a global ban on insecure SSH settings.

For a separate trust file, set **host/module configuration**, not tool input:

```yaml
# Within the existing tools-env-all module's config:
backends: [local, ssh]
enable_security: false
ssh_known_hosts: /absolute/path/to/provisioned_known_hosts
```

Omit `ssh_known_hosts` to restore default lookup (Python callers can explicitly use
`()`); a path selects that file. An explicit YAML `ssh_known_hosts: null` preserves
the deliberately insecure legacy behavior and emits a warning on connection.
This disables server identity verification and permits impersonation/MITM; use it
only as an operator-chosen exception with an independently secured transport.
Likewise, library callers may explicitly pass `SSHConnectionConfig(...,
known_hosts=None)`. Neither setting is an `env_create` input, and changing
`enable_security` does not disable host-key verification.

Discovery resolves SSH aliases to `HostName` before connecting, so normally
provision trust for that resolved hostname/address, not just the discovery alias.
For a non-default port, use `[hostname]:port` known-hosts entries. AsyncSSH
`HostKeyAlias`, if used, must apply to the resolved endpoint's SSH config block.
The lightweight discovery parser itself does not implement `HostKeyAlias`.

## Architecture

This bundle follows the [thin bundle pattern](https://github.com/microsoft/amplifier):

- **`bundle.md`** — Root manifest (includes the behavior)
- **`behaviors/env-all.yaml`** — Behavior bundle (declares tools, hooks, context)
- **`modules/tools-env-all/`** — Tool module (11 tools, dispatches to backends)
- **`modules/hooks-env-all/`** — Hook module (session cleanup)
- **`context/env-core-guide.md`** — Core tools and lifecycle guide
- **`context/env-docker-guide.md`** — Docker instance guide
- **`context/env-ssh-guide.md`** — SSH instance guide
- **`context/env-security-guide.md`** — Security features guide
- **`lib/` (`amplifier-env-common`)** — Shared library (protocol, models, backends)

## Testing

```bash
# Unit tests
cd modules/tools-env-all && uv run pytest
cd modules/hooks-env-all && uv run pytest

# Integration tests (require Docker)
uv run pytest tests/integration/
```

## Contributing

> [!NOTE]
> This project is not currently accepting external contributions, but we're actively working toward opening this up. We value community input and look forward to collaborating in the future. For now, feel free to fork and experiment!

Most contributions require you to agree to a
Contributor License Agreement (CLA) declaring that you have the right to, and actually do, grant us
the rights to use your contribution. For details, visit [Contributor License Agreements](https://cla.opensource.microsoft.com).

When you submit a pull request, a CLA bot will automatically determine whether you need to provide
a CLA and decorate the PR appropriately (e.g., status check, comment). Simply follow the instructions
provided by the bot. You will only need to do this once across all repos using our CLA.

This project has adopted the [Microsoft Open Source Code of Conduct](https://opensource.microsoft.com/codeofconduct/).
For more information see the [Code of Conduct FAQ](https://opensource.microsoft.com/codeofconduct/faq/) or
contact [opencode@microsoft.com](mailto:opencode@microsoft.com) with any additional questions or comments.

## Trademarks

This project may contain trademarks or logos for projects, products, or services. Authorized use of Microsoft
trademarks or logos is subject to and must follow
[Microsoft's Trademark & Brand Guidelines](https://www.microsoft.com/legal/intellectualproperty/trademarks/usage/general).
Use of Microsoft trademarks or logos in modified versions of this project must not cause confusion or imply Microsoft sponsorship.
Any use of third-party trademarks or logos are subject to those third-party's policies.
