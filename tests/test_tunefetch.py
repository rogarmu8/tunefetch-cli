"""Offline unit tests: python3 -m unittest discover -s tests"""
import argparse
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from tunefetch import cli, config, pipeline, setup_wizard, slskd_local, store  # noqa: E402
from tunefetch.metadata import same_track  # noqa: E402
from tunefetch.resolve import clean_title, clean_url, split_artist_title  # noqa: E402
from tunefetch.soulseek import queries_for, rank  # noqa: E402


def resp(user, *files, free=True):
    return {"username": user, "hasFreeUploadSlot": free, "queueLength": 0, "uploadSpeed": 1000,
            "files": [{"filename": f, "size": 8_000_000, "length": ln, "bitRate": br, "extension": f.rsplit(".", 1)[1]}
                      for f, ln, br in files]}


class Booleans(unittest.TestCase):
    def test_values(self):
        for v in ("true", "True", "1", "yes", "on"):
            self.assertTrue(cli.boolean(v))
        for v in ("false", "0", "no", "off"):
            self.assertFalse(cli.boolean(v))
        with self.assertRaises(argparse.ArgumentTypeError):
            cli.boolean("tru")

    def test_flags(self):
        p = cli.fetch_parser()
        a = p.parse_args(["--title", "x"])
        self.assertTrue(a.extend_metadata)
        self.assertTrue(a.youtube_fallback)
        self.assertFalse(a.force)
        a = p.parse_args(["--title", "x", "--extend-metadata=false", "--force", "--youtube-fallback", "no"])
        self.assertFalse(a.extend_metadata)
        self.assertTrue(a.force)
        self.assertFalse(a.youtube_fallback)


class Parsing(unittest.TestCase):
    def test_clean_title(self):
        self.assertEqual(clean_title("mercromina club rmx **FREE DL**"), "mercromina club rmx")
        self.assertEqual(clean_title("Song (Official Video) [HD]"), "Song")
        self.assertEqual(clean_title("Para No Verte + (Videoclip Oficial)"), "Para No Verte +")
        self.assertEqual(clean_title("Track (X Remix)"), "Track (X Remix)")

    def test_split(self):
        self.assertEqual(split_artist_title("Heatzy & Mahesh - Raw Tang"), ("Heatzy & Mahesh", "Raw Tang"))
        self.assertEqual(split_artist_title("Innerbloom", "RÜFÜS DU SOL - Topic"), ("RÜFÜS DU SOL", "Innerbloom"))

    def test_clean_url(self):
        self.assertEqual(clean_url("https://soundcloud.com/a/b?in=x/sets/y&si=1&utm_source=c"),
                         "https://soundcloud.com/a/b")
        self.assertEqual(clean_url("https://www.youtube.com/watch?v=abc&si=zz&t=3"),
                         "https://www.youtube.com/watch?v=abc")


class Matching(unittest.TestCase):
    def test_queries(self):
        q = queries_for("Noise Mafia, PETERBLUE & Tokischa", "Miami Remix (Vice City)")
        self.assertEqual(q[0], "Noise Mafia Miami Remix")
        q = queries_for("Mercromina Club", "La Nasa Siempre Manda Cohetes (Juan Figura Remix)")
        self.assertIn("Juan Figura La Nasa Siempre Manda Cohetes", q)
        self.assertEqual(len(q), len(set(q)))
        self.assertEqual(queries_for("A", "B", "custom")[0], "custom")

    def test_rank_prefers_flac_and_filters(self):
        r = [resp("u1", ("Music\\Artist - Song.mp3", 200, 320)),
             resp("u2", ("Music\\Artist - Song.flac", 201, 900)),
             resp("u3", ("Music\\Artist - Song (Live).flac", 200, 900)),
             resp("u4", ("Music\\Artist - Song.flac", 300, 900)),
             resp("u5", ("Music\\Other - Song.flac", 200, 900))]
        c = rank(r, "Artist", "Song", duration=200)
        self.assertEqual([x["username"] for x in c], ["u2", "u1", "u3"])  # u4 wrong length, u5 wrong artist
        self.assertTrue(c[-1]["version_mismatch"])

    def test_same_track(self):
        self.assertTrue(same_track("Space 92", "Dimension", 228, "Space 92", "Dimension", 230))
        self.assertFalse(same_track("Space 92", "Dimension", 228, "Space 92", "Dimension (Remix)", 228))
        self.assertFalse(same_track("Space 92", "Dimension", 228, "Space 92", "Dimension", 300))


class QueueAndFailures(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ.update(QUEUE_FILE=os.path.join(self.tmp.name, "q.jsonl"),
                          DOWNLOADS_LOG=os.path.join(self.tmp.name, "downloads.log"),
                          OUTPUT_DIR=os.path.join(self.tmp.name, "music"))
        config.load()

    def tearDown(self):
        for k in ("QUEUE_FILE", "DOWNLOADS_LOG", "OUTPUT_DIR"):
            os.environ.pop(k)
        self.tmp.cleanup()

    def test_queue_flow(self):
        new, n = store.queue_add(["a", "b"])
        self.assertEqual(([i["id"] for i in new], n), ([1, 2], 2))
        item, left = store.queue_next()
        self.assertEqual((item["request"], left), ("a", 1))
        self.assertEqual(store.queue_next()[0]["request"], "a")  # unfinished item is handed back first
        store.queue_done(1)
        self.assertEqual([i["id"] for i in store.queue_list(all_items=True)], [2])  # closed: removed
        self.assertEqual(store.queue_next()[0]["request"], "b")
        store.queue_done(2, failed=True, note="x")
        self.assertIsNone(store.queue_next()[0])
        self.assertEqual(store.queue_list(all_items=True), [])  # failed ones leave too
        self.assertEqual(store.queue_add(["c"])[0][0]["id"], 3)  # ids never repeat, even on an empty queue

    def test_downloads_log(self):
        store.log_download(True, "Daft Punk", "One More Time", "soulseek - flac")
        store.log_download(False, "A", "B | C", "not found on soulseek; youtube: x")
        with open(config.S.downloads_log) as f:
            first = f.readline()
        self.assertTrue(first.startswith("OK     | Daft Punk - One More Time | soulseek - flac | "))
        rows = store.read_downloads()
        self.assertEqual([(r["result"], r["track"]) for r in rows], [("OK", "Daft Punk - One More Time"),
                                                                      ("FAILED", "A - B / C")])
        self.assertEqual(len(store.read_downloads(limit=1)), 1)

    def test_origin_quality(self):
        oq = pipeline.origin_quality
        self.assertEqual(oq({"from": "soulseek:u", "file": "/m/x.flac", "bitrate": 900}), "soulseek - flac")
        self.assertEqual(oq({"from": "soulseek:u", "file": "/m/x.mp3", "bitrate": 320}), "soulseek - mp3 320k")
        self.assertEqual(oq({"from": "https://www.youtube.com/watch?v=1", "file": "/m/x.mp3", "codec": "mp3",
                             "bitrate": 320}), "youtube - mp3 320k")
        self.assertEqual(oq({"from": "https://soundcloud.com/a/b", "file": "/m/x.opus", "codec": "opus",
                             "bitrate": 128}), "soundcloud - opus 128k")

    def test_still_missing(self):
        store.log_download(False, "A", "T", "not found")
        store.log_download(False, "B", "U", "failed")
        self.assertEqual([r["track"] for r in store.still_missing()], ["A - T", "B - U"])
        store.log_download(True, "a", "t", "soulseek - flac")  # downloaded later: no longer missing
        self.assertEqual([r["track"] for r in store.still_missing()], ["B - U"])

    def test_tracks_for_text(self):
        a = cli.fetch_parser().parse_args(["Heatzy & Mahesh - Raw Tang"])
        _, t = pipeline.tracks_for(a)
        self.assertEqual((t[0]["artist"], t[0]["title"]), ("Heatzy & Mahesh", "Raw Tang"))
        a = cli.fetch_parser().parse_args(["--url", "https://soundcloud.com/x/y?si=1", "--artist", "A", "--title", "T"])
        fake = {"kind": "track", "tracks": [{"artist": "x", "title": "y", "duration_s": 210}]}
        with mock.patch.object(pipeline, "resolve", return_value=fake):
            _, t = pipeline.tracks_for(a)
        self.assertEqual(t[0]["source_url"], "https://soundcloud.com/x/y")
        self.assertEqual(t[0]["duration"], 210)  # corrected names keep the link's length check
        with mock.patch.object(pipeline, "resolve", side_effect=RuntimeError("offline")):
            _, t = pipeline.tracks_for(a)
        self.assertIsNone(t[0]["duration"])

    def test_exists_short_circuits(self):
        os.makedirs(config.S.output_dir)
        open(os.path.join(config.S.output_dir, "A - T.flac"), "w").close()
        a = cli.fetch_parser().parse_args(["--artist", "A", "--title", "t"])  # case-insensitive
        res, code = pipeline.fetch(a)
        self.assertEqual((res["status"], code), ("exists", 0))


if __name__ == "__main__":
    unittest.main()


class Config(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cwd = os.getcwd()
        self.env = dict(os.environ)
        os.environ.pop("TUNEFETCH_CONFIG", None)
        os.environ["XDG_CONFIG_HOME"] = os.path.join(self.tmp.name, "cfg")
        os.environ["XDG_DATA_HOME"] = os.path.join(self.tmp.name, "data")
        os.chdir(self.tmp.name)

    def tearDown(self):
        os.chdir(self.cwd)
        os.environ.clear()
        os.environ.update(self.env)
        self.tmp.cleanup()

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def test_foreign_dotenv_is_ignored(self):
        user = config.user_config_path()
        self.write(user, "OUTPUT_DIR=/x/music\n")
        self.write(os.path.join(self.tmp.name, ".env"), "DATABASE_URL=postgres://\n")
        self.assertEqual(config.load().config_file, user)
        self.write(os.path.join(self.tmp.name, ".env"), "SOULSEEK_USERNAME=me\n")
        self.assertEqual(config.load().config_file, os.path.join(self.tmp.name, ".env"))

    def test_quoted_values_round_trip(self):
        path = os.path.join(self.tmp.name, "c.env")
        values = {"P1": 'p #w "x', "P2": "it's a #pw", "P3": "plain", "P4": "with space", "P5": "both ' and \" #"}
        self.write(path, "".join(f"{k}={setup_wizard.quote(v)}\n" for k, v in values.items()) + "A=b # note\n")
        vals = config._read_env(path)
        self.assertEqual(vals["A"], "b")
        for k, v in values.items():
            self.assertEqual(vals[k], v)

    def test_managed_settings(self):
        self.write(config.user_config_path(), "SLSKD_MANAGED=true\nSLSKD_URL=http://127.0.0.1:5031\n")
        S = config.load()
        self.assertTrue(S.slskd_managed)
        self.assertEqual(slskd_local.port(), 5031)
        self.assertTrue(slskd_local.paths()["bin"].startswith(os.path.join(self.tmp.name, "data", "tunefetch")))

    def test_share_setting(self):
        self.assertTrue(config.load().share)  # on by default
        self.write(config.user_config_path(), "SOULSEEK_SHARE=false\n")
        self.assertFalse(config.load().share)

    def test_setup_needs_credentials_without_terminal(self):
        os.environ.pop("SOULSEEK_USERNAME", None)
        os.environ.pop("SOULSEEK_PASSWORD", None)
        config.load()
        a = argparse.Namespace(soulseek_user=None, soulseek_pass=None, music_dir=None, yes=True)
        res, code = setup_wizard.run(a)
        self.assertEqual(code, 1)
        self.assertFalse(os.path.exists(config.user_config_path()))


class FolderTemplate(unittest.TestCase):
    def test_split(self):
        self.assertEqual(config.split_template("/m/music"), ("/m/music", None))
        self.assertEqual(config.split_template("/m/music/%G/%A"), ("/m/music", "/m/music/%G/%A"))
        self.assertEqual(config.split_template("/m/%DD-%MM-%YY/x"), ("/m", "/m/%DD-%MM-%YY/x"))

    def test_fill(self):
        when = time.mktime((2026, 3, 7, 12, 0, 0, 0, 0, -1))
        f = config.folder_for
        self.assertEqual(f("/m/%DD-%MM-%YY", when=when), "/m/07-03-26")
        self.assertEqual(f("/m/%YYYY/%MM", when=when), "/m/2026/03")
        self.assertEqual(f("/m/%G/%A", "AC/DC", "Hip-Hop/Rap"), "/m/Hip-Hop/AC_DC")
        self.assertEqual(f("/m/%G", genre="House;Techno;Electro"), "/m/House")
        self.assertEqual(f("/m/%G/%A", "", None), "/m/UNTAGGED/Unknown Artist")

    def test_existing_file_searches_subfolders(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "Electro", "Daft Punk"))
            open(os.path.join(d, "Electro", "Daft Punk", "Daft Punk - One More Time.flac"), "w").close()
            config.S.output_dir, config.S.output_template = d, os.path.join(d, "%G", "%A")
            self.assertTrue(pipeline.existing_file("daft punk - one more time").endswith(".flac"))
            config.S.output_template = None  # plain folder: only the folder itself
            self.assertIsNone(pipeline.existing_file("Daft Punk - One More Time"))
