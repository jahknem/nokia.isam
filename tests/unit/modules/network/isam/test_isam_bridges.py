from ansible_collections.nokia.isam.plugins.modules import isam_bridges
from ansible_collections.nokia.isam.tests.unit.compat.mock import patch

from .isam_module import TestIsamModule, set_module_args


ignore_provider_arg = True


class TestIsamBridgesModule(TestIsamModule):
    module = isam_bridges

    def setUp(self):
        super(TestIsamBridgesModule, self).setUp()

        self.mock_get_resource_connection = patch(
            "ansible_collections.ansible.netcommon.plugins.module_utils.network.common.rm_base.resource_module_base.get_resource_connection",
        )
        self.get_resource_connection = self.mock_get_resource_connection.start()

        self.mock_get_resource_connection_config = patch(
            "ansible_collections.ansible.netcommon.plugins.module_utils.network.common.cfg.base.get_resource_connection",
        )
        self.get_resource_connection_config = self.mock_get_resource_connection_config.start()

        self.mock_get_resource_connection_facts = patch(
            "ansible_collections.ansible.netcommon.plugins.module_utils.network.common.facts.facts.get_resource_connection",
        )
        self.get_resource_connection_facts = self.mock_get_resource_connection_facts.start()

    def tearDown(self):
        super(TestIsamBridgesModule, self).tearDown()
        self.mock_get_resource_connection.stop()
        self.mock_get_resource_connection_config.stop()
        self.mock_get_resource_connection_facts.stop()

    def test_isam_bridges_gathered_empty(self):
        # With empty output, gathered should be an empty list
        class FakeConn:
            def get(self, cmd):
                return ""

        self.get_resource_connection_facts.return_value = FakeConn()

        set_module_args(dict(state="gathered"), ignore_provider_arg)

        result = self.execute_module(changed=False)
        self.assertEqual(result.get("gathered"), [])

    def test_isam_bridges_rendered_ageing_time_only(self):
        """Rendered with only top-level ageing_time."""
        set_module_args(
            dict(
                config={"ageing_time": 300},
                state="rendered",
            ),
            ignore_provider_arg,
        )
        result = self.execute_module(changed=False)
        self.assertEqual(result.get("rendered"), [
            "configure bridge ageing-time 300",
        ])

    def test_isam_bridges_rendered_port_basic(self):
        """Rendered with port-level pvid, default-priority, mac-learn-off."""
        set_module_args(
            dict(
                config={
                    "ageing_time": 300,
                    "port": [{
                        "port": "1/1/8/1",
                        "pvid": 99,
                        "default-priority": 0,
                        "mac-learn-off": True,
                    }],
                },
                state="rendered",
            ),
            ignore_provider_arg,
        )
        result = self.execute_module(changed=False)
        self.assertEqual(result.get("rendered"), [
            "configure bridge ageing-time 300",
            # the first port-level setting creates the port: no bare creating line (live
            # write ISAM-LAB-01 2026-12-03)
            "configure bridge port 1/1/8/1 default-priority 0 mac-learn-off",
            "configure bridge port 1/1/8/1 pvid 99",
        ])

    def test_isam_bridges_rendered_vlan(self):
        """Rendered with vlan_id entries including tag."""
        vlan_entry = {"id": "100", "tag": "untagged"}
        set_module_args(
            dict(
                config={
                    "ageing_time": 300,
                    "port": [{
                        "port": "1/1/8/1",
                        "vlan_id": [vlan_entry],
                    }],
                },
                state="rendered",
            ),
            ignore_provider_arg,
        )
        result = self.execute_module(changed=False)
        self.assertEqual(result.get("rendered"), [
            "configure bridge ageing-time 300",
            "configure bridge port 1/1/8/1",
            "configure bridge port 1/1/8/1 vlan-id 100 tag untagged",
        ])

    def test_isam_bridges_rendered_static_users(self):
        set_module_args(
            dict(
                config={
                    "port": [{
                        "port": "1/1/8/1",
                        "vlan_id": [{
                            "id": "199",
                            "static_user": [
                                {"ip_address": "192.0.2.7/32"},
                                {"ip_address": "192.0.2.8/32"},
                            ],
                        }],
                    }],
                },
                state="rendered",
            ),
            ignore_provider_arg,
        )
        result = self.execute_module(changed=False)
        self.assertEqual(result.get("rendered"), [
            "configure bridge port 1/1/8/1",
            "configure bridge port 1/1/8/1 vlan-id 199 static-user ip-address 192.0.2.7/32",
            "configure bridge port 1/1/8/1 vlan-id 199 static-user ip-address 192.0.2.8/32",
        ])

    def test_isam_bridges_parsed_static_users(self):
        set_module_args(
            dict(
                running_config="\n".join([
                    "configure bridge port 1/1/8/1 vlan-id 199 static-user ip-address 192.0.2.7/32",
                    "configure bridge port 1/1/8/1 vlan-id 199 static-user ip-address 192.0.2.8/32",
                ]),
                state="parsed",
            ),
            ignore_provider_arg,
        )
        result = self.execute_module(changed=False)
        self.assertEqual(result["parsed"]["port"][0]["vlan_id"][0]["static_user"], [
            {"ip_address": "192.0.2.7/32"},
            {"ip_address": "192.0.2.8/32"},
        ])

    def test_isam_bridges_parsed_requires_running_config(self):
        set_module_args(dict(state="parsed"), ignore_provider_arg)
        self.execute_module(failed=True)

    def test_isam_bridges_rendered_network_vlan(self):
        vlan_entry = {"id": "100", "network_vlan": 100}
        set_module_args(
            dict(
                config={"port": [{"port": "1/1/8/1", "vlan_id": [vlan_entry]}]},
                state="rendered",
            ),
            ignore_provider_arg,
        )
        result = self.execute_module(changed=False)
        self.assertEqual(result.get("rendered"), [
            "configure bridge port 1/1/8/1",
            "configure bridge port 1/1/8/1 vlan-id 100 l2fwder-vlan 100",
        ])

    def test_isam_bridges_rejects_conflicting_vlan_aliases(self):
        set_module_args(
            dict(
                config={
                    "port": [{
                        "port": "1/1/8/1",
                        "vlan_id": [{"id": "100", "l2fwder_vlan": "100", "network_vlan": 200}],
                    }]
                },
                state="rendered",
            ),
            ignore_provider_arg,
        )
        self.execute_module(failed=True)

    def test_isam_bridges_rendered_network_vlan_with_scope_and_qos(self):
        vlan_entry = {
            "id": "20",
            "tag": "single-tagged",
            "l2fwder_vlan": "720",
            "network_vlan": 720,
            "vlan_scope": "local",
            "qos": "priority:5",
        }
        set_module_args(
            dict(
                config={"port": [{"port": "1/1/8/1", "vlan_id": [vlan_entry]}]},
                state="rendered",
            ),
            ignore_provider_arg,
        )
        result = self.execute_module(changed=False)
        # The device requires tag, l2fwder-vlan, vlan-scope, and qos to be
        # issued together on a single "vlan-id <id> ..." command (confirmed
        # against a live device); issuing vlan-scope/qos as separate
        # trailing commands is rejected with "VLAN MGT error 149".
        # network_vlan is accepted as a legacy alias and uses the canonical
        # l2fwder-vlan command backend.
        self.assertEqual(result.get("rendered"), [
            "configure bridge port 1/1/8/1",
            "configure bridge port 1/1/8/1 vlan-id 20 tag single-tagged l2fwder-vlan 720 vlan-scope local qos priority:5",
        ])

    def test_isam_bridges_renders_obsolete_vlan_scope_as_l2fwder(self):
        set_module_args(
            dict(
                config={
                    "port": [{
                        "port": "1/1/8/1",
                        "vlan_id": [{
                            "id": "20",
                            "tag": "single-tagged",
                            "l2fwder_vlan": "720",
                            "vlan_scope": "network",
                        }],
                    }]
                },
                state="rendered",
            ),
            ignore_provider_arg,
        )
        result = self.execute_module(changed=False)
        # The device help for "vlan-scope" lists "network" as an obsolete
        # alternative replaced by l2fwder, so only l2fwder is rendered.
        self.assertEqual(result.get("rendered"), [
            "configure bridge port 1/1/8/1",
            "configure bridge port 1/1/8/1 vlan-id 20 tag single-tagged l2fwder-vlan 720 vlan-scope l2fwder",
        ])

    def test_isam_bridges_renders_network_vlan_alias_without_l2fwder_vlan(self):
        set_module_args(
            dict(
                config={"port": [{"port": "1/1/8/1", "vlan_id": [{"id": "100", "network_vlan": 200}]}]},
                state="rendered",
            ),
            ignore_provider_arg,
        )
        # The CLI guide marks network-vlan obsolete and replaced by
        # l2fwder-vlan, but says obsolete-and-replaced parameters remain
        # executable for backward compatibility.
        result = self.execute_module(changed=False)
        self.assertEqual(result.get("rendered"), [
            "configure bridge port 1/1/8/1",
            "configure bridge port 1/1/8/1 vlan-id 100 l2fwder-vlan 200",
        ])

    def test_isam_bridges_merged_matches_legacy_vlan_alias(self):
        class FakeConn:
            def get(self, cmd):
                return (
                    "configure bridge port 1/1/8/1 vlan-id 20 "
                    "tag single-tagged network-vlan 720 vlan-scope local"
                )

        self.get_resource_connection_facts.return_value = FakeConn()
        set_module_args(
            dict(
                config={
                    "port": [{
                        "port": "1/1/8/1",
                        "vlan_id": [{
                            "id": "20",
                            "tag": "single-tagged",
                            "l2fwder_vlan": "720",
                            "vlan_scope": "local",
                        }],
                    }]
                },
                state="merged",
                _ansible_check_mode=True,
            ),
            ignore_provider_arg,
        )
        result = self.execute_module(changed=False)
        self.assertEqual(
            result["commands"],
            [],
        )
        self.get_resource_connection.return_value.edit_config.assert_not_called()

    def test_isam_bridges_rendered_creates_bare_vlan(self):
        set_module_args(
            dict(
                config={
                    "port": [{
                        "port": "1/1/8/1",
                        "vlan_id": [{"id": "99"}],
                    }]
                },
                state="rendered",
            ),
            ignore_provider_arg,
        )
        result = self.execute_module(changed=False)
        self.assertEqual(
            result.get("rendered"),
            [
                "configure bridge port 1/1/8/1",
                "configure bridge port 1/1/8/1 vlan-id 99",
            ],
        )

    def test_isam_bridges_merged_keeps_existing_bare_vlan(self):
        class FakeFactsConn:
            def get(self, command):
                return (
                    "configure bridge port 1/1/8/1\n"
                    "configure bridge port 1/1/8/1 vlan-id 99\n"
                )

        class FakeConn:
            def get(self, command):
                return ""

            def edit_config(self, **kwargs):
                raise AssertionError("edit_config must not be called")

        self.get_resource_connection_facts.return_value = FakeFactsConn()
        self.get_resource_connection.return_value = FakeConn()
        set_module_args(
            dict(
                config={
                    "port": [{
                        "port": "1/1/8/1",
                        "vlan_id": [{"id": "99"}],
                    }]
                },
                state="merged",
                _ansible_check_mode=True,
            ),
            ignore_provider_arg,
        )
        result = self.execute_module(changed=False)
        self.assertEqual(result["commands"], [])

    def test_isam_bridges_merged_matches_legacy_vlan_scope(self):
        class FakeConn:
            def get(self, cmd):
                return (
                    "configure bridge port 1/1/8/1 vlan-id 20 "
                    "tag single-tagged l2fwder-vlan 720 vlan-scope network"
                )

        self.get_resource_connection_facts.return_value = FakeConn()
        set_module_args(
            dict(
                config={
                    "port": [{
                        "port": "1/1/8/1",
                        "vlan_id": [{
                            "id": "20",
                            "tag": "single-tagged",
                            "l2fwder_vlan": "720",
                            "vlan_scope": "l2fwder",
                        }],
                    }]
                },
                state="merged",
                _ansible_check_mode=True,
            ),
            ignore_provider_arg,
        )
        result = self.execute_module(changed=False)
        self.assertEqual(result["commands"], [])
        self.get_resource_connection.return_value.edit_config.assert_not_called()

    def _facts(self, text):
        class FakeConn:
            def get(self, cmd):
                return text

        self.get_resource_connection_facts.return_value = FakeConn()

    UNI_PORT = (
        "configure bridge port 1/1/5/11/1/1/1\n"
        "configure bridge port 1/1/5/11/1/1/1 vlan-id 10 tag single-tagged l2fwder-vlan 710 vlan-scope local\n"
        "configure bridge port 1/1/5/11/1/1/1 vlan-id 20 tag single-tagged l2fwder-vlan 720 vlan-scope local qos priority:5\n"
        "configure bridge port 1/1/5/11/1/1/1 vlan-id 20 static-user ip-address 192.0.2.5\n"
        "configure bridge port 1/1/5/11/1/1/1 vlan-id 99\n"
        "configure bridge port 1/1/5/11/1/1/1 pvid 99\n"
    )

    def test_isam_bridges_merged_moves_a_vlan_to_another_l2fwder(self):
        """The device refuses l2fwder-vlan on a VLAN of the port (VLAN MGT error 150): it leaves and joins again complete."""
        self._facts(self.UNI_PORT)
        set_module_args(
            dict(
                config={"port": [{"port": "1/1/5/11/1/1/1", "vlan_id": [{"id": "20", "l2fwder_vlan": "721"}]}]},
                state="merged",
                _ansible_check_mode=True,
            ),
            ignore_provider_arg,
        )
        result = self.execute_module(changed=True)
        self.assertEqual(
            [c for c in result["commands"] if "vlan-id" in c],
            [
                "configure bridge port 1/1/5/11/1/1/1 no vlan-id 20",
                "configure bridge port 1/1/5/11/1/1/1 vlan-id 20 tag single-tagged l2fwder-vlan 721 vlan-scope local qos priority:5",
                "configure bridge port 1/1/5/11/1/1/1 vlan-id 20 static-user ip-address 192.0.2.5",
            ],
        )

    def test_isam_bridges_merged_same_l2fwder_or_default_scope_stays(self):
        self._facts(self.UNI_PORT + "configure bridge port 1/1/5/11/1/1/1 vlan-id 30 tag single-tagged l2fwder-vlan 730\n")
        set_module_args(
            dict(
                config={"port": [{"port": "1/1/5/11/1/1/1", "vlan_id": [
                    {"id": "10", "l2fwder_vlan": "710", "qos": "priority:3"},
                    {"id": "30", "l2fwder_vlan": "730", "vlan_scope": "l2fwder"},
                ]}]},
                state="merged",
                _ansible_check_mode=True,
            ),
            ignore_provider_arg,
        )
        result = self.execute_module(changed=True)
        # Same forwarder (a read omits the default scope l2fwder): nothing leaves the port.
        self.assertIn("configure bridge port 1/1/5/11/1/1/1 vlan-id 10 qos priority:3", result["commands"])
        self.assertFalse([c for c in result["commands"] if "no vlan-id" in c])

    def test_isam_bridges_merged_refuses_another_l2fwder_for_the_pvid(self):
        self._facts(self.UNI_PORT)
        for change in ({"pvid": 10}, {}):
            set_module_args(
                dict(
                    config={"port": [{"port": "1/1/5/11/1/1/1", **change, "vlan_id": [{"id": "10", "l2fwder_vlan": "711"}]}]},
                    state="merged",
                    _ansible_check_mode=True,
                ),
                ignore_provider_arg,
            )
            if change:
                result = self.execute_module(failed=True)
                self.assertIn("VLAN 10 is the PVID", result["msg"])

    def test_isam_bridges_merged_sends_commands_through_edit_config(self):
        self.get_resource_connection_facts.return_value.get.return_value = ""
        set_module_args(
            dict(
                config={
                    "port": [{
                        "port": "1/1/8/1",
                        "vlan_id": [{
                            "id": "10",
                            "tag": "single-tagged",
                            "l2fwder_vlan": "710",
                            "vlan_scope": "local",
                        }],
                    }]
                },
                state="merged",
            ),
            ignore_provider_arg,
        )
        result = self.execute_module(changed=True)
        # One transaction per command, in order (partial-execution reporting).
        calls = self.get_resource_connection.return_value.edit_config.call_args_list
        assert [call.kwargs["candidate"] for call in calls] == [[command] for command in result["commands"]]

    def test_isam_bridges_bootstraps_service_vlans_with_requested_pvid(self):
        class FakeFactsConn:
            def get(self, command):
                return ""

        self.get_resource_connection_facts.return_value = FakeFactsConn()
        # Both aliases must bootstrap VLAN 99 and the PVID in the same request.
        for mapping_field in ("l2fwder_vlan", "network_vlan"):
            with self.subTest(mapping_field=mapping_field):
                set_module_args(
                    dict(
                        config={
                            "port": [{
                                "port": "1/1/8/1",
                                "pvid": 99,
                                "vlan_id": [
                                    {"id": "10", "tag": "single-tagged", mapping_field: "710", "vlan_scope": "local"},
                                    {"id": "99"},
                                ],
                            }]
                        },
                        state="merged",
                    ),
                    ignore_provider_arg,
                )
                commands = self.execute_module(changed=True)["commands"]
                prefix = "configure bridge port 1/1/8/1"
                self.assertLess(commands.index(prefix + " vlan-id 99"), commands.index(prefix + " pvid 99"))
                self.assertLess(
                    commands.index(prefix + " pvid 99"),
                    commands.index(prefix + " vlan-id 10 tag single-tagged l2fwder-vlan 710 vlan-scope local"),
                )

    def test_isam_bridges_parsed_network_vlan(self):
        set_module_args(
            dict(
                running_config="\n".join([
                    "configure bridge port 1/1/8/1 vlan-id 10 network-vlan 410",
                    "configure bridge port 1/1/8/1 vlan-id 10 l2fwder-vlan 410",
                ]),
                state="parsed",
            ),
            ignore_provider_arg,
        )
        result = self.execute_module(changed=False)
        self.assertEqual(result["parsed"]["port"][0]["vlan_id"][0]["id"], "10")
        self.assertEqual(
            result["parsed"]["port"][0]["vlan_id"][0]["l2fwder_vlan"], "410"
        )
        self.assertNotIn("network_vlan", result["parsed"]["port"][0]["vlan_id"][0])

    def test_isam_bridges_parsed_legacy_vlan_scope(self):
        set_module_args(
            dict(
                running_config=(
                    "configure bridge port 1/1/8/1 vlan-id 10 tag single-tagged "
                    "l2fwder-vlan 410 vlan-scope network"
                ),
                state="parsed",
            ),
            ignore_provider_arg,
        )
        result = self.execute_module(changed=False)
        vlan = result["parsed"]["port"][0]["vlan_id"][0]
        self.assertEqual(vlan["id"], "10")
        self.assertEqual(vlan["l2fwder_vlan"], "410")
        # "network" is an obsolete alternative replaced by "l2fwder".
        self.assertEqual(vlan["vlan_scope"], "l2fwder")

    def test_isam_bridges_deleted_vlan_preserves_vlan_siblings(self):
        class FakeConn:
            def get(self, cmd):
                return "\n".join([
                    "configure bridge port 1/1/8/1",
                    "configure bridge port 1/1/8/1 pvid 10",
                    "configure bridge port 1/1/8/1 vlan-id 10 tag untagged",
                    "configure bridge port 1/1/8/1 vlan-id 20 network-vlan 410",
                    "configure bridge port 1/1/8/2 vlan-id 30 tag single-tagged",
                ])

        self.get_resource_connection_facts.return_value = FakeConn()
        set_module_args(
            dict(
                state="deleted",
                config={
                    "port": [{
                        "port": "1/1/8/1",
                        "vlan_id": [{"id": "10"}],
                    }]
                },
            ),
            ignore_provider_arg,
        )
        result = self.execute_module(changed=True)
        self.assertEqual(
            result["commands"],
            ["configure bridge port 1/1/8/1 no vlan-id 10"],
        )
        self.assertFalse(any("vlan-id 20" in command for command in result["commands"]))
        self.assertFalse(any("1/1/8/2" in command for command in result["commands"]))

    def test_isam_bridges_deleted_pvid_preserves_vlan_siblings(self):
        class FakeConn:
            def get(self, cmd):
                return "\n".join([
                    "configure bridge port 1/1/8/1",
                    "configure bridge port 1/1/8/1 pvid 10",
                    "configure bridge port 1/1/8/1 vlan-id 10 tag untagged",
                    "configure bridge port 1/1/8/1 vlan-id 20 network-vlan 410",
                ])

        self.get_resource_connection_facts.return_value = FakeConn()
        set_module_args(
            dict(
                state="deleted",
                config={"port": [{"port": "1/1/8/1", "pvid": 10}]},
            ),
            ignore_provider_arg,
        )
        result = self.execute_module(changed=True)
        self.assertEqual(
            result["commands"],
            ["configure bridge port 1/1/8/1 no pvid"],
        )
        self.assertFalse(any("vlan-id" in command for command in result["commands"]))


# -- TPID table entries (ONT lifecycle lab test 2026-11-28) ------------------------------------

from .module_runner import run_module  # noqa: E402

_TPID = ("configure bridge port 1/1/5/10/1/1/1 no mac-learn-off max-unicast-mac 5\n"
         "configure bridge port 1/1/5/10/1/1/1 vlan-tpid0 0 no tpid\n"
         "configure bridge port 1/1/5/10/1/1/1 vlan-tpid1 1 no tpid\n"
         "configure bridge port 1/1/5/10/1/1/1 vlan-id 99\nconfigure bridge port 1/1/5/10/1/1/1 pvid 99\n")


def test_default_tpid_entries_are_no_configuration(monkeypatch):
    result = run_module(monkeypatch, "isam_bridges", {"state": "parsed", "running_config": _TPID})
    (port,) = result["parsed"]["port"]
    assert not [key for key in port if "tpid" in key], port
    assert port["max_unicast_mac"] == 5 and port["pvid"] == 99
    assert not result["_warnings"]


def test_a_set_tpid_is_reported_not_turned_into_a_field(monkeypatch):
    text = _TPID.replace("vlan-tpid1 1 no tpid", "vlan-tpid1 1 tpid 2")
    result = run_module(monkeypatch, "isam_bridges", {"state": "parsed", "running_config": text})
    (port,) = result["parsed"]["port"]
    assert not [key for key in port if "tpid" in key], port
    assert any("vlan-tpid1 sets a TPID" in warning for warning in result["_warnings"]), result["_warnings"]


def test_a_vlan_moved_to_another_l2fwder_warns_that_its_vlan_port_configuration_goes(monkeypatch):
    text = ("configure bridge port 1/1/5/11/1/1/1 vlan-id 99\nconfigure bridge port 1/1/5/11/1/1/1 pvid 99\n"
            "configure bridge port 1/1/5/11/1/1/1 vlan-id 20 tag single-tagged l2fwder-vlan 720 vlan-scope local\n")
    config = {"port": [{"port": "1/1/5/11/1/1/1", "vlan_id": [{"id": "20", "l2fwder_vlan": "721"}]}]}
    result = run_module(monkeypatch, "isam_bridges", {"state": "merged", "config": config}, text)
    assert "configure bridge port 1/1/5/11/1/1/1 no vlan-id 20" in result["commands"]
    assert any("VLAN 20 leaves and joins" in w and "not recreated" in w for w in result["_warnings"]), result["_warnings"]
    same = run_module(monkeypatch, "isam_bridges", {"state": "merged", "config": {"port": [
        {"port": "1/1/5/11/1/1/1", "vlan_id": [{"id": "20", "l2fwder_vlan": "720"}]}]}}, text)
    assert not [w for w in same["_warnings"] if "leaves and joins" in w]
