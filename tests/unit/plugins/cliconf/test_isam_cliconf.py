from ansible_collections.nokia.isam.plugins.cliconf.isam import Cliconf


def _cliconf():
    plugin = object.__new__(Cliconf)
    plugin._device_info = {}
    plugin.sent = []

    def send_command(command, *a, **k):
        plugin.sent.append(command)
        return "ok"

    plugin.send_command = send_command
    plugin.get_device_operations = lambda *a, **k: {}
    plugin.check_edit_config_capability = lambda *a, **k: None
    return plugin


def test_edit_config_resets_context_before_configure_and_admin():
    plugin = _cliconf()
    plugin.edit_config(candidate=[
        "configure system id 1",
        "admin security ext-authenticator 1/1/1/1 clear-statistics",
    ])
    # both hierarchies are absolute paths from the root: reset before each
    assert plugin.sent == [
        "exit all", "configure system id 1",
        "exit all", "admin security ext-authenticator 1/1/1/1 clear-statistics",
    ]


def test_edit_config_does_not_reset_before_read_commands():
    plugin = _cliconf()
    plugin.edit_config(candidate=["info configure flat"])
    assert plugin.sent == ["info configure flat"]


def test_edit_config_returns_request_and_response():
    plugin = _cliconf()
    resp = plugin.edit_config(candidate=["admin security ext-authenticator 1/1/1/1 clear-statistics"])
    assert resp["request"] == ["admin security ext-authenticator 1/1/1/1 clear-statistics"]
    assert resp["response"] == ["ok"]

class _Connection(object):
    """network_cli stand-in: options, the last prompt, and the options seen by a send."""

    def __init__(self, prompt=b"operator>#", user="operator", stdout_re=None):
        self.options = {"persistent_buffer_read_timeout": 0.1, "terminal_stdout_re": stdout_re,
                        "remote_user": user}
        self.prompt = prompt
        self.seen = []

    def get_option(self, name):
        return self.options[name]

    def set_option(self, name, value):
        self.options[name] = value

    def get_prompt(self):
        return self.prompt


def _reading(connection, fail=False):
    plugin = object.__new__(Cliconf)
    plugin._connection = connection

    def send_command(command=None, **kwargs):
        connection.seen.append((command, connection.options["persistent_buffer_read_timeout"],
                                connection.options["terminal_stdout_re"]))
        if fail:
            raise RuntimeError("device error")
        return "reply"

    plugin.send_command = send_command
    return plugin


def _exact(seen):
    import re
    (command, timeout, stdout_re), = seen
    assert timeout == 0.0
    return re.compile(stdout_re[0]["pattern"].encode())


def test_read_at_top_level_prompt_ends_at_the_exact_prompt_line():
    connection = _Connection()
    assert _reading(connection).get("info configure qos interface flat") == "reply"
    pattern = _exact(connection.seen)
    # the prompt line ends the reply, whatever the system name
    assert pattern.search(b"configure qos interface x\r\nDS-SANITIZED-ISAM:operator>#")
    assert pattern.search(b"info configure\r\noperator>#")
    # never inside output: not at a line start, or another user's prompt-like text
    assert not pattern.search(b'configure system description "operator>#"\r\n')
    assert not pattern.search(b"x>#\r\nDS-SANITIZED-ISAM:other>#")
    # paramiko searches the last 256 bytes: a window starting inside a line is no line start
    assert not pattern.search(b"operator>#\" more output")
    # a read can leave the CLI in a context: its prompt ends the read too (1.2.1 waited for
    # the top-level prompt until the command timeout after 'show pon interface')
    assert pattern.search(b"show pon interface\r\nDS-SANITIZED-ISAM:operator>show>pon>interface# ")
    assert not pattern.search(b"show pon interface\r\nDS-SANITIZED-ISAM:other>show>pon>interface# ")
    # line-break variants and trailing spaces after the prompt
    assert pattern.search(b"x\nDS-SANITIZED-ISAM:operator>#   ")
    assert pattern.search(b"x\r\n\rDS-SANITIZED-ISAM:operator>#")
    # options restored for the next command
    assert connection.options["persistent_buffer_read_timeout"] == 0.1
    assert connection.options["terminal_stdout_re"] is None


def test_exact_prompt_reported_by_the_previous_fast_read_is_accepted():
    connection = _Connection(prompt=b"DS-SANITIZED-ISAM:operator>#")
    _reading(connection).get("show equipment slot")
    _exact(connection.seen)


def test_connection_settings_are_kept_when_the_fast_path_does_not_apply():
    cases = [
        (_Connection(), "configure qos interface x no scheduler-node", {}),  # not a read
        (_Connection(prompt=b"operator>configure>qos#"), "info configure qos flat", {}),  # context
        (_Connection(prompt=b"label>#"), "info configure flat", {}),  # '>#' from output, not the user's
        (_Connection(prompt=None), "info configure flat", {}),
        (_Connection(stdout_re=[{"pattern": "x"}]), "info configure flat", {}),  # user pattern
        (_Connection(), "info configure flat", {"prompt": "sure?", "answer": "y"}),
    ]
    for connection, command, extra in cases:
        _reading(connection).get(command, **extra)
        assert connection.seen == [(command, 0.1, connection.options["terminal_stdout_re"])], command


def test_disabled_by_variable():
    connection = _Connection()
    plugin = _reading(connection)
    plugin.get_option = lambda name: False
    plugin.get("info configure flat")
    assert connection.seen == [("info configure flat", 0.1, None)]


def test_options_are_restored_when_the_read_fails():
    connection = _Connection()
    try:
        _reading(connection, fail=True).get("info configure flat")
    except RuntimeError:
        pass
    else:
        raise AssertionError("expected the device error")
    assert connection.options["persistent_buffer_read_timeout"] == 0.1
    assert connection.options["terminal_stdout_re"] is None


def test_device_info_from_two_short_reads():
    replies = {
        "show equipment slot nt-a": "\n".join([
            "=" * 40, "slot table", "=" * 40,
            "slot       |actual-type|enabled|error-status          |availability |restrt-cnt",
            "-----------+-----------+-------+----------------------+-------------+----------",
            "nt-a        fant-f      yes     no-error               available     0", "-" * 40]),
        "show software-mngt version etsi detail": "isam-release : R6.2.04m\n",
    }
    plugin = object.__new__(Cliconf)
    plugin._device_info = {}
    sent = []
    plugin.get = lambda command: sent.append(command) or replies[command]
    info = plugin.get_device_info()
    assert info["network_os_model"] == "fant-f" and info["network_os_version"] == "R6.2.04m"
    assert sent == ["show equipment slot nt-a", "show software-mngt version etsi detail"]
    plugin.get_device_info()
    assert len(sent) == 2  # once per connection


def test_device_info_without_a_recognized_reply_has_no_values_instead_of_failing():
    plugin = object.__new__(Cliconf)
    plugin._device_info = {}
    plugin.get = lambda command: "unexpected"
    info = plugin.get_device_info()
    assert info["network_os_model"] is None and info["network_os_version"] is None


def test_capabilities_send_no_device_command():
    """netcommon asks for the capabilities whenever a module opens its connection: no show commands for it."""
    import json
    plugin = _cliconf()
    plugin.get = lambda command, *a, **k: plugin.sent.append(command) or ""
    caps = json.loads(plugin.get_capabilities())
    assert plugin.sent == []
    assert caps["network_api"] == "cliconf"
    assert caps["device_info"] == {"network_os": "isam", "network_os_platform": "Nokia 7330"}


def test_device_info_still_reads_the_device_and_capabilities_reuse_it():
    import json
    plugin = _cliconf()
    replies = {
        "show equipment slot nt-a": "nt-a        fant-f      yes     no-error   available",
        "show software-mngt version etsi detail": "isam-release : R6.2.04m",
    }
    plugin.get = lambda command, *a, **k: plugin.sent.append(command) or replies[command]
    info = plugin.get_device_info()
    assert (info["network_os_model"], info["network_os_version"]) == ("fant-f", "R6.2.04m")
    assert len(plugin.sent) == 2
    assert json.loads(plugin.get_capabilities())["device_info"]["network_os_version"] == "R6.2.04m"
    assert len(plugin.sent) == 2
