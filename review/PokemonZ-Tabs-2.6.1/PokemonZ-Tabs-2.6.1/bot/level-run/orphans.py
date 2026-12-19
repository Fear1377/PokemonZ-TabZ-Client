"""Ends fight scripts whose parent is gone: two at once click twice and can lock Roselia in a move."""
import subprocess
def clean():
    ps=("$all=Get-CimInstance Win32_Process; $ids=$all | % { $_.ProcessId }; "
        "$all | ? { $_.Name -eq 'python.exe' -and $_.CommandLine -match 'battle_any|battle_loop' -and ($ids -notcontains $_.ParentProcessId) } | % { Stop-Process -Id $_.ProcessId -Force; $_.ProcessId }")
    return subprocess.run(['powershell','-NoProfile','-c',ps],capture_output=True,text=True,creationflags=0x08000000).stdout.split()
if __name__=='__main__': print(clean())
