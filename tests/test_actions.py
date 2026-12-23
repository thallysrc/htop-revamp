import subprocess
import unittest
from unittest import mock

from gerenciador import actions, kernel
from gerenciador.model import App, Group, ProcessRef, Usage


def as_app(*processes):
    return App("t", "t", Group.OPEN, Usage(), processes=processes)


class ActionsTest(unittest.TestCase):
    def setUp(self):
        self.child = subprocess.Popen(["sleep", "60"])
        self.addCleanup(self.child.wait)
        self.addCleanup(self.child.kill)
        self.ref = ProcessRef(self.child.pid, kernel.start_of(self.child.pid), False)

    def test_close(self):
        self.assertTrue(actions.alive([self.ref]))
        self.assertEqual(actions.close(as_app(self.ref)), 0)
        self.assertEqual(self.child.wait(5), -15)
        self.assertFalse(actions.alive([self.ref]))

    def test_kill(self):
        actions.kill(as_app(self.ref))
        self.assertEqual(self.child.wait(5), -9)

    def test_reused_pid_is_left_alone(self):
        other = ProcessRef(self.child.pid, self.ref.start - 1, False)
        actions.kill(as_app(other))
        with self.assertRaises(subprocess.TimeoutExpired):
            self.child.wait(0.3)

    def test_closing_spares_helpers(self):
        helper = ProcessRef(self.child.pid, self.ref.start, True)
        gone = ProcessRef(2**22 - 1, 1, False)
        actions.close(as_app(gone, helper))
        with self.assertRaises(subprocess.TimeoutExpired):
            self.child.wait(0.3)

    def test_permission_is_reported(self):
        with mock.patch("signal.pidfd_send_signal", side_effect=PermissionError):
            self.assertEqual(actions.close(as_app(self.ref)), 1)


if __name__ == "__main__":
    unittest.main()
