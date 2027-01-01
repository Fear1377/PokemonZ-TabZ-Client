"""The launcher's fallback address after a server restart. Only temporary folders, no connection to the game."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
import game_port
import server_address as sa


class ServerAddress(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data=Path(tmp.name)/"data"
        self.file=self.data/"settings.json"
        self.args=("--data",str(self.data),"--account","tester")

    def prepare(self,up=True,args=None):
        with patch.object(sa,"answers",return_value=up) as asked:
            return sa.prepare(self.args if args is None else args),asked.called

    def save(self,**settings):
        self.data.mkdir(exist_ok=True)
        self.file.write_text(json.dumps(settings),encoding="utf-8")

    def read(self):
        return json.loads(self.file.read_text(encoding="utf-8"))

    def test_a_world_number_gives_way_and_the_rest_stays(self):
        rest=dict(Accounts=[{"Id":"0123456789ab","Key":"Tester","Secret":"ab+/="}],AllowSeveral=False,W=1180)
        self.save(LastPokemonZ="byond://BYOND.world.1815259635",**rest)
        self.assertEqual(self.prepare(),(True,True))
        self.assertEqual(self.read(),dict(rest,LastPokemonZ="byond://207.180.218.157:55290"))
        self.assertEqual(sorted(p.name for p in self.data.iterdir()),["server-address.log","settings.json"])
        self.assertEqual(self.prepare(),(False,False))          # nothing left to do, so nobody is asked
        log=(self.data/"server-address.log").read_text(encoding="utf-8")
        self.assertEqual(len(log.splitlines()),1)
        self.assertIn("replaced by the direct address",log)

    def test_a_first_start_gets_the_direct_address_too(self):
        self.assertEqual(self.prepare(),(True,True))
        self.assertEqual(self.read(),{"LastPokemonZ":sa.DIRECT})

    def test_nothing_changes_while_the_server_is_silent(self):
        self.save(LastPokemonZ="byond://BYOND.world.5")
        self.assertEqual(self.prepare(up=False),(False,True))
        self.assertEqual(self.read(),{"LastPokemonZ":"byond://BYOND.world.5"})

    def test_another_address_or_unreadable_settings_are_left_alone(self):
        self.save(LastPokemonZ="byond://example.test:1234")
        self.assertEqual(self.prepare(),(False,False))
        for text in ("{broken","[]",'{"LastPokemonZ":7}'):
            self.file.write_text(text,encoding="utf-8")
            self.assertEqual(self.prepare(),(False,False),text)
            self.assertEqual(self.file.read_text(encoding="utf-8"),text)

    def test_the_usual_folder_without_a_data_argument(self):
        with patch.dict("os.environ",LOCALAPPDATA=str(self.data)):
            self.assertEqual(sa.folder(),self.data/"PokemonZTabs")

    def test_the_port_prepares_before_every_launch_but_not_for_a_fixture(self):
        for fixture in (False,True):
            order=[]
            port=object.__new__(game_port.Port)
            port.lock=game_port.threading.RLock()
            port.exe,port.fixture,port.game,port.report="x.exe",fixture,None,Mock()
            with patch.object(game_port,"verify"),patch.object(sa,"prepare",side_effect=lambda a:order.append(a)), \
                 patch.object(game_port,"Game",side_effect=lambda *a:order.append("launch")):
                port.open(self.args)
            self.assertEqual(order,["launch"] if fixture else [self.args,"launch"])


if __name__=="__main__":
    unittest.main()
