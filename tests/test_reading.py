import unittest

from gerenciador.model import App, Group, Snapshot, Usage, Waits
from gerenciador.reading import (
    GB, MB, OTHERS, Resource, changes, duration, nice_top, percent, rate, size, verdict, view,
)


def app(name, group=Group.OPEN, **usage):
    return App(f"app:{name}", name, group, Usage(**usage))


def snap(at, *apps, ram=8 * GB, cpu=20.0, disk=0.0, waits=Waits()):
    return Snapshot(at=at, total=Usage(cpu, ram, 0, disk), ram_size=16 * GB, waits=waits, apps=apps)


class FormatTest(unittest.TestCase):
    def test_numbers_in_portuguese(self):
        self.assertEqual(size(5.2 * GB), "5,2 GB")
        self.assertEqual(size(604 * MB), "604 MB")
        self.assertEqual(size(1010 * MB), "1,0 GB")
        self.assertEqual(size(0), "0 MB")
        self.assertEqual(size(10), "< 1 MB")
        self.assertEqual(rate(13.2 * MB), "13,2 MB/s")
        self.assertEqual(rate(148 * MB), "148 MB/s")
        self.assertEqual(rate(0), "Sem uso")
        self.assertEqual([percent(v) for v in (0, 0.04, 0.5, 26.4)], ["0%", "0%", "0,5%", "26%"])
        self.assertEqual([duration(v) for v in (5, 125, 11520, 90000)], ["menos de 1 minuto", "2 min", "3 h 12 min", "1 dia"])

    def test_scale_is_round_and_never_below_the_data(self):
        for value in (0, 3 * MB, 13 * MB, 95 * MB, 950 * MB):
            top = nice_top(value, MB)
            self.assertGreaterEqual(top, value)
            self.assertEqual(top / MB, int(top / MB))


class VerdictTest(unittest.TestCase):
    def test_calm(self):
        self.assertFalse(verdict([snap(0, app("Chrome", ram=GB))]).alert)

    def test_full_memory_names_the_biggest_app_but_not_linux(self):
        apps = (app("Chrome", ram=5 * GB), app("Núcleo", Group.LINUX, ram=6 * GB))
        found = verdict([snap(0, *apps, ram=14 * GB)])
        self.assertEqual(found.title, "A memória está quase cheia")
        self.assertIn("Chrome, com 5,0 GB", found.text)

    def test_waiting_for_memory_counts_even_with_room_left(self):
        self.assertTrue(verdict([snap(0, waits=Waits(memory=15))]).alert)

    def test_one_cpu_peak_is_not_an_alert(self):
        calm = [snap(t, cpu=10) for t in range(4)]
        self.assertFalse(verdict([*calm, snap(5, cpu=100)]).alert)
        self.assertTrue(verdict([snap(t, app("Jogo", cpu=90), cpu=95) for t in range(5)]).alert)

    def test_a_busy_moment_is_not_called_idle(self):
        found = verdict([*(snap(t, cpu=10) for t in range(4)), snap(5, app("Compilador", cpu=80), cpu=91)])
        self.assertEqual(found.title, "O processador está trabalhando")
        self.assertIn("Compilador, com 80%", found.text)
        self.assertFalse(found.alert)

    def test_kernel_without_waits(self):
        self.assertFalse(verdict([snap(0, waits=None)]).alert)


class ChangesTest(unittest.TestCase):
    def test_nothing_new(self):
        self.assertEqual(changes([snap(t, app("Chrome", ram=GB)) for t in range(0, 60, 2)]), [])
        self.assertEqual(changes([snap(0)]), [])

    def test_memory_jump_points_to_the_moment_it_happened(self):
        history = [snap(t, app("Chrome", ram=(3 if t < 20 else 4) * GB)) for t in range(0, 60, 2)]
        found = changes(history)
        self.assertEqual([(c.who, c.ago) for c in found], [("Chrome", 38)])
        self.assertIn("mais 1,0 GB", found[0].what)

    def test_burst_must_stand_out(self):
        steady = [snap(t, app("Jogo", cpu=60)) for t in range(0, 60, 2)]
        self.assertEqual(changes(steady), [])
        burst = [snap(t, app("VS Code", cpu=18 if t == 40 else 2)) for t in range(0, 60, 2)]
        self.assertEqual([(c.ago, c.resource) for c in changes(burst)], [(18, Resource.CPU)])

    def test_opened_and_closed(self):
        history = [
            snap(t, *([app("A")] if t < 10 else []), *([app("B")] if t >= 30 else []))
            for t in range(0, 60, 2)
        ]
        self.assertEqual([(c.who, c.what, c.ago) for c in changes(history)], [("B", "foi aberto.", 28), ("A", "foi fechado.", 50)])


class ViewTest(unittest.TestCase):
    def test_series_add_up_to_the_total(self):
        apps = [app(n, ram=r * GB) for n, r in (("A", 3), ("B", 2), ("C", 1), ("D", 0.5))]
        v = view([snap(t, *apps, ram=9 * GB) for t in range(3)], Resource.MEMORY)
        self.assertEqual([s.name for s in v.series], ["A", "B", "C", "Todos os outros"])
        self.assertEqual(v.series[-1].key, OTHERS)
        for i, total in enumerate(v.totals):
            self.assertAlmostEqual(sum(s.values[i] for s in v.series), total)

    def test_every_resource_works_with_a_single_sample(self):
        for resource in Resource:
            with self.subTest(resource):
                self.assertTrue(view([snap(0)], resource).title)


if __name__ == "__main__":
    unittest.main()
