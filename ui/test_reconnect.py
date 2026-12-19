"""Stalled turn, disconnect, and native reconnect regression checks. No real actions."""
import unittest
from unittest.mock import Mock,patch
from types import SimpleNamespace
from PIL import Image
import observe
import queue
import tabs_host
import game_view
import native_reconnect
import play


def zero():
    f=Image.new("RGB",(960,608),(44,72,0))
    with Image.open(observe.BOT/"level-run/atlas/fixture-turn-zero.png") as digit:
        f.paste(digit,(376,468))
    return f


class StalledTurn(unittest.TestCase):
    def test_blank_map_with_old_zero_waits_for_byond(self):
        im=zero()
        im.paste((0,0,0),(0,0,960,380))
        h=object.__new__(tabs_host.Host)
        h.attached=(1,2)
        h.turn_watch=game_view.TurnWatch()
        h.op_labels=Mock()
        self.assertEqual(h.inspect_view(im.tobytes("raw","BGRX")),(True,False))
        self.assertFalse(h.zero)
        h.op_labels.assert_not_called()
        pending=observe.PendingReconnect()
        commands=queue.SimpleQueue()
        initial=pending.report(h,"blank",commands,0)
        self.assertEqual(initial["remaining"],15)
        commands.put(initial["reconnect"])
        with patch.object(native_reconnect,"request",side_effect=OSError()) as send:
            self.assertEqual(pending.report(h,"blank",commands,10)["remaining"],5)
            send.assert_not_called()
            commands.put(initial["reconnect"])
            self.assertIsNone(pending.report(h,"blank",commands,15)["reconnect"])
            send.assert_called_once_with(h)

    def test_zero_is_not_a_turn_even_with_live_terrain(self):
        im=zero()
        raw=im.tobytes("raw","BGRX")
        self.assertFalse(game_view.blank_board(raw))
        self.assertTrue(game_view.processing(im))
        self.assertTrue(game_view.processing_bytes(raw))
        self.assertFalse(play.owns_turn(im))
        im.paste((252,53,24),(376,468,585,574))
        im.paste((238,238,238),(478,476,492,572))
        self.assertFalse(game_view.processing(im))
        self.assertTrue(play.owns_turn(im))

    def test_ignore_old_failure_on_valid_board(self):
        with Image.open(observe.BOT.parents[3]/'ui/turn.png') as turn:
            self.assertFalse(game_view.processing(turn))
        h=object.__new__(tabs_host.Host)
        h.turn_watch=game_view.TurnWatch()
        h.op_labels=Mock(return_value=[(14,464,"Connection failed after handshake.")])
        self.assertEqual(h.inspect_view(Image.new("RGB",(960,608),"green").tobytes("raw","BGRX")),(False,False))
        h.op_labels.assert_not_called()

    def test_only_a_continuous_zero_without_progress_can_time_out(self):
        t=[0]
        watch=game_view.TurnWatch(lambda:t[0])
        self.assertFalse(watch.update(True, "old"))
        t[0]=19
        self.assertFalse(watch.update(True, "old"))
        t[0]=20
        self.assertFalse(watch.update(True, "next"))
        t[0]=39
        self.assertFalse(watch.update(True, "next"))
        t[0]=40
        self.assertTrue(watch.update(True, "next"))
        self.assertFalse(watch.update(False))
        self.assertFalse(watch.update(True, "next"))

    def test_end_turn_and_movement_blocked_when_view_goes_stale(self):
        h=object.__new__(tabs_host.Host)
        h.attached=(123,456)
        h.protect_actions=True
        h.input_source=SimpleNamespace(manual=False)
        h.turn_watch=game_view.TurnWatch()
        h.reconnect_sent=h.auto_reconnect=False
        h.op_labels=Mock(return_value=[(14,464,'Connection failed after handshake.\nReconnecting in 10 seconds...\nUnrecognized or inaccessible verb: EndMahTurn')])
        with patch.object(tabs_host.p,"post") as send,patch.object(tabs_host.time,'sleep'):
            for msg in (0x201,0x100):
                h.read_pixels=Mock(return_value=bytes(960*608*4))
                with self.assertRaisesRegex(game_view.GameUnavailable,"handshake"):
                    h.post(456,msg,0,0)
                h.read_pixels=Mock(return_value=zero().tobytes("raw","BGRX"))
                with self.assertRaises(tabs_host.ManualIntervention):
                    h.post(456,msg,0,0)
            send.assert_not_called()

    def test_changed_tab_or_recovered_frame_gets_no_command(self):
        h=SimpleNamespace(attached=(101,202),original_pids=(10,20),still_disconnected=Mock(return_value=False))
        with patch.object(tabs_host,'mine') as win,patch.object(tabs_host,'pid_of',side_effect=lambda w: w//10), \
                patch.object(tabs_host,'image_of',side_effect=lambda pid:'PokemonZTabs.exe' if pid==10 else 'DreamSeeker.exe'), \
                patch.object(native_reconnect,'command',return_value=(202,274,32777)),patch.object(tabs_host.p,'post',return_value=1) as send:
            win.IsIconic.return_value=False
            win.GetAncestor.return_value=101
            self.assertFalse(native_reconnect.request(h))
            h.still_disconnected.return_value=True
            h.original_pids=(10,55)
            self.assertFalse(native_reconnect.request(h))
            send.assert_not_called()
            h.original_pids=(10,20)
            self.assertTrue(native_reconnect.request(h))
            send.assert_called_once_with(202,274,32777,0)

    def test_ticket_expires_after_recovery_and_retries_once(self):
        p=observe.PendingReconnect()
        h=SimpleNamespace(zero=False,attached=(1,2))
        commands=queue.SimpleQueue()
        def report(t):
            return p.report(h,"failed",commands,t).get("reconnect")
        with patch.object(native_reconnect,"request",return_value=True) as send:
            old=report(0)
            commands.put(old)
            self.assertEqual(report(9),old)
            p.reset()
            commands.put(old)
            new=report(15)
            self.assertNotEqual(old,new)
            self.assertEqual(report(32),new)
            send.assert_not_called()
            commands.put(new)
            commands.put(new)
            self.assertIsNone(report(33))
            commands.put(new)
            self.assertIsNone(report(65))
            send.assert_called_once_with(h)
