"""Look up Dream Seeker's own Reconnect menu item for this exact tab."""
import ctypes as C
from ctypes import wintypes as W

user = C.WinDLL("user32", use_last_error=True)


def win(name, result, *args):
    proc = getattr(user, name)
    proc.restype, proc.argtypes = result, args
    return proc


system_menu = win('GetSystemMenu', W.HMENU, W.HWND, W.BOOL)
standard_menu = win('GetMenu', W.HMENU, W.HWND)
submenu = win('GetSubMenu', W.HMENU, W.HMENU, C.c_int)
count = win('GetMenuItemCount', C.c_int, W.HMENU)
caption = win('GetMenuStringW', C.c_int, W.HMENU, W.UINT, W.LPWSTR, C.c_int, W.UINT)
item_id = win('GetMenuItemID', W.UINT, W.HMENU, C.c_int)
state = win('GetMenuState', W.UINT, W.HMENU, W.UINT, W.UINT)
parent = win('GetParent', W.HWND, W.HWND)
MF_BYPOSITION = 0x400


def entries(menu, depth=0):
    if not menu or depth>5:
        return
    for index in range(count(menu)):
        buf = C.create_unicode_buffer(160)
        caption(menu,index,buf,len(buf),MF_BYPOSITION)
        name = buf.value.split('\t')[0].replace('&','').strip().casefold()
        if state(menu,index,MF_BYPOSITION) & 3:
            continue
        child = submenu(menu,index)
        if child:
            yield from entries(child,depth+1)
        elif name:
            yield name, item_id(menu,index)


def command(game, pid_of):
    owner = pid_of(game)
    hwnd = game
    for _ in range(6):
        if not hwnd or pid_of(hwnd)!=owner:
            break
        for menu, message in ((system_menu(hwnd,False),0x112),(standard_menu(hwnd),0x111)):
            hits = [item for name,item in entries(menu) if name == 'reconnect' and 0<item<0xf000]
            if len(hits)==1:
                return hwnd, message, hits[0]
        hwnd = parent(hwnd)
    return None


def request(host):
    """One native command only. Never send a chat verb, choose a slot or sign in."""
    from tabs_host import pid_of, image_of, mine, p
    import os
    if not host.attached:
        return False
    form, game = host.attached
    def in_tab():
        child=game
        for _ in range(32):
            child=mine.GetAncestor(child,1)
            if child==form:
                return True
            if not child:
                return False
        return False
    def valid():
        return (mine.IsWindow(game) and mine.IsWindowVisible(game) and mine.IsWindowEnabled(game)
                and not mine.IsIconic(mine.GetAncestor(form,2)) and in_tab()
                and host.original_pids == (pid_of(form),pid_of(game))
                and os.path.basename(image_of(pid_of(game))).casefold()=='dreamseeker.exe'
                and os.path.basename(image_of(pid_of(form))).casefold()=='pokemonztabs.exe')
    if not valid():
        return False
    action = command(game,pid_of)
    if not action or not valid():
        return False
    # Check the current image again after the menu lookup. Never act on a
    # previous frame if the game advanced or the tab changed in the meantime.
    if not host.still_disconnected() or not valid():
        return False
    # The native client may open a character picker on reconnect.
    if getattr(host,"foreground_reconnect",False) and not host.in_front():
        return False
    return bool(p.post(*action,0))
