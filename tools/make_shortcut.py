import os

import win32com.client

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
desktop = os.path.join(os.path.expanduser('~'), 'Desktop')
lnk_path = os.path.join(desktop, '紫苏阅读器.lnk')

shell = win32com.client.Dispatch('WScript.Shell')
sc = shell.CreateShortcut(lnk_path)
sc.TargetPath = os.path.join(ROOT, '.venv', 'Scripts', 'pythonw.exe')
sc.Arguments = '-m src.web.main'
sc.WorkingDirectory = ROOT
sc.IconLocation = os.path.join(ROOT, 'src', 'icon.ico') + ',0'
sc.Description = 'CardRead 紫苏小说阅读器 v0.0.5'
sc.WindowStyle = 1
sc.Save()

print('created:', lnk_path, os.path.exists(lnk_path))
print('target :', sc.TargetPath)
print('workdir:', sc.WorkingDirectory)
