Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
currentDir = fso.GetParentFolderName(WScript.ScriptFullName)

exePath = currentDir & "\dist\DiabloAI\DiabloAI.exe"
If fso.FileExists(exePath) Then
    WshShell.CurrentDirectory = currentDir & "\dist\DiabloAI"
    WshShell.Run """" & exePath & """", 0, False
Else
    WshShell.CurrentDirectory = currentDir
    pythonPath = currentDir & "\venv\Scripts\pythonw.exe"
    If Not fso.FileExists(pythonPath) Then
        pythonPath = "pythonw.exe"
    End If
    WshShell.Run """" & pythonPath & """ main.py", 0, False
End If
