import unittest

from gerenciador.kernel import Process
from gerenciador.spending import spent


def reading(*processes):
    """(pid, ppid, contador) ou (pid, ppid, contador, início)."""
    return {
        pid: Process(pid, ppid, start[0] if start else pid, "x", 1000, ticks, 0, 0, None, "")
        for pid, ppid, ticks, *start in processes
    }


def ticks(p):
    return p.cpu_ticks


class SpentTest(unittest.TestCase):
    def test_child_that_lived_between_readings_counts_for_its_parent(self):
        self.assertEqual(spent(reading((10, 1, 5)), reading((10, 1, 45)), ticks), {10: 40})

    def test_new_process_counts_from_the_start(self):
        self.assertEqual(spent(reading((10, 1, 5)), reading((10, 1, 5), (11, 10, 30)), ticks), {10: 0, 11: 30})

    def test_child_already_counted_is_not_counted_again(self):
        # O filho tinha 100, gastou mais 7 e terminou: o pai recebe 107.
        before = reading((10, 1, 5), (11, 10, 100))
        self.assertEqual(spent(before, reading((10, 1, 112)), ticks), {10: 7})

    def test_whole_branch_that_ended(self):
        before = reading((10, 1, 0), (11, 10, 20), (12, 11, 300))
        self.assertEqual(spent(before, reading((10, 1, 325)), ticks), {10: 5})

    def test_reused_pid_is_another_process(self):
        before = reading((10, 1, 0), (11, 10, 500, 7))
        self.assertEqual(spent(before, reading((10, 1, 500), (11, 10, 3, 99)), ticks), {10: 0, 11: 3})

    def test_child_whose_time_never_reached_the_parent(self):
        before = reading((10, 1, 5), (11, 10, 100))
        self.assertEqual(spent(before, reading((10, 1, 6)), ticks), {10: 0})
