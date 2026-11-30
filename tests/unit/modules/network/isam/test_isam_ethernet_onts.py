from textwrap import dedent

from ansible_collections.nokia.isam.plugins.modules import isam_ethernet_onts
from ansible_collections.nokia.isam.tests.unit.compat.mock import patch

from .isam_module import TestIsamModule, set_module_args


ignore_provider_arg = True


class TestIsamEthernetOntsModule(TestIsamModule):
    module = isam_ethernet_onts

    def setUp(self):
        super(TestIsamEthernetOntsModule, self).setUp()

        self.mock_get_resource_connection = patch(
            "ansible_collections.ansible.netcommon.plugins.module_utils.network.common.rm_base.resource_module_base.get_resource_connection",
        )
        self.get_resource_connection = self.mock_get_resource_connection.start()

        self.mock_get_config = patch(
            "ansible_collections.nokia.isam.plugins.module_utils.network.isam.facts.ethernet_onts.ethernet_onts.Ethernet_ontsFacts.get_config"
        )
        self.get_config = self.mock_get_config.start()

        self.mock_get_resource_connection_config = patch(
            "ansible_collections.ansible.netcommon.plugins.module_utils.network.common.cfg.base.get_resource_connection",
        )
        self.get_resource_connection_config = self.mock_get_resource_connection_config.start()

        self.mock_get_resource_connection_facts = patch(
            "ansible_collections.ansible.netcommon.plugins.module_utils.network.common.facts.facts.get_resource_connection",
        )
        self.get_resource_connection_facts = self.mock_get_resource_connection_facts.start()

    def tearDown(self):
        super(TestIsamEthernetOntsModule, self).tearDown()
        self.mock_get_resource_connection.stop()
        self.mock_get_config.stop()
        self.mock_get_resource_connection_config.stop()
        self.mock_get_resource_connection_facts.stop()

    def test_isam_ethernet_onts_parsed(self):
        set_module_args(
            dict(
                running_config=dedent(
                    '''
                    configure ethernet ont 1/1/1/1/1/1/1 cust-info "Customer port 1"
                    configure ethernet ont 1/1/1/1/1/1/1 auto-detect auto
                    configure ethernet ont 1/1/1/1/1/1/1 admin-state up
                    '''
                ),
                state="parsed",
            ),
            ignore_provider_arg,
        )

        result = self.execute_module(changed=False)
        self.assertEqual(result["parsed"][0]["uni_idx"], "1/1/1/1/1/1/1")
        self.assertEqual(result["parsed"][0]["cust_info"], "Customer port 1")
        self.assertEqual(result["parsed"][0]["auto_detect"], "auto")
        self.assertEqual(result["parsed"][0]["admin_state"], "up")

    def test_isam_ethernet_onts_gathered_nested(self):
        self.get_config.return_value = dedent(
            '''
            configure ethernet
              ont 1/1/1/1/1/1/1
                cust-info "Customer port 1"
                auto-detect auto
                admin-state up
              exit
            exit
            '''
        )
        set_module_args(dict(state="gathered"), ignore_provider_arg)

        result = self.execute_module(changed=False)
        self.assertEqual(result["gathered"][0]["uni_idx"], "1/1/1/1/1/1/1")
        self.assertEqual(result["gathered"][0]["cust_info"], "Customer port 1")
        self.assertEqual(result["gathered"][0]["auto_detect"], "auto")
        self.assertEqual(result["gathered"][0]["admin_state"], "up")

    def test_isam_ethernet_onts_parses_packed_flat_fields(self):
        set_module_args(
            dict(
                running_config=(
                    'configure ethernet ont 1/1/1/1/1/1/1 cust-info "Customer port 1" '
                    "auto-detect auto power-control enable pse-class 3 "
                    "pse-pw-priority high pwr-override disable lpt-mode enabled admin-state up"
                ),
                state="parsed",
            ),
            ignore_provider_arg,
        )
        result = self.execute_module(changed=False)
        entry = result["parsed"][0]
        self.assertEqual(entry["cust_info"], "Customer port 1")
        self.assertEqual(entry["power_control"], "enable")
        self.assertEqual(entry["pse_class"], "3")
        self.assertEqual(entry["pse_pw_priority"], "high")
        self.assertEqual(entry["pwr_override"], "disable")
        self.assertEqual(entry["lpt_mode"], "enabled")

    def test_isam_ethernet_onts_rendered(self):
        set_module_args(
            dict(
                config=[
                    dict(
                        uni_idx="1/1/1/1/1/1/1",
                        cust_info="Customer port 1",
                        auto_detect="auto",
                        power_control="enable",
                        pse_class="3",
                        pse_pw_priority="high",
                        pwr_override="disable",
                        lpt_mode="enabled",
                        admin_state="up",
                    )
                ],
                state="rendered",
            ),
            ignore_provider_arg,
        )

        result = self.execute_module(changed=False)
        self.assertEqual(
            result["rendered"],
            [
                'configure ethernet ont 1/1/1/1/1/1/1 cust-info "Customer port 1" auto-detect auto power-control enable pse-class 3 pse-pw-priority high pwr-override disable lpt-mode enabled admin-state up'
            ],
        )

    def test_isam_ethernet_onts_deleted_preserves_ont_siblings(self):
        self.get_config.return_value = dedent(
            """
            configure ethernet
              ont 1/1/1/1/1/1/1
                admin-state up
              exit
              ont 1/1/1/1/1/1/2
                admin-state up
              exit
            exit
            """
        )
        set_module_args(
            dict(
                config=[{"uni_idx": "1/1/1/1/1/1/1"}],
                state="deleted",
            ),
            ignore_provider_arg,
        )
        # An identity resets that UNI only (lab ISAM: before, nothing was reset).
        result = self.execute_module(changed=True)
        self.assertEqual(result["commands"], ["configure ethernet ont 1/1/1/1/1/1/1 no admin-state"])

    def test_isam_ethernet_onts_merged_idempotent(self):
        self.get_config.return_value = dedent(
            '''
            configure ethernet ont 1/1/1/1/1/1/1 cust-info "Customer port 1"
            configure ethernet ont 1/1/1/1/1/1/1 auto-detect auto
            configure ethernet ont 1/1/1/1/1/1/1 admin-state up
            '''
        )
        set_module_args(
            dict(
                config=[
                    dict(
                        uni_idx="1/1/1/1/1/1/1",
                        cust_info="Customer port 1",
                        auto_detect="auto",
                        admin_state="up",
                    )
                ],
                state="merged",
            ),
            ignore_provider_arg,
        )

        result = self.execute_module(changed=False)
        self.assertEqual(result["commands"], [])


def test_admin_state_down_is_the_unprinted_default(monkeypatch):
    """A UNI read without an admin-state line is down (lab 2026-11-30)."""
    from .module_runner import run_module
    down = "configure ethernet ont 1/1/1/1/1/1/1 auto-detect auto\n"
    up = down + "configure ethernet ont 1/1/1/1/1/1/1 admin-state up\n"
    request = {"state": "merged", "config": [{"uni_idx": "1/1/1/1/1/1/1", "admin_state": "down"}]}
    assert run_module(monkeypatch, "isam_ethernet_onts", request, down)["commands"] == []
    assert run_module(monkeypatch, "isam_ethernet_onts", request, up)["commands"] == [
        "configure ethernet ont 1/1/1/1/1/1/1 admin-state down"]
    # rendered stays as given
    rendered = run_module(monkeypatch, "isam_ethernet_onts", dict(request, state="rendered"))
    assert rendered["rendered"] == ["configure ethernet ont 1/1/1/1/1/1/1 admin-state down"]
    # replaced to down: nothing for a UNI already down
    replaced = run_module(monkeypatch, "isam_ethernet_onts", dict(request, state="replaced", config=[
        {"uni_idx": "1/1/1/1/1/1/1", "auto_detect": "auto", "admin_state": "down"}]), down)
    assert replaced["commands"] == []
