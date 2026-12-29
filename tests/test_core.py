"""Tests for the pure core. Run with: python3 -m unittest"""

from __future__ import annotations

import math
import struct
import unittest
from pathlib import Path

from media_player import colors, layout, media, ring, timing, view
from media_player.layout import Target
from media_player.media import Kind


def paths(*names: str) -> tuple[Path, ...]:
    return tuple(Path("/m") / name for name in names)


class MediaTests(unittest.TestCase):
    def test_kind_ignores_case(self) -> None:
        self.assertIs(media.guess_kind(Path("A.FLAC")), Kind.AUDIO)
        self.assertIs(media.guess_kind(Path("b.Mkv")), Kind.VIDEO)
        self.assertIs(media.guess_kind(Path("noext")), Kind.NONE)

    def test_numbers_sort_like_people_expect(self) -> None:
        self.assertEqual(
            media.in_order(paths("10.mp3", "2.mp3", "b.mp3", "1.mp3")),
            paths("1.mp3", "2.mp3", "10.mp3", "b.mp3"),
        )

    def test_odd_names_sort_without_error(self) -> None:
        self.assertEqual(len(media.in_order(paths("²x.mp3", "2x.mp3", "٣.mp3", "é.mp3"))), 4)

    def test_songs_continue_but_videos_stop(self) -> None:
        folder = paths("1.mp3", "2.mp3", "a.mp4", "b.mkv", "notes.txt")
        songs = media.queue_from_one(folder[1], folder)
        self.assertEqual((songs.paths, songs.index, songs.continues), (folder[:2], 1, True))
        films = media.queue_from_one(folder[2], folder)
        self.assertEqual((films.paths, films.continues), (folder[2:4], False))

    def test_unknown_extension_plays_alone(self) -> None:
        odd = paths("thing.xyz")[0]
        self.assertEqual(media.queue_from_one(odd, paths("1.mp3")).paths, (odd,))

    def test_step_stops_at_both_ends(self) -> None:
        queue = media.queue_from_many(paths("a.mp3", "b.mp3"))
        assert queue is not None
        self.assertIsNone(media.step(queue, -1))
        moved = media.step(queue, 1)
        assert moved is not None
        self.assertEqual((moved.index, queue.index), (1, 0))
        self.assertIsNone(media.step(moved, 1))
        self.assertIsNone(media.queue_from_many(()))

    def test_cover_art_is_not_video(self) -> None:
        song = media.read_tracks(({"type": "video", "albumart": True}, {"type": "audio"}))
        self.assertEqual((song.kind, song.has_cover), (Kind.AUDIO, True))
        film = media.read_tracks(({"type": "video", "albumart": False}, {"type": "sub"}))
        self.assertEqual((film.kind, film.has_subtitles), (Kind.VIDEO, True))
        self.assertIs(media.read_tracks(()).kind, Kind.NONE)


class TimingTests(unittest.TestCase):
    def test_format(self) -> None:
        shown = [timing.format_time(value) for value in (-3, 0, 65.9, 3600, 3725)]
        self.assertEqual(shown, ["0:00", "0:00", "1:05", "1:00:00", "1:02:05"])

    def test_position_moves_only_while_running(self) -> None:
        self.assertAlmostEqual(timing.position_now(10, 100, 100.2, 60, True), 10.2)
        self.assertEqual(timing.position_now(10, 100, 100.2, 60, False), 10)
        self.assertEqual(timing.position_now(59.9, 100, 109, 60, True), 60)

    def test_ease_arrives(self) -> None:
        value = 0.0
        for _ in range(200):
            value = timing.ease(value, 1.0, 0.016, 10)
        self.assertEqual(value, 1.0)

    def test_only_long_unfinished_files_are_remembered(self) -> None:
        self.assertTrue(timing.should_remember(1800, 7200))
        self.assertFalse(timing.should_remember(100, 200))
        self.assertFalse(timing.should_remember(7100, 7200))
        self.assertFalse(timing.should_remember(5, 7200))


class RingTests(unittest.TestCase):
    def test_decode_scales_to_one_and_drops_negatives(self) -> None:
        self.assertEqual(ring.decode_loudness(struct.pack("<3h", 100, -5, 50) + b"x"), (1, 0, 0.5))
        self.assertEqual(ring.decode_loudness(b""), ())
        self.assertEqual(ring.decode_loudness(b"\0\0\0\0"), (0.0, 0.0))

    def test_bars_always_match_count_and_range(self) -> None:
        for size in (0, 1, 7, 120, 5000):
            heights = ring.bars(tuple(abs(math.sin(i)) for i in range(size)), 120)
            self.assertEqual(len(heights), 120)
            self.assertTrue(all(0 <= height <= 1.0001 for height in heights))

    def test_fraction_goes_clockwise_from_the_top(self) -> None:
        points = [(0, -1), (1, 0), (0, 1), (-1, 0)]
        found = [ring.fraction_at(*point) for point in points]
        for got, want in zip(found, (0, 0.25, 0.5, 0.75)):
            self.assertAlmostEqual(got, want)

    def test_drag_does_not_wrap(self) -> None:
        self.assertEqual(ring.drag_fraction(0.98, 0.02), 1.0)
        self.assertEqual(ring.drag_fraction(0.02, 0.98), 0.0)
        self.assertEqual(ring.drag_fraction(0.4, 0.6), 0.6)

    def test_ripple_is_strongest_at_the_playhead(self) -> None:
        extra = ring.ripple(tuple(1.0 for _ in range(1000)), 5.0, 120, 0.5)
        self.assertEqual(max(extra), extra[60])


class ColorTests(unittest.TestCase):
    def test_white_is_readable_on_every_backdrop(self) -> None:
        shades = [colors.backdrop(hue / 60, sat / 4) for hue in range(60) for sat in range(5)]
        for shade in (*shades, colors.HOME, colors.BROKEN):
            self.assertGreaterEqual(colors.contrast_with_white(shade), colors.READABLE_CONTRAST)

    def test_same_name_same_color(self) -> None:
        self.assertEqual(colors.from_name("a.mp3"), colors.from_name("a.mp3"))
        colors.from_name("\udcff.mp3")

    def test_picture_color_follows_the_picture(self) -> None:
        blue = colors.from_picture([colors.Rgb(0.1, 0.2, 0.9)] * 9 + [colors.Rgb(1, 1, 1)] * 9)
        self.assertEqual(max(blue), blue.blue)
        grey = colors.from_picture([colors.Rgb(0.5, 0.5, 0.5)] * 9)
        self.assertLess(max(grey) - min(grey), 0.1)
        colors.from_picture([])


class ViewTests(unittest.TestCase):
    def setUp(self) -> None:
        queue = media.queue_from_many(paths("a.mp4"))
        assert queue is not None
        self.fresh = view.opened(view.View(volume=30, ended=True, failed=True), queue, 5.0)

    def test_new_file_keeps_volume_and_forgets_the_rest(self) -> None:
        self.assertEqual(self.fresh.volume, 30)
        self.assertIs(self.fresh.kind, Kind.VIDEO)
        self.assertTrue(view.is_running(self.fresh))
        self.assertFalse(view.is_running(view.View()))

    def test_reports_update_a_copy(self) -> None:
        after = view.reported(self.fresh, "time-pos", 7.5, 9.0)
        self.assertEqual((after.position, after.measured_at), (7.5, 9.0))
        self.assertEqual(self.fresh.position, 0.0)

    def test_missing_values_change_nothing(self) -> None:
        for name in ("time-pos", "duration", "volume", "track-list", "something-else"):
            self.assertEqual(view.reported(self.fresh, name, None, 9.0), self.fresh)

    def test_engine_overrules_the_file_name(self) -> None:
        tracks = [{"type": "audio"}, "junk"]
        self.assertIs(view.reported(self.fresh, "track-list", tracks, 9.0).kind, Kind.AUDIO)

    def test_ending_stops(self) -> None:
        self.assertFalse(view.is_running(view.reported(self.fresh, "eof-reached", True, 9.0)))


class LayoutTests(unittest.TestCase):
    def test_controls_never_overlap_or_leave_the_window(self) -> None:
        for kind in Kind:
            for width in range(240, 2000, 37):
                for subtitles in (False, True):
                    found = layout.arrange(width, 600, kind, subtitles)
                    row = sorted(
                        (box for t, box in found.boxes.items() if t is not Target.TIMELINE),
                        key=lambda box: box.x,
                    )
                    for left, right in zip(row, row[1:]):
                        self.assertLessEqual(left.x + left.width, right.x + 0.01, (kind, width))
                    for box in row:
                        self.assertGreaterEqual(box.x, 0)
                        self.assertLessEqual(box.x + box.width, width)

    def test_targets(self) -> None:
        song = layout.arrange(800, 600, Kind.AUDIO, False)
        self.assertIs(layout.target_at(song, 400, 300), Target.DISC)
        self.assertIs(layout.target_at(song, 400, 300 - song.ring_outer * 0.85), Target.RING)
        self.assertIs(layout.target_at(song, 5, 5), Target.BACKDROP)
        film = layout.arrange(800, 600, Kind.VIDEO, False)
        self.assertIs(layout.target_at(film, 400, 600 - 62 - 20), Target.TIMELINE)
        self.assertIs(layout.target_at(film, 100, 100), Target.BACKDROP)


if __name__ == "__main__":
    unittest.main()
