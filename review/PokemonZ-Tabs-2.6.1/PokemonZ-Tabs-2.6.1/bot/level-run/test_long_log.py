"""The battle log of a long fight is read to its end. On 2026-12-31 it stood still after 4000 characters, and Roselia's sleep went unseen."""
import ctypes as C
import unittest
from ctypes import wintypes as W

import hd


class LongLog(unittest.TestCase):
    def test_the_newest_line_is_read(self):
        user=C.WinDLL("user32")
        user.CreateWindowExW.restype=W.HWND
        user.CreateWindowExW.argtypes=[W.DWORD,W.LPCWSTR,W.LPCWSTR,W.DWORD]+[C.c_int]*4+[W.HWND,W.HMENU,W.HINSTANCE,W.LPVOID]
        user.DestroyWindow.argtypes=[W.HWND]
        for turns in (0,1,40,400):
            log="\r\n".join([f"{i} Wild Chansey used Bestow" for i in range(turns)]+["Tester fell asleep!"])
            box=user.CreateWindowExW(0,"STATIC",log,0,0,0,10,10,None,None,None,None)        # never shown
            self.assertTrue(box)
            try:
                self.assertEqual(hd.text(box),log)
            finally:
                user.DestroyWindow(box)


if __name__=="__main__":
    unittest.main()
