#
# (c) 2022 Red Hat Inc.
#
# This file is part of Ansible
#
# Ansible is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# Ansible is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with Ansible.  If not, see <http://www.gnu.org/licenses/>.
#

from __future__ import absolute_import, division, print_function
import re


__metaclass__ = type

DOCUMENTATION = """
author: Ansible Networking Team
cliconf: isam
short_description: Example bare minimum cliconf plugin
description:
- This is a cliconf plugin that implements the bare minimum necessary for a new
  device to be supported by the cli_command plugin. Notably this does not do
  anything for cli_config support.
version_added: 0.0.0
options:
  isam_exact_prompt_reads:
    description:
    - Read commands (C(info ...), C(show ...)) sent while the session is at the top-level
      prompt end as soon as that exact prompt line (C(<system>:<user>>#)) arrives,
      instead of waiting I(persistent_buffer_read_timeout) after every reply.
    - That wait guards against the generic prompt pattern matching inside the output;
      the exact line cannot. All other commands, and every command while the CLI is in
      a configuration context (for example after a write left one), keep the
      connection's settings.
    - Not used when I(terminal_stdout_re) is set for the connection.
    type: boolean
    default: true
    version_added: 1.2.1
    vars:
    - name: ansible_isam_exact_prompt_reads
"""
#import debugpy
import json

from ansible_collections.ansible.netcommon.plugins.module_utils.network.common.utils import to_list
from ansible.plugins.cliconf import CliconfBase
from ansible_collections.ansible.netcommon.plugins.module_utils.network.common.config import (
    NetworkConfig,
    dumps,
)


_READ_COMMANDS = ("info ", "show ")
# The top-level prompt as network_cli reports it: 'user>#' from the generic terminal
# pattern, '<system>:user>#' from the exact one below. Context prompts
# ('user>configure>qos#') do not match.
_TOP_PROMPT = re.compile(r"^(?:[^\s>#]*:)?([\w.-]+)>#$")


class Cliconf(CliconfBase):
    def _exact_prompt_options(self, command):
        """Connection options for one read that ends at the exact top-level prompt line.

        None (no change) unless: a read command; enabled; no user prompt pattern; the
        session's last prompt is the top-level one of the login user (a configuration
        context or any other prompt keeps the connection's settings). The pattern only
        matches '<system>:<user>>#' at the start of a line: output lines never begin so,
        hence the post-prompt wait (persistent_buffer_read_timeout) is not needed.
        """
        if not isinstance(command, str) or not command.startswith(_READ_COMMANDS):
            return None
        try:
            if not self.get_option("isam_exact_prompt_reads"):
                return None
        except (KeyError, AttributeError):
            pass  # options not loaded: the documented default applies
        connection = getattr(self, "_connection", None)
        if connection is None:
            return None
        try:
            if connection.get_option("terminal_stdout_re"):
                return None
            user = connection.get_option("remote_user")
            prompt = connection.get_prompt()
        except Exception:
            return None
        if isinstance(prompt, bytes):
            prompt = prompt.decode("utf-8", "replace")
        match = _TOP_PROMPT.match((prompt or "").strip())
        # Only the login user's prompt: a '>#' inside earlier output can never be taken
        # for the prompt (that would wait for a line that does not come).
        if not match or not user or match.group(1) != user:
            return None
        # After a line break, never at the start of the searched text: paramiko searches only
        # the reply's last 256 bytes, whose start can fall inside a line. A command's prompt
        # always follows the echo line. Not anchored at the end: the device can print an
        # alarm message right after the prompt, which must not leave the read waiting.
        # Any prompt of the login user, also a context prompt: a read command can leave the
        # CLI in a context ('show pon interface' is incomplete and answers with
        # '<system>:<user>>show>pon>interface#'); waiting for the top-level prompt there
        # left the read waiting until the command timeout (1.2.1).
        pattern = r"(?<=[\r\n])[^\s>#]*" + re.escape(user + ">") + r"[^\r\n#]*#"
        return {"terminal_stdout_re": [{"pattern": pattern}], "persistent_buffer_read_timeout": 0.0}

    def _send_with_options(self, options, **kwargs):
        connection = self._connection
        saved = dict((name, connection.get_option(name)) for name in options)
        for name, value in options.items():
            connection.set_option(name, value)
        try:
            return self.send_command(**kwargs)
        finally:
            for name, value in saved.items():
                connection.set_option(name, value)

    def __init__(self, *args, **kwargs):
        super(Cliconf, self).__init__(*args, **kwargs)
        self._device_info = {}

    # These two methods will need to be implemented to support cli_config,
    # which is going to be fairly specific to your device.
    def get_config(self, source='running', flags=None, format=None):
        """Retrieves the specified configuration from the device

        This method will retrieve the configuration specified by source and
        return it to the caller as a string.  Subsequent calls to this method
        will retrieve a new configuration from the device

        :param source: The configuration source to return from the device.
            This argument accepts either `running` or `startup` as valid values.

        :param flags: For devices that support configuration filtering, this
            keyword argument is used to filter the returned configuration.
            The use of this keyword argument is device dependent adn will be
            silently ignored on devices that do not support it.

        :param format: For devices that support fetching different configuration
            format, this keyword argument is used to specify the format in which
            configuration is to be retrieved.

        :return: The device configuration as specified by the source argument.
        """
        if source not in ("running"):
            raise ValueError(
                "fetching configuration from {source} is not supported" % source,
            )
        if not flags:
            flags = []
        cmd = "info configure flat"
        cmd += " ".join(to_list(flags))
        return self.send_command(cmd)

    def edit_config(self, candidate=None, commit=True, replace=None, diff=False, comment=None):
        """Loads the candidate configuration into the network device

        This method will load the specified candidate config into the device
        and merge with the current configuration unless replace is set to
        True.  If the device does not support config replace an errors
        is returned.

        :param candidate: The configuration to load into the device and merge
            with the current running configuration

        :param commit: Boolean value that indicates if the device candidate
            configuration should be  pushed in the running configuration or discarded.

        :param replace: If the value is True/False it indicates if running configuration should be completely
                        replace by candidate configuration. If can also take configuration file path as value,
                        the file in this case should be present on the remote host in the mentioned path as a
                        prerequisite.
        :param comment: Commit comment provided it is supported by remote host
        :return: Returns a json string with contains configuration applied on remote host, the returned
                 response on executing configuration commands and platform relevant data.
               {
                   "diff": "",
                   "response": [],
                   "request": []
               }

        """
        resp = {}
        operations = self.get_device_operations()
        self.check_edit_config_capability(
            operations,
            candidate,
            commit,
            replace,
            comment,
        )
        result = []
        request = []

        if commit:
            for line in to_list(candidate):
                if not isinstance(line, str):
                    raise ValueError("candidate configuration is not a string")
                if line.startswith(("configure ", "admin ")):
                    # ISAM retains nested CLI context between commands. Both the
                    # configure and the admin hierarchies are absolute paths from the
                    # root, so reset to the root before each resource-manager command
                    # and each operational action command.
                    self.send_command("exit all")
                # if not line.endswith('\n'):
                #     line += '\n'
                result.append(self.send_command(line))
                request.append(line)
        resp["request"] = request
        resp["response"] = result
        return resp
    
    def get_diff(
        self,
        candidate=None,
        running=None,
        diff_match=None,
        diff_ignore_lines=None,
        path=None,
        diff_replace=None,
    ):
        """
        Generate diff between candidate and running configuration. If the
        remote host supports onbox diff capabilities ie. supports_onbox_diff in that case
        candidate and running configurations are not required to be passed as argument.
        In case if onbox diff capability is not supported candidate argument is mandatory
        and running argument is optional.
        :param candidate: The configuration which is expected to be present on remote host.
        :param running: The base configuration which is used to generate diff.
        :param diff_match: Instructs how to match the candidate configuration with current device configuration
                      Valid values are 'line', 'strict', 'exact', 'none'.
                      'line' - commands are matched line by line
                      'strict' - command lines are matched with respect to position
                      'exact' - command lines must be an equal match
                      'none' - will not compare the candidate configuration with the running configuration
        :param diff_ignore_lines: Use this argument to specify one or more lines that should be
                                  ignored during the diff.  This is used for lines in the configuration
                                  that are automatically updated by the system.  This argument takes
                                  a list of regular expressions or exact line matches.
        :param path: The ordered set of parents that uniquely identify the section or hierarchy
                     the commands should be checked against.  If the parents argument
                     is omitted, the commands are checked against the set of top
                    level or global commands.
        :param diff_replace: Instructs on the way to perform the configuration on the device.
                        If the replace argument is set to I(line) then the modified lines are
                        pushed to the device in configuration mode.  If the replace argument is
                        set to I(block) then the entire command block is pushed to the device in
                        configuration mode if any line is not correct.
        :return: Configuration and/or banner diff in json format.
               {
                   'config_diff': ''
               }
        """
        diff = {}
        device_operations = self.get_device_operations()
        option_values = self.get_option_values()

        if candidate is None and device_operations["supports_generate_diff"]:
            raise ValueError("candidate configuration is required to generate diff")

        if diff_match not in option_values["diff_match"]:
            raise ValueError(
                "'match' value %s in invalid, valid values are %s" 
                % (diff_match, ", ".join(option_values["diff_match"])),
            )
        
        if diff_replace not in option_values["diff_replace"]:
            raise ValueError(
                "'replace' value %s in invalid, valid values are %s"
                % (diff_replace, ", ".join(option_values["diff_replace"])),
            )

        # prepare candidate configuration
        candidate_obj = NetworkConfig(indent=2)
        candidate_obj.load(candidate)

        if running and diff_match != "none" and diff_replace != "config":
            # running configuration
            running_obj = NetworkConfig(indent=2, contents=running, ignore_lines=diff_ignore_lines)
            configdiffobjs = candidate_obj.difference(
                running_obj,
                path=path,
                match=diff_match,
                replace=diff_replace,
            )

        else:
            configdiffobjs = candidate_obj.items

        diff["config_diff"] = dumps(configdiffobjs, "commands") if configdiffobjs else ""
        return diff


    def get(self, command=None, prompt=None, answer=None, sendonly=False, newline=True, output=None, check_all=False):
        """Execute specified command on remote device
        This method will retrieve the specified data and
        return it to the caller as a string.
        :param command: command in string format to be executed on remote device
        :param prompt: the expected prompt generated by executing command, this can
                       be a string or a list of strings
        :param answer: the string to respond to the prompt with
        :param sendonly: bool to disable waiting for response, default is false
        :param newline: bool to indicate if newline should be added at end of answer or not
        :param output: For devices that support fetching command output in different
                       format, this keyword argument is used to specify the output in which
                        response is to be retrieved.
        :param check_all: Bool value to indicate if all the values in prompt sequence should be matched or any one of
                          given prompt.
        :return: The output from the device after executing the command
        """
        options = None if (prompt or answer or sendonly) else self._exact_prompt_options(command)
        if options:
            return self._send_with_options(options, command=command, newline=newline, check_all=check_all)
        return self.send_command(
            command=command,
            prompt=prompt,
            answer=answer,
            sendonly=sendonly,
            newline=newline,
            check_all=check_all,
        )

    def get_isam_rpc(self):
        return ['get_config',
                'edit_config',
                'get_capabilities',
                'get',
            ]

    def get_device_info(self):
        """
            'device_info': {
            'network_os': <str>,
            'network_os_version': <str>,
            'network_os_model': <str>,
            'network_os_hostname': <str>,
            'network_os_image': <str>,
            'network_os_platform': <str>,
        },"""
        # Asked once per connection (every task's get_capabilities): two short reads.
        # 'show equipment slot nt-a' (0.34 s on ISAM-HOST-01) instead of the whole slot table
        # filtered on the device (0.59 s), same row; no 'show equipment slot nt-a detail'
        # (1.04 s), whose serial number was read but never returned.
        if not self._device_info:
            device_info = dict()
            device_info['network_os'] = 'isam'
            device_info['network_os_platform'] = 'Nokia 7330'
            nt_a = self.get("show equipment slot nt-a")
            match = re.search(r"^\s*nt-a\s+(\S+)", nt_a or "", re.M)
            device_info['network_os_model'] = match.group(1) if match else None

            show_software_mngt_text = self.get("show software-mngt version etsi detail")
            match = re.search(r"isam-release\s*:\s*(\S+)", show_software_mngt_text or "")
            device_info['network_os_version'] = match.group(1) if match else None

            self._device_info = device_info

        return self._device_info

    def get_device_operations(self):
        return {
            "supports_diff_replace": True,
            "supports_commit": False,
            "supports_rollback": False,
            "supports_defaults": False,
            "supports_onbox_diff": False,
            "supports_commit_comment": False,
            "supports_multiline_delimiter": False,
            "supports_diff_match": True,
            "supports_diff_ignore_lines": False,
            "supports_generate_diff": True,
            "supports_replace": False,
        }

    def get_option_values(self):
        return {
            "format": ["text"],
            "diff_match": ["line", "strict", "exact", "none"],
            "diff_replace": ["line", "block"],
            "output": [],
        }

    def get_capabilities(self):
        """Returns the basic capabilities of the network device
        This method will provide some basic facts about the device and
        what capabilities it has to modify the configuration.  The minimum
        return from this method takes the following format.
        eg:
            {

                'rpc': [list of supported rpcs],
                'network_api': <str>,            # the name of the transport
                'device_info': {
                    'network_os': <str>,
                    'network_os_version': <str>,
                    'network_os_model': <str>,
                    'network_os_hostname': <str>,
                    'network_os_image': <str>,
                    'network_os_platform': <str>,
                },
                'device_operations': {
                    'supports_diff_replace': <bool>,       # identify if config should be merged or replaced is supported
                    'supports_commit': <bool>,             # identify if commit is supported by device or not
                    'supports_rollback': <bool>,           # identify if rollback is supported or not
                    'supports_defaults': <bool>,           # identify if fetching running config with default is supported
                    'supports_commit_comment': <bool>,     # identify if adding comment to commit is supported of not
                    'supports_onbox_diff: <bool>,          # identify if on box diff capability is supported or not
                    'supports_generate_diff: <bool>,       # identify if diff capability is supported within plugin
                    'supports_multiline_delimiter: <bool>, # identify if multiline demiliter is supported within config
                    'supports_diff_match: <bool>,          # identify if match is supported
                    'supports_diff_ignore_lines: <bool>,   # identify if ignore line in diff is supported
                    'supports_config_replace': <bool>,     # identify if running config replace with candidate config is supported
                    'supports_admin': <bool>,              # identify if admin configure mode is supported or not
                    'supports_commit_label': <bool>,       # identify if commit label is supported or not
                }
                'format': [list of supported configuration format],
                'diff_match': [list of supported match values],
                'diff_replace': [list of supported replace values],
                'output': [list of supported command output format]
            }
        :return: capability as json string
        """

        # Without device commands: netcommon asks for the capabilities whenever a module opens
        # its connection (get_resource_connection), and nothing reads device_info from them.
        # The full device_info (three show commands) stays available through get_device_info().
        result = {
            'rpc': self.get_isam_rpc(),
            'network_api': 'cliconf',
            'device_info': self._device_info or {'network_os': 'isam', 'network_os_platform': 'Nokia 7330'},
            'device_operations': self.get_device_operations(),
            'format': ["flat", "text"],
            'diff_match': [],
            'diff_replace': [],
            'output': ["flat", "hierarchical","xml"],
        }
        return json.dumps(result)
