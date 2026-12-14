"""Real loopback SSH joins: no Docker, host SSH config, keys, or agent.

Run with asyncssh and pytest-asyncio installed. All trust/auth material is
synthetic and confined to the temporary HOME. The server never runs a shell.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
import pytest_asyncio

from amplifier_env_common.backends.ssh import AsyncSSHBackend, SSHConnectionConfig
from amplifier_env_common.registry import EnvironmentRegistry
from amplifier_module_tools_env_all import mount

asyncssh = pytest.importorskip("asyncssh")


class Coordinator:
    def __init__(self):
        self.registry = EnvironmentRegistry()
        self.tools = {}

    def get_capability(self, name):
        assert name == "env_registry"
        return self.registry

    async def mount(self, kind, tool, name):
        assert kind == "tools"
        self.tools[name] = tool


@pytest_asyncio.fixture
async def loopback(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("SSH_AUTH_SOCK", raising=False)
    ssh_dir = tmp_path / ".ssh"
    ssh_dir.mkdir()
    host_key = asyncssh.generate_private_key("ssh-ed25519")
    client_key = asyncssh.generate_private_key("ssh-ed25519")
    key_file = ssh_dir / "fixture_key"
    key_file.write_bytes(client_key.export_private_key())
    key_file.chmod(0o600)
    connections, auth_attempts, commands = [], [], []

    class Server(asyncssh.SSHServer):
        def connection_made(self, conn):
            connections.append(conn)

        def begin_auth(self, username):
            auth_attempts.append(username)
            return True

        def public_key_auth_supported(self):
            return True

        def validate_public_key(self, username, key):
            return username == "fixture-user" and key == client_key.convert_to_public()

    def run_command(process):
        commands.append(process.command)
        process.stdout.write("verified:" + process.command + "\n")
        process.exit(0)

    async with asyncssh.create_server(
        Server,
        "127.0.0.1",
        0,
        server_host_keys=[host_key],
        process_factory=run_command,
        config=None,
    ) as server:
        port = server.get_port()
        # Discovery resolves this alias to the loopback endpoint. AsyncSSH
        # receives that endpoint and reads only the explicit temporary config.
        config_file = ssh_dir / "config"
        config_file.write_text(
            f"Host fixture-alias\n"
            f"    HostName 127.0.0.1\n"
            f"    Port {port}\n"
            f"    User fixture-user\n"
            f"    IdentityFile {key_file}\n"
            f"Host *\n"
            f"    IdentityAgent none\n"
            f"    IdentitiesOnly yes\n"
        )
        try:
            yield SimpleNamespace(
                home=tmp_path,
                key_file=str(key_file),
                host_key=host_key,
                port=port,
                known_hosts=ssh_dir / "known_hosts",
                config_file=config_file,
                auth_attempts=auth_attempts,
                commands=commands,
            )
        finally:
            for conn in connections:
                conn.close()
            for conn in connections:
                await conn.wait_closed()


def trust_line(host, key):
    return f"{host} " + key.export_public_key().decode()


@pytest.mark.asyncio
@pytest.mark.parametrize("entrypoint", ["shared", "factory"])
@pytest.mark.parametrize("policy", ["default", "path", "insecure"])
@pytest.mark.parametrize("identity", ["match", "unknown", "changed", "absent"])
async def test_real_host_identity(loopback, caplog, entrypoint, policy, identity):
    endpoint = f"[127.0.0.1]:{loopback.port}"
    matching = trust_line(endpoint, loopback.host_key)
    selected = loopback.known_hosts
    if policy == "path":
        # A valid default must not rescue a bad explicit trust file.
        loopback.known_hosts.write_text(matching)
        selected = loopback.home / "operator_known_hosts"
    if identity == "match":
        selected.write_text(matching)
    elif identity == "unknown":
        selected.write_text(trust_line("other.example.test", loopback.host_key))
    elif identity == "changed":
        selected.write_text(
            trust_line(endpoint, asyncssh.generate_private_key("ssh-ed25519"))
        )
    before = selected.read_bytes() if selected.exists() else None
    value = {"default": (), "path": str(selected), "insecure": None}[policy]
    allowed = identity == "match" or policy == "insecure"

    if entrypoint == "shared":
        kwargs = {} if policy == "default" else {"known_hosts": value}
        backend = AsyncSSHBackend(
            SSHConnectionConfig(
                host="127.0.0.1",
                port=loopback.port,
                username="fixture-user",
                key_file=loopback.key_file,
                connect_timeout=5,
                **kwargs,
            )
        )
        if allowed:
            conn = await backend.connect()
            try:
                result = await conn.run("probe", timeout=5)
                assert result.stdout == "verified:probe\n"
                assert result.exit_status == 0
            finally:
                conn.close()
                await conn.wait_closed()
        else:
            failure = (
                FileNotFoundError
                if policy == "path" and identity == "absent"
                else asyncssh.HostKeyNotVerifiable
            )
            with pytest.raises(failure):
                await backend.connect()
    else:
        coordinator = Coordinator()
        module_config = {} if policy == "default" else {"ssh_known_hosts": value}
        await mount(coordinator, module_config)
        result = await coordinator.tools["env_create"].execute(
            {
                "type": "ssh",
                "name": "loopback",
                "host": "fixture-alias",
                # These must not be a model-input verification bypass.
                "known_hosts": None,
                "ssh_known_hosts": None,
            }
        )
        assert result.success == allowed, result.error
        if allowed:
            try:
                assert result.output["port"] == loopback.port
                backend = coordinator.registry.get("loopback")
                command_result = await backend.exec_command("probe", timeout=5)
                assert command_result.stdout == "verified:probe\n"
                assert command_result.exit_code == 0
            finally:
                await coordinator.registry.destroy_all()
        else:
            assert coordinator.registry.get("loopback") is None
            message = result.error["message"]
            if policy == "path" and identity == "absent":
                assert "No such file" in message
            else:
                assert "Host key is not trusted" in message

    assert loopback.commands == (["probe"] if allowed else [])
    assert loopback.auth_attempts == (["fixture-user"] if allowed else [])
    assert (selected.read_bytes() if selected.exists() else None) == before  # No TOFU.
    warnings = [r.message for r in caplog.records]
    assert any("host key verification is disabled" in w for w in warnings) == (
        policy == "insecure"
    )


@pytest.mark.asyncio
async def test_asyncssh_host_key_alias_from_operator_config(loopback):
    """Keep actual AsyncSSH HostKeyAlias support, not a new tool input."""
    with loopback.config_file.open("a") as config:
        config.write("    HostKeyAlias fixture-identity\n")
    loopback.known_hosts.write_text(
        trust_line(f"[fixture-identity]:{loopback.port}", loopback.host_key)
    )
    config = SSHConnectionConfig(
        host="127.0.0.1",
        port=loopback.port,
        username="fixture-user",
        key_file=loopback.key_file,
        connect_timeout=5,
    )
    conn = await AsyncSSHBackend(config).connect()
    conn.close()
    await conn.wait_closed()
    assert loopback.auth_attempts == ["fixture-user"]


@pytest.mark.asyncio
@pytest.mark.parametrize("entrypoint", ["shared", "factory"])
async def test_explicit_operator_ssh_config_exception_is_preserved(loopback, entrypoint):
    """AsyncSSH's default still honors an operator's explicit insecure config."""
    with loopback.config_file.open("a") as config:
        config.write("    UserKnownHostsFile none\n")
    assert not loopback.known_hosts.exists()
    if entrypoint == "shared":
        config = SSHConnectionConfig(
            host="127.0.0.1",
            port=loopback.port,
            username="fixture-user",
            key_file=loopback.key_file,
            connect_timeout=5,
        )
        conn = await AsyncSSHBackend(config).connect()
        conn.close()
        await conn.wait_closed()
    else:
        coordinator = Coordinator()
        await mount(coordinator)
        result = await coordinator.tools["env_create"].execute(
            {"type": "ssh", "name": "exception", "host": "fixture-alias"}
        )
        try:
            assert result.success, result.error
        finally:
            await coordinator.registry.destroy_all()
    assert loopback.auth_attempts == ["fixture-user"]
    assert not loopback.known_hosts.exists()