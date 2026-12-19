#Requires AutoHotkey v2.0
#SingleInstance Ignore
; Source-derived movement. Verify each checkpoint in the live game.
; End the run with F9 or switch away from the game.
global Running := false
SetKeyDelay(-1, -1)

#HotIf GameWindow()
F8::RunRoute()
F9::StopRoute()
#HotIf

GameWindow() {
    hwnd := WinActive("ahk_exe dreamseeker.exe")
    if !hwnd || WinGetTitle("ahk_id " hwnd) != "Pokemon Z"
        return 0
    WinGetClientPos(,, &width, &height, "ahk_id " hwnd)
    return width = 960 && height = 608 ? hwnd : 0
}

StopRoute() {
    global Running
    Running := false
}

Walk(hwnd, key, count) {
    global Running
    target := "ahk_id " hwnd
    Loop count {
        if !Running || GameWindow() != hwnd
            return false
        ControlSend("{" key " down}", , target)
        try {
            Sleep(130)
        } finally {
            try ControlSend("{" key " up}", , target)
        }
        Sleep(75)
    }
    return true
}

RunRoute() {
    global Running
    hwnd := GameWindow()
    if Running || !hwnd
        return
    if MsgBox("Confirm your current BYOND map tile is 68, 101, 1 and the character is standing on the field.", "TabZ route start", "OKCancel Icon!") != "OK"
        return
    if GameWindow() != hwnd
        return
    Running := true
    try {
        if !Walk(hwnd, "Right", 1)
            return
        if !Walk(hwnd, "Up", 7)
            return
        if !Walk(hwnd, "Right", 1)
            return
        if !Walk(hwnd, "Up", 4)
            return
        if !Walk(hwnd, "Right", 1)
            return
        if !Walk(hwnd, "Up", 10)
            return
        if !Walk(hwnd, "Right", 1)
            return
        if !Walk(hwnd, "Up", 19)
            return
        if !Walk(hwnd, "Right", 1)
            return
        if !Walk(hwnd, "Up", 30)
            return
        if !Walk(hwnd, "Right", 2)
            return
        if !Walk(hwnd, "Up", 23)
            return
        if !Walk(hwnd, "Right", 1)
            return
        if !Walk(hwnd, "Up", 1)
            return
        if !Walk(hwnd, "Right", 1)
            return
        if !Walk(hwnd, "Up", 1)
            return
        if !Walk(hwnd, "Right", 2)
            return
        if !Walk(hwnd, "Up", 1)
            return
        if !Walk(hwnd, "Right", 2)
            return
        if !Walk(hwnd, "Up", 2)
            return
        if !Walk(hwnd, "Right", 2)
            return
        if !Walk(hwnd, "Up", 1)
            return
        if !Walk(hwnd, "Right", 1)
            return
        if !Walk(hwnd, "Up", 2)
            return
        if !Walk(hwnd, "Right", 1)
            return
        if !Walk(hwnd, "Up", 2)
            return
        if !Walk(hwnd, "Right", 1)
            return
        if !Walk(hwnd, "Up", 4)
            return
        if !Walk(hwnd, "Right", 1)
            return
        if !Walk(hwnd, "Up", 18)
            return
        if !Walk(hwnd, "Right", 6)
            return
        if !Walk(hwnd, "Up", 1)
            return
        if !Walk(hwnd, "Right", 1)
            return
        if !Walk(hwnd, "Up", 12)
            return
        if !Walk(hwnd, "Left", 1)
            return
        if !Walk(hwnd, "Up", 1)
            return
        if !Walk(hwnd, "Left", 10)
            return
        if !Walk(hwnd, "Up", 4)
            return
        if !Walk(hwnd, "Left", 1)
            return
        if !Walk(hwnd, "Up", 19)
            return
        if !Walk(hwnd, "Left", 1)
            return
        if !Walk(hwnd, "Up", 10)
            return
    } finally {
        Running := false
    }
}
