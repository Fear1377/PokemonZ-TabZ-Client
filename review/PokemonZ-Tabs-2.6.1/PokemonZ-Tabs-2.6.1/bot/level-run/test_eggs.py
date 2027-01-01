import json, tempfile, unittest
from pathlib import Path
from PIL import Image
import eggs


class EggDropped(unittest.TestCase):
    def setUp(self):
        self.told = []
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.addCleanup(eggs.listen, None)
        self.start()

    def start(self):
        eggs.listen(lambda event, **fields: self.told.append((event, fields["species"])), self.folder.name)

    def show(self, *rows, at=(4, 460)):
        import tabs_io
        tabs_io.annotate(Image.new("RGB", (960, 608)), [(*at, "\r\n".join(rows))], True, 0)

    def test_each_egg_is_told_once_with_its_species(self):
        self.show("You gained 1,204 exp!")
        self.show("You gained 1,204 exp!", "You found a Larvitar Egg!")
        self.show("You gained 1,204 exp!", "You found a Larvitar Egg!")
        self.assertEqual(self.told, [("egg dropped", "Larvitar")])
        self.show("You gained 1,204 exp!", "You found a Larvitar Egg!", "You gained 9 exp!", "You found a Larvitar Egg!")
        self.assertEqual(len(self.told), 2)

    def test_the_wording_may_differ_and_the_species_may_be_missing(self):
        for line, name in (("You received a Naughty Nincada Egg.", "Nincada"), ("The wild Larvitar dropped an egg!", None),
                           ("You found a Shiny Mr. Mime Egg!", "Mr. Mime"), ("Larvitar Egg obtained!", "Larvitar"),
                           ("You found an egg!", None)):
            self.assertEqual([eggs.species(l) for l in eggs.lines(line)], [name], line)

    def test_chat_and_moves_are_no_egg(self):
        for line in ("Tester: You found a Larvitar Egg!", "Tester says: a Larvitar Egg", "You: selling a Larvitar Egg", "You (Trade): Larvitar Egg",
                     "Tester found a Larvitar Egg!", "Wild Exeggcute used Egg Bomb!", "You learned Egg Bomb!", "You found a Lucky Egg!",
                     "Wild Exeggutor fainted!"):
            self.assertEqual(eggs.lines(line), [], line)
        self.show("You found a Larvitar Egg!", at=(500, 460))      # another place on the screen
        self.assertEqual(self.told, [])

    def test_a_full_box_an_empty_reading_and_a_restart_tell_nothing_twice(self):
        self.show("You found a Paras Egg!", "You gained 9 exp!", "You found a Larvitar Egg!")
        self.assertEqual(len(self.told), 2)
        self.show("You gained 9 exp!", "You found a Larvitar Egg!", "You gained 7 exp!")
        self.show("")
        self.start()
        self.show("You found a Larvitar Egg!", "You gained 7 exp!")
        self.assertEqual(len(self.told), 2)
        self.show("You gained 7 exp!")                             # a new login clears the box
        self.show("You gained 7 exp!", "You found a Larvitar Egg!")
        self.assertEqual(len(self.told), 3)

    def test_nothing_goes_wrong_when_the_note_cannot_be_written(self):
        def full(*_, **__): raise OSError("disk full")
        eggs.listen(full, Path(self.folder.name) / "missing")
        self.show("You found a Larvitar Egg!")
        self.start()
        eggs.listen(lambda event, **fields: self.told.append(event), Path(self.folder.name) / "missing")
        self.show("You found a Larvitar Egg!")
        self.assertEqual(self.told, ["egg dropped"])

    def test_the_quest_runner_writes_it_to_its_log(self):
        from campaign import Campaign
        Campaign(Path(self.folder.name), "quests")
        self.show("You found a Larvitar Egg!")
        rows = [json.loads(l) for l in (Path(self.folder.name) / "events.jsonl").read_text(encoding="utf8").splitlines()]
        self.assertEqual([(r["event"], r["species"]) for r in rows], [("egg dropped", "Larvitar")])


if __name__ == "__main__":
    unittest.main()
