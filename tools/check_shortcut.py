import os

import win32com.client

lnk = os.path.join(os.path.expanduser('~'), 'Desktop', '紫苏阅读器.lnk')
s = win32com.client.Dispatch('WScript.Shell').CreateShortcut(lnk)

print('lnk   :', lnk, os.path.exists(lnk))
print('target:', s.TargetPath, 'exists=', os.path.exists(s.TargetPath))
print('args  :', s.Arguments)
print('dir   :', s.WorkingDirectory, 'exists=', os.path.isdir(s.WorkingDirectory))
icon = s.IconLocation.split(',')[0]
print('icon  :', s.IconLocation, 'exists=', os.path.exists(icon))
