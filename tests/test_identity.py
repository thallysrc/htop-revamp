import unittest

from gerenciador.identity import Catalog, Entry, app_unit, container_id, identify
from gerenciador.kernel import Process, parse_stat
from gerenciador.model import Group

APP = "/user.slice/user-1000.slice/user@1000.service/app.slice/"
ID = "ab" * 32

CATALOG = Catalog(
    [
        Entry("com.google.Chrome", "Google Chrome", False, "/opt/google/chrome/google-chrome"),
        Entry("google-chrome", "Google Chrome", True, "/opt/google/chrome/google-chrome"),
        Entry("spotify", "Spotify", True, "/usr/share/spotify/spotify"),
        Entry("code", "VS Code", True, "/usr/share/code/code"),
        Entry("org.gnome.Terminal", "Terminal", True, "/usr/bin/gnome-terminal"),
        Entry("vim", "Vim", True, "/usr/bin/vim.basic", terminal=True),
        Entry("clipper", "clipper", True, "/usr/bin/clipper"),
        Entry("reminders", "Lembretes", False, "/usr/libexec/reminders"),
        Entry("script", "Script", True, "/usr/bin/python3.13"),
    ]
)


class Machine:
    def __init__(self):
        self.processes = {}
        self.paths = {}

    def run(self, pid, comm, cgroup, ppid=1, path="", uid=1000):
        self.processes[pid] = Process(pid, ppid, pid, comm, uid, 0, 0, 0, 0, cgroup)
        self.paths[pid] = path

    def who(self):
        return identify(self.processes, CATALOG, lambda p: self.paths[p.pid])


class IdentifyTest(unittest.TestCase):
    def setUp(self):
        self.m = Machine()
        self.m.run(20, "gnome-shell", "/user.slice/x/session.slice/org.gnome.Shell@wayland.service", path="/usr/bin/gnome-shell")
        self.m.run(21, "gnome-session-b", APP + "gnome-session-manager@gnome.service", path="/usr/libexec/gnome-session-binary")

    def test_two_groups_of_the_same_launch_are_one_app(self):
        self.m.run(100, "chrome", APP + "app-com.google.Chrome-100.scope", 20, "/opt/google/chrome/chrome")
        self.m.run(101, "crashpad", APP + "app-gnome-google\\x2dchrome-100.scope", 1, "/opt/google/chrome/crashpad")
        who = self.m.who()
        self.assertEqual(who[100], who[101])
        self.assertEqual((who[100].name, who[100].group, who[100].entry_id), ("Google Chrome", Group.OPEN, "google-chrome"))

    def test_unknown_group_takes_the_name_of_its_sibling(self):
        self.m.run(200, "spotify", APP + "app-org.chromium.Chromium-200.scope", 20, "/snap/x/spotify")
        self.m.run(201, "spotify", APP + "app-gnome-spotify-200.scope", 200, "/snap/x/spotify")
        self.assertEqual(self.m.who()[200].name, "Spotify")

    def test_commands_in_the_terminal_belong_to_the_terminal(self):
        self.m.run(300, "gnome-terminal-", APP + "app-org.gnome.Terminal.slice/gnome-terminal-server.service", 1, "/usr/libexec/gnome-terminal-server")
        self.m.run(301, "bash", APP + "app-org.gnome.Terminal.slice/vte-spawn-1.scope", 300, "/usr/bin/bash")
        self.m.run(302, "vim", APP + "vte-spawn-1.scope", 301, "/usr/bin/vim.basic")
        self.m.run(303, "python3", APP + "vte-spawn-1.scope", 301, "/usr/bin/python3.13")
        who = self.m.who()
        self.assertEqual({who[p].name for p in (300, 301, 302, 303)}, {"Terminal"})

    def test_app_opened_from_the_terminal_keeps_its_own_name(self):
        self.m.run(300, "gnome-terminal-", APP + "app-org.gnome.Terminal.slice/gnome-terminal-server.service", 1)
        self.m.run(310, "code", APP + "vte-spawn-1.scope", 300, "/usr/share/code/code")
        self.m.run(311, "node", APP + "vte-spawn-1.scope", 310, "/usr/bin/node")
        who = self.m.who()
        self.assertEqual((who[310].name, who[311].name), ("VS Code", "VS Code"))

    def test_autostarted_app_is_background(self):
        self.m.run(400, "clipper", APP + "app-gnome-clipper-400.scope", 21, "/usr/bin/clipper")
        self.assertEqual(self.m.who()[400].group, Group.BACKGROUND)

    def test_pieces_of_the_desktop_are_linux(self):
        self.m.run(500, "reminders", APP + "app-gnome-reminders-500.scope", 21, "/usr/libexec/reminders")
        self.m.run(501, "ssh-agent", APP + "ssh-agent.service", 1, "")
        self.m.run(502, "cupsd", "/system.slice/cups.service", 1, "", uid=0)
        who = self.m.who()
        self.assertEqual({who[p].group for p in (20, 21, 500, 501, 502)}, {Group.LINUX})

    def test_containers_belong_to_docker(self):
        self.m.run(600, "postgres", f"/system.slice/docker-{ID}.scope", 1, uid=999)
        self.m.run(601, "dockerd", "/system.slice/docker.service", 1, uid=0)
        who = self.m.who()
        self.assertEqual((who[600].key, who[601].key), ("docker", "docker"))

    def test_own_service_is_named_after_its_unit(self):
        self.m.run(700, "python3", APP + "meu-robo.service", 1, "/usr/bin/python3.13")
        found = self.m.who()[700]
        self.assertEqual((found.name, found.group), ("meu-robo", Group.BACKGROUND))

    def test_parent_loop_does_not_hang(self):
        self.m.run(800, "a", APP + "x.scope", 801, "/home/u/a")
        self.m.run(801, "b", APP + "x.scope", 800, "/home/u/b")
        self.assertEqual(len(self.m.who()), 4)


class ParsingTest(unittest.TestCase):
    def test_unit_names(self):
        cases = {
            "app-gnome-google\\x2dchrome-3216.scope": ("google-chrome", "3216"),
            "app-flatpak-org.mozilla.firefox-99.scope": ("org.mozilla.firefox", "99"),
            "app-org.kde.kate@0a1b.service": ("org.kde.kate", "0a1b"),
            "app-clipper@autostart.service": ("clipper", "autostart"),
            "dbus-:1.17-org.gnome.Nautilus@0.service": ("org.gnome.Nautilus", "dbus-:1.17-org.gnome.Nautilus@0.service"),
        }
        for unit, expected in cases.items():
            with self.subTest(unit):
                found = app_unit(APP + unit)
                self.assertEqual((found.app_ids[0], found.launch), expected)
        self.assertIsNone(app_unit("/system.slice/cups.service"))

    def test_container_in_both_cgroup_drivers(self):
        self.assertEqual(container_id(f"/system.slice/docker-{ID}.scope/init"), ID)
        self.assertEqual(container_id(f"/docker/{ID}"), ID)
        self.assertIsNone(container_id("/system.slice/docker.service"))

    def test_process_name_with_parentheses(self):
        name, rest = parse_stat("42 (a) b (c)) S 1 42")
        self.assertEqual((name, rest[:2]), ("a) b (c)", ["S", "1"]))


if __name__ == "__main__":
    unittest.main()
