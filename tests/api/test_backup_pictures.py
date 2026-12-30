"""Protects: (b) the picture, the art name and the comparison a client reads for a backup.

A client draws a backup of art from its listing and two routes, so what they say about an
image, a video and a record that was edited is a promise.
"""

from __future__ import annotations

import io

from PIL import Image

from common.backups import media as media_files
from tests.api.test_backups import OLD, BackupsCase


class BackupPictureTests(BackupsCase):
    def art(self, folder, name: str, color: str, size: tuple[int, int]) -> None:
        target = folder / "medias" / name
        target.parent.mkdir(exist_ok=True)
        Image.new("RGB", size, color).save(target)

    def keep_art(self, folder, name: str, reason: str = "replace"):
        return media_files.keep(
            self.config / "backups", "id-" + folder.name, folder / "medias" / name,
            f"medias/{name}", reason)

    def test_a_backed_up_image_says_which_art_it_was_and_serves_a_small_picture(self) -> None:
        folder = self.game()
        self.art(folder, "bg.png", "red", (640, 480))
        kept = self.keep_art(folder, "bg.png")
        self.art(folder, "bg.png", "blue", (320, 200))

        one = next(item for item in self.listing() if item["path"] == str(kept))
        self.assertEqual((one["shows"], one["media_kind"], one["media_label"]),
                         ("image", "backglass", "Backglass"))
        small = self.client.get(f"/backups/{one['id']}/file", params={"size": 256})
        self.assertEqual(small.status_code, 200)
        self.assertEqual(small.headers["content-type"], "image/webp")
        self.assertLessEqual(max(Image.open(io.BytesIO(small.content)).size), 256)
        whole = self.client.get(f"/backups/{one['id']}/file")
        self.assertEqual(Image.open(io.BytesIO(whole.content)).size, (640, 480))

    def test_what_is_there_now_is_served_as_it_is_and_has_none_once_removed(self) -> None:
        folder = self.game()
        self.art(folder, "bg.png", "red", (640, 480))
        kept = self.keep_art(folder, "bg.png")
        self.art(folder, "bg.png", "blue", (320, 200))
        copy_id = self.id_of(kept)

        now = self.client.get(f"/backups/{copy_id}/now")
        self.assertEqual(Image.open(io.BytesIO(now.content)).size, (320, 200))

        (folder / "medias" / "bg.png").unlink()
        self.assertEqual(self.client.get(f"/backups/{copy_id}/now").status_code, 404)

    def test_a_comparison_gives_the_size_of_the_backup_and_of_what_is_there_now(self) -> None:
        folder = self.game()
        self.art(folder, "bg.png", "red", (640, 480))
        kept = self.keep_art(folder, "bg.png")
        self.art(folder, "bg.png", "blue", (320, 200))

        said = self.client.get(f"/backups/{self.id_of(kept)}/compare").json()

        self.assertEqual((said["backup"]["width"], said["backup"]["height"]), (640, 480))
        self.assertEqual((said["current"]["width"], said["current"]["height"]), (320, 200))
        self.assertFalse(said["same"])

    def test_a_backup_of_what_is_there_now_says_it_is_the_same(self) -> None:
        folder = self.game()
        self.art(folder, "bg.png", "red", (64, 48))
        kept = self.keep_art(folder, "bg.png")

        self.assertTrue(self.client.get(f"/backups/{self.id_of(kept)}/compare").json()["same"])

    def test_a_game_info_backup_lists_only_the_keys_that_differ(self) -> None:
        folder = self.game()
        kept = self.kept(folder, OLD,
                         info={"Info": {"Title": "was", "Year": "1992"}, "Gone": "x"})
        (folder / f"{folder.name}.info").write_text(
            '{"Info": {"Title": "is", "Year": "1992"}}', encoding="utf-8")

        said = self.client.get(f"/backups/{self.id_of(kept)}/compare").json()

        self.assertEqual(
            sorted((one["key"], one["backup"], one["now"]) for one in said["changes"]),
            [("Gone", "x", ""), ("Info.Title", "was", "is")])

    def test_only_art_has_a_picture(self) -> None:
        folder = self.game()
        kept = self.kept(folder, OLD)

        self.assertEqual(self.client.get(f"/backups/{self.id_of(kept)}/file").status_code, 404)
