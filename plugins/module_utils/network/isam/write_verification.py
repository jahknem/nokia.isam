# -*- coding: utf-8 -*-
# GNU General Public License v3.0+
# (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""Write verification: does the configuration read back after a write match the request?

The ISAM has no candidate configuration and no commit/confirm, so a write cannot be
checked or rolled back by the device. What the collection can do is compare: after
sending commands, netcommon's ResourceModule already reads the configuration back
(``after``, read like ``before``: some families only the named instances). This mixin compares
the request with that read, with the module's own comparison: it generates the
commands again, against ``after`` instead of ``before``.

* No command left: the device holds what was asked for (``verified: true``). A second
  run of the same task would send nothing.
* Commands left (``verified: false``): exactly what still differs, as the CLI commands
  the module would send for it (``remaining_commands``). For a deletion that is the
  removal of an instance that is still there; for a create or an edit, the values the
  device does not have as requested (including values the device normalizes
  differently, i.e. a task that is not idempotent).

The comparison uses the same state semantics as the write (merged, replaced, overridden,
deleted), the same defaults, identities and removal forms; there is no second
definition of "equal" to keep in sync with the families. It never sends anything and
never fails the module: the write has happened, and a failure would hide its result.
A caller that wants a failed task uses ``failed_when: not result.verification.verified``.

Reported only when commands were sent (not in check mode, not for offline renders).
``verified: null`` with a ``message`` when the comparison could not be made (the
family refuses the request against the new state, e.g. a mandatory option for an
instance that has disappeared); the message is then the family's own refusal message,
the same text that would fail the task, and may name the refused command.

Nothing is rolled back: undoing a write is another write, built from ``before`` and
checked like any other change.
"""
from __future__ import absolute_import, division, print_function

__metaclass__ = type

from copy import deepcopy

WRITE_STATES = ("merged", "replaced", "overridden", "deleted")


class _Refused(Exception):
    """The family refused the request during the comparison (fail_json)."""


class WriteVerification(object):
    """Mixin for config classes: adds ``verification`` to the result of a write.

    Place it before netcommon's ResourceModule in the bases. A family whose ``have``
    is not the facts as read (e.g. keyed by name in ``__init__``) overrides
    ``verification_have`` with the same transformation.
    """

    def verification_have(self, after):
        """``after`` in the form ``generate_commands`` expects as ``have``."""
        return after

    @property
    def result(self):
        result = super(WriteVerification, self).result  # type: ignore[misc]  # a mixin: the next base has it
        if self._verifies(result):
            result["verification"] = self.verify_write(result["after"])
        return result

    def _verifies(self, result):
        module = self._module
        return (self.state in WRITE_STATES and not module.check_mode and self.changed and "after" in result
                and not (module.params or {}).get("running_config"))

    def verify_write(self, after):
        """{verified, remaining_commands} or {verified: None, message} (see the module doc)."""
        if not callable(getattr(self, "generate_commands", None)):
            return {"verified": None, "message": "%s cannot compare a write" % self.__class__.__name__}
        module = self._module
        saved = dict(vars(self))
        refused = []

        def refuse(**kwargs):
            refused.append(kwargs.get("msg") or "refused")
            raise _Refused()

        # The comparison must not report, fail or warn on behalf of the module.
        own = dict((name, vars(module)[name]) for name in ("fail_json", "warn") if name in vars(module))
        module.fail_json, module.warn = refuse, (lambda *args, **kwargs: None)
        try:
            self.want = deepcopy(self.want)
            self.have = self.verification_have(deepcopy(after))
            self.commands = []
            self.generate_commands()
            compact = getattr(self, "_compact", None)
            if compact:
                compact()
            remaining = list(self.commands)
        except _Refused:
            return {"verified": None, "message": "The comparison with the state read after writing was refused: %s"
                    % refused[0]}
        except Exception as exc:  # the write happened; never let the comparison hide it
            return {"verified": None, "message": "The comparison with the state read after writing failed: %s"
                    % exc.__class__.__name__}
        finally:
            for name in ("fail_json", "warn"):
                vars(module).pop(name, None)
            vars(module).update(own)
            vars(self).clear()
            vars(self).update(saved)
        return {"verified": not remaining, "remaining_commands": remaining}
